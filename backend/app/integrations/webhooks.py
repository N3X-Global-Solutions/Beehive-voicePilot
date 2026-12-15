"""Webhooks (Integrations → Webhooks): any app can send leads in, and VoicePilot sends events out.

Incoming
  Each IncomingWebhook is a URL with a random token: POST /api/hooks/<token> with JSON (one lead, a
  list of leads, or {"leads": [...]}) or a form post (application/x-www-form-urlencoded or
  multipart/form-data). Leads are matched on phone number: a new number becomes a new lead (source
  "webhook"; an always-on campaign that includes webhook leads calls it), a known number gets its
  details filled in (its status and history are kept). The phone, name and email are found from
  common names (phone, mobile, full_name, email...) or from the client's field matching (dotted
  paths, e.g. "data.customer.mobile"); every other value becomes a custom field ({{variable}}).
  Up to MAX_BATCH leads per request, MAX_BODY_BYTES per request and RATE_LIMIT requests a minute
  per URL.

Outgoing
  Events are queued as WebhookDelivery rows when they happen (only real phone calls: browser and
  chat tests never send) and a background worker (run_forever, started in app.main) POSTs them as
  JSON within a second or two:
      {"id": "evt_...", "type": "call.completed", "created_at": "...", "test": false, "data": {...}}
  signed with the webhook's secret:
      X-VoicePilot-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">
  A 2xx answer is success. No answer, 408, 425, 429 and 5xx are retried after RETRY_DELAYS; other
  answers, redirects and blocked URLs fail at once. The same event id may arrive twice (a retry
  after a lost answer), so receivers should skip ids they have already handled.
"""

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from uuid import uuid4

import httpx
from loguru import logger
from sqlalchemy import delete
from sqlmodel import Session, select

from app.core import config, crypto, netguard
from app.core.db import Agent, CallSession, Campaign, Client, IncomingWebhook, Lead, OutgoingWebhook, WebhookDelivery, engine
from app.outreach.leads import aware, display_name, field_key, normalize_phone, now

EVENTS: dict[str, tuple[str, str]] = {
    "call.completed": ("Call answered", "Someone spoke with an agent: summary, outcome, captured details and transcript."),
    "call.missed": ("Call not answered", "A call wasn't answered, the line was busy, it failed, a voicemail answered, or nobody spoke."),
    "appointment.booked": ("Appointment booked", "An agent booked an appointment during a call."),
    "campaign.started": ("Campaign started", "A campaign started calling."),
    "campaign.paused": ("Campaign paused", "A campaign paused, with the reason."),
    "campaign.completed": ("Campaign finished", "A campaign called everyone on its list."),
}
DEFAULT_EVENTS = ["call.completed", "call.missed", "appointment.booked"]
PHONE_CHANNELS = ("twilio", "exotel", "plivo")  # browser and chat tests never send events

RETRY_DELAYS = (60, 300, 1800, 7200, 21600)  # 1 min, 5 min, 30 min, 2 h, 6 h; then failed
RETRYABLE = (408, 425, 429)
SEND_TIMEOUT_SECS = 10
POLL_SECS = 15  # the worker also wakes as soon as an event is queued
BATCH = 50
CONCURRENCY = 8
KEEP_DAYS = 30  # sent and failed deliveries are kept this long
USER_AGENT = "VoicePilot-Webhooks/1.0"

MAX_BODY_BYTES = 1024 * 1024
MAX_BATCH = 100
RATE_LIMIT = 120  # requests per minute per incoming URL
MAX_FIELDS = 40
RECENT = 20

MAX_WEBHOOKS_PER_CLIENT = 20


# ---------------------------------------------------------------- shared helpers


def new_secret(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(24)}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def base_url() -> str:
    return config.PUBLIC_BASE_URL or config.OAUTH_REDIRECT_BASE


def _iso(value) -> str | None:
    return aware(value).isoformat() if value is not None else None


def _wanted(hook: OutgoingWebhook, event: str, agent_id: str) -> bool:
    if not hook.enabled or event not in (hook.events or []):
        return False
    return hook.all_agents or (bool(agent_id) and agent_id in (hook.agent_ids or []))


# ---------------------------------------------------------------- incoming: leads in


def incoming_url(hook: IncomingWebhook) -> str:
    token = crypto.decrypt(hook.secrets).get("token", "")
    base = base_url()
    return f"{base}/api/hooks/{token}" if token and base else (f"/api/hooks/{token}" if token else "")


def find_incoming(db: Session, token: str) -> IncomingWebhook | None:
    if not token or len(token) > 200:
        return None
    return db.exec(select(IncomingWebhook).where(IncomingWebhook.token_hash == token_hash(token))).first()


_hits: dict[str, deque] = {}


def rate_limited(hook_id: str) -> bool:
    """More than RATE_LIMIT requests in the last minute for this URL (kept in memory)."""
    stamp = time.monotonic()
    window = _hits.setdefault(hook_id, deque())
    while window and stamp - window[0] > 60:
        window.popleft()
    if len(window) >= RATE_LIMIT:
        return True
    window.append(stamp)
    return False


# Common names for each lead detail, compared lower-case without spaces, dots, dashes or underscores.
ALIASES: dict[str, set[str]] = {
    "phone": {
        "phone", "phonenumber", "phoneno", "mobile", "mobilenumber", "mobileno", "mobilephone", "contact", "contactnumber",
        "contactno", "number", "tel", "telephone", "whatsapp", "whatsappnumber", "cell", "cellphone", "customerphone",
        "leadphone", "yourphone", "yourmobile", "msisdn",
    },
    "first_name": {"firstname", "fname", "givenname", "first"},
    "last_name": {"lastname", "lname", "surname", "familyname", "last"},
    "name": {"name", "fullname", "customername", "contactname", "leadname", "yourname"},
    "email": {"email", "emailaddress", "mail", "emailid", "customeremail", "youremail"},
    "do_not_call": {"donotcall", "dnc", "optout"},
}
MAPPABLE = ("phone", "first_name", "last_name", "name", "email")
_TRUE = {"true", "yes", "y", "1", "on"}
_FALSE = {"false", "no", "n", "0", "off"}


def _norm(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def _flatten(value, prefix: str = "", depth: int = 0, out: dict | None = None) -> dict[str, object]:
    """{"data": {"phone": 1}} -> {"data.phone": 1}. Lists of plain values are joined with commas."""
    out = {} if out is None else out
    if depth > 4 or len(out) >= 200:
        return out
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten(v, f"{prefix}.{k}" if prefix else str(k), depth + 1, out)
    elif isinstance(value, list):
        if all(not isinstance(x, (dict, list)) for x in value):
            joined = ", ".join(str(x) for x in value if x not in (None, ""))
            if joined:
                out[prefix] = joined
        else:
            for i, v in enumerate(value[:10]):
                _flatten(v, f"{prefix}.{i}", depth + 1, out)
    elif value is not None and prefix:
        out[prefix] = value
    return out


def _pick(flat: dict[str, object], target: str, mapping: dict) -> tuple[str, object] | None:
    """(key, value) of a lead detail: the client's chosen path, or the first key with a common name
    (top-level keys first)."""
    path = str(mapping.get(target) or "").strip()
    if path:
        wanted = path.lower()
        for key, value in flat.items():
            if key.lower() == wanted:
                return key, value
        return None
    names = ALIASES[target]
    for key in sorted(flat, key=lambda k: k.count(".")):
        if _norm(key) in names or _norm(key.rsplit(".", 1)[-1]) in names:
            return key, flat[key]
    return None


def _text(value) -> str:
    return (json.dumps(value) if isinstance(value, bool) else str(value)).strip()


@dataclass
class Parsed:
    phone: str
    first_name: str
    last_name: str
    email: str
    do_not_call: bool | None
    fields: dict[str, str]


def parse_lead(record: dict, mapping: dict) -> Parsed | str:
    """A lead from one record, or why it can't be one."""
    flat = _flatten(record)
    used: set[str] = set()
    found = {}
    for target in (*MAPPABLE, "do_not_call"):
        hit = _pick(flat, target, mapping if target in MAPPABLE else {})
        if hit is not None:
            used.add(hit[0])
            found[target] = _text(hit[1])
    raw_phone = found.get("phone", "")
    if not raw_phone:
        where = f"“{mapping['phone']}”" if mapping.get("phone") else "phone, mobile or contact_number"
        return f"No phone number found (looked for {where})."
    phone = normalize_phone(raw_phone)
    if not phone:
        return f"Not a valid phone number: {raw_phone[:40]!r}."
    first, last = found.get("first_name", ""), found.get("last_name", "")
    if not first and not last and found.get("name"):
        first, _, last = found["name"].partition(" ")
    email = found.get("email", "")
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        email = ""
    dnc_text = found.get("do_not_call", "").lower()
    dnc = True if dnc_text in _TRUE else False if dnc_text in _FALSE else None
    fields: dict[str, str] = {}
    for key, value in flat.items():
        if key in used or len(fields) >= MAX_FIELDS:
            continue
        name, text = field_key(key.replace(".", "_")), _text(value)[:500]
        if name and text:
            fields[name] = text
    return Parsed(phone, first.strip()[:80], last.strip()[:80], email[:200], dnc, fields)


def records_of(data) -> list | str:
    """The lead records in a request body, or why there are none."""
    if isinstance(data, dict) and isinstance(data.get("leads"), list):
        data = data["leads"]
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not data:
        return "Send a lead as a JSON object, a list of them, or {\"leads\": [...]}."
    if len(data) > MAX_BATCH:
        return f"Send at most {MAX_BATCH} leads per request."
    return data


def receive(db: Session, hook: IncomingWebhook, data, raw: bytes) -> tuple[int, dict]:
    """Add or update the leads in one request. (HTTP status, answer). Records the result on the hook."""
    records = records_of(data)
    stamp = now()
    results: list[dict] = []
    added = updated = skipped = 0
    if isinstance(records, str):
        status, answer = 422, {"ok": False, "error": records}
    else:
        seen: set[str] = set()
        for i, record in enumerate(records):
            if not isinstance(record, dict):
                results.append({"index": i, "result": "skipped", "error": "Each lead must be a JSON object."})
                skipped += 1
                continue
            parsed = parse_lead(record, hook.mapping or {})
            if isinstance(parsed, str):
                results.append({"index": i, "result": "skipped", "error": parsed})
                skipped += 1
                continue
            lead = db.exec(select(Lead).where(Lead.client_id == hook.client_id, Lead.phone == parsed.phone)).first()
            if lead is None:
                lead = Lead(client_id=hook.client_id, phone=parsed.phone, source="webhook", first_name=parsed.first_name, last_name=parsed.last_name, email=parsed.email, fields=parsed.fields)
                if parsed.do_not_call:
                    lead.do_not_call = True
                db.add(lead)
                db.flush()
                result = "created"
                added += 1
            elif hook.update_existing or parsed.phone in seen:
                lead.first_name = parsed.first_name or lead.first_name
                lead.last_name = parsed.last_name or lead.last_name
                lead.email = parsed.email or lead.email
                lead.fields = {**(lead.fields or {}), **parsed.fields}
                if parsed.do_not_call is not None:
                    lead.do_not_call = parsed.do_not_call
                lead.updated_at = stamp
                db.add(lead)
                result = "updated"
                updated += 1
            else:
                results.append({"index": i, "result": "skipped", "lead_id": lead.id, "phone": lead.phone, "error": "Already a lead (updating existing leads is off for this URL)."})
                skipped += 1
                continue
            seen.add(parsed.phone)
            results.append({"index": i, "result": result, "lead_id": lead.id, "phone": lead.phone})
        ok = added + updated > 0 or not results
        status = 200 if ok else 422
        answer = {"ok": ok, "received": len(records), "created": added, "updated": updated, "skipped": skipped, "leads": results}
        if not ok:
            answer["error"] = results[0].get("error", "No lead could be added.")
    hook.received += 1
    hook.leads_added += added
    hook.last_received_at = stamp
    hook.last_error = "" if status == 200 else str(answer.get("error", ""))[:300]
    hook.recent = [
        {"at": stamp.isoformat(), "ok": status == 200, "created": added, "updated": updated, "skipped": skipped, "error": hook.last_error},
        *(hook.recent or []),
    ][:RECENT]
    hook.last_payload = raw[:8192].decode("utf-8", errors="replace")
    db.add(hook)
    db.commit()
    if added:
        logger.info(f"Incoming webhook {hook.id} (client {hook.client_id}): {added} added, {updated} updated, {skipped} skipped")
    return status, answer


# ---------------------------------------------------------------- outgoing: what each event carries


def app_link(path: str) -> str:
    base = base_url()
    return f"{base}{path}" if base else ""


def lead_data(lead: Lead | None) -> dict | None:
    if lead is None:
        return None
    return {
        "id": lead.id,
        "phone": lead.phone,
        "name": display_name(lead) if (lead.first_name or lead.last_name) else "",
        "first_name": lead.first_name,
        "last_name": lead.last_name,
        "email": lead.email,
        "source": lead.source,
        "external_id": lead.external_id,
        "status": lead.status,
        "outcome": lead.outcome,
        "do_not_call": lead.do_not_call,
        "attempts": lead.attempts,
        "fields": dict(lead.fields or {}),
    }


def _agent_ref(db: Session, agent_id: str) -> dict | None:
    agent = db.get(Agent, agent_id) if agent_id else None
    return {"id": agent.id, "name": agent.name} if agent else None


def _campaign_ref(db: Session, campaign_id: str) -> dict | None:
    campaign = db.get(Campaign, campaign_id) if campaign_id else None
    return {"id": campaign.id, "name": campaign.name} if campaign else None


def call_data(db: Session, call: CallSession, transcript: bool) -> dict:
    analysis = call.analysis or {}
    data = {
        "id": call.id,
        "direction": call.direction,
        "status": call.status,
        "phone_number": call.phone_number,
        "started_at": _iso(call.started_at),
        "ended_at": _iso(call.ended_at),
        "duration_secs": round(call.duration_secs or 0, 1),
        "agent": _agent_ref(db, call.agent_id),
        "campaign": _campaign_ref(db, call.campaign_id),
        "url": app_link(f"/#/calls/{call.id}"),
        "analysis": (
            {"summary": analysis.get("summary", ""), "outcome": analysis.get("outcome", ""), "callback_time": analysis.get("callback_time", ""), "fields": analysis.get("fields") or {}}
            if analysis.get("outcome")
            else None
        ),
    }
    if analysis.get("error"):
        data["analysis_error"] = analysis["error"]
    if transcript:
        data["transcript"] = [
            {"role": "caller" if t.get("role") == "user" else "agent", "text": str(t.get("text", "")).strip()}
            for t in call.transcript or []
            if t.get("role") in ("user", "agent") and str(t.get("text", "")).strip()
        ]
    return data


def campaign_data(db: Session, campaign: Campaign, reason: str = "") -> dict:
    data = {
        "id": campaign.id,
        "name": campaign.name,
        "status": campaign.status,
        "always_on": campaign.always_on,
        "leads": campaign.total,
        "agent": _agent_ref(db, campaign.agent_id),
        "started_at": _iso(campaign.started_at),
        "finished_at": _iso(campaign.finished_at),
        "url": app_link(f"/#/campaigns/{campaign.id}"),
    }
    if reason:
        data["reason"] = reason[:500]
    return data


# ---------------------------------------------------------------- outgoing: queueing events

_loop: asyncio.AbstractEventLoop | None = None
_wake: asyncio.Event | None = None


def _wake_soon() -> None:
    """Nudge the worker to send within a second (after the caller's commit). Safe from any thread."""
    loop, wake = _loop, _wake
    if loop is None or wake is None or loop.is_closed():
        return
    try:
        loop.call_soon_threadsafe(loop.call_later, 1.0, wake.set)
    except RuntimeError:
        pass


def _envelope(event: str, event_id: str, data: dict, test: bool = False) -> dict:
    return {"id": event_id, "type": event, "created_at": now().isoformat(), "test": test, "data": data}


def _queue(db: Session, client_id: str, event: str, agent_id: str, build: Callable[[OutgoingWebhook], dict], dedupe: str = "") -> None:
    """Queue the event for each of the client's webhooks that wants it. Caller commits."""
    hooks = [h for h in db.exec(select(OutgoingWebhook).where(OutgoingWebhook.client_id == client_id)).all() if _wanted(h, event, agent_id)]
    if not hooks:
        return
    event_id = f"evt_{uuid4().hex}"
    for hook in hooks:
        if dedupe and db.exec(select(WebhookDelivery.id).where(WebhookDelivery.webhook_id == hook.id, WebhookDelivery.dedupe_key == dedupe)).first():
            continue
        db.add(WebhookDelivery(client_id=client_id, webhook_id=hook.id, event=event, dedupe_key=dedupe, payload=_envelope(event, event_id, build(hook))))
    _wake_soon()


def _client_of(db: Session, call: CallSession) -> str:
    agent = db.get(Agent, call.agent_id)
    return agent.client_id if agent else ""


def notify_call(db: Session, call: CallSession) -> None:
    """An answered call was analysed (or its analysis failed). Caller commits."""
    try:
        if call.channel not in PHONE_CHANNELS:
            return
        client_id = _client_of(db, call)
        lead = db.get(Lead, call.lead_id) if call.lead_id else None
        if client_id:
            _queue(db, client_id, "call.completed", call.agent_id, lambda h: {"call": call_data(db, call, h.include_transcript), "lead": lead_data(lead)}, f"call.completed:{call.id}")
    except Exception as e:  # never let a webhook break a call
        logger.warning(f"Couldn't queue call.completed for call {call.id}: {e}")


def notify_missed(db: Session, call: CallSession, final: bool) -> None:
    """A call wasn't answered (or nobody spoke). final: no more tries are coming. Caller commits."""
    try:
        if call.channel not in PHONE_CHANNELS:
            return
        client_id = _client_of(db, call)
        lead = db.get(Lead, call.lead_id) if call.lead_id else None
        voicemail = (call.analysis or {}).get("outcome") == "voicemail"
        reason = "voicemail" if voicemail else "nobody_spoke" if call.status == "completed" else call.status
        if client_id:
            _queue(
                db,
                client_id,
                "call.missed",
                call.agent_id,
                lambda h: {"call": call_data(db, call, False), "lead": lead_data(lead), "reason": reason, "final": final},
                f"call.missed:{call.id}",
            )
    except Exception as e:
        logger.warning(f"Couldn't queue call.missed for call {call.id}: {e}")


def notify_booking(db: Session, call_id: str, lead: Lead | None, appointment: dict) -> None:
    """An agent booked an appointment on a phone call. Caller commits."""
    try:
        call = db.get(CallSession, call_id) if call_id else None
        if call is None or call.channel not in PHONE_CHANNELS:
            return
        client_id = _client_of(db, call)
        if client_id:
            _queue(
                db,
                client_id,
                "appointment.booked",
                call.agent_id,
                lambda h: {"appointment": appointment, "lead": lead_data(lead), "call": {"id": call.id, "direction": call.direction, "phone_number": call.phone_number, "agent": _agent_ref(db, call.agent_id), "url": app_link(f"/#/calls/{call.id}")}},
                f"appointment.booked:{call.id}:{appointment.get('start', '')}",
            )
    except Exception as e:
        logger.warning(f"Couldn't queue appointment.booked for call {call_id}: {e}")


def notify_campaign(db: Session, campaign: Campaign, event: str, reason: str = "") -> None:
    """A campaign started, paused or finished. Caller commits."""
    try:
        name = f"campaign.{event}"
        if name in EVENTS:
            _queue(db, campaign.client_id, name, campaign.agent_id, lambda h: {"campaign": campaign_data(db, campaign, reason)})
    except Exception as e:
        logger.warning(f"Couldn't queue {event} for campaign {campaign.id}: {e}")


# ---------------------------------------------------------------- outgoing: sending


@dataclass
class Sent:
    ok: bool
    retry: bool
    code: int | None = None
    body: str = ""
    error: str = ""
    duration_ms: int = 0


def signature(secret: str, timestamp: str, body: bytes) -> str:
    return hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


async def send(url: str, signing_secret: str, extra_headers: dict[str, str], payload: dict, delivery_id: str) -> Sent:
    try:
        await netguard.check_public_url(url)
    except netguard.UnsafeUrl as e:
        return Sent(False, False, error=f"Blocked: {e}")
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode()
    stamp = str(int(time.time()))
    headers = {
        **extra_headers,
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "X-VoicePilot-Event": str(payload.get("type", "")),
        "X-VoicePilot-Event-Id": str(payload.get("id", "")),
        "X-VoicePilot-Delivery": delivery_id,
        "X-VoicePilot-Timestamp": stamp,
        "X-VoicePilot-Signature": f"t={stamp},v1={signature(signing_secret, stamp, body)}",
    }
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=SEND_TIMEOUT_SECS, follow_redirects=False) as client:
            async with client.stream("POST", url, content=body, headers=headers) as resp:
                text = b""
                async for chunk in resp.aiter_bytes():
                    text += chunk
                    if len(text) >= 2000:
                        break
                code, location = resp.status_code, resp.headers.get("location", "")
    except httpx.TimeoutException:
        return Sent(False, True, error=f"No answer within {SEND_TIMEOUT_SECS} seconds.", duration_ms=round((time.perf_counter() - started) * 1000))
    except httpx.HTTPError as e:
        return Sent(False, True, error=f"Couldn't connect: {e.__class__.__name__}.", duration_ms=round((time.perf_counter() - started) * 1000))
    took = round((time.perf_counter() - started) * 1000)
    answer = text[:2000].decode("utf-8", errors="replace")
    if 200 <= code < 300:
        return Sent(True, False, code, answer, duration_ms=took)
    if 300 <= code < 400:
        return Sent(False, False, code, answer, f"Redirected ({code}) to {location or 'another address'}. Use the final URL.", took)
    retry = code in RETRYABLE or code >= 500
    return Sent(False, retry, code, answer, f"Your server answered {code}.", took)


_inflight: set[str] = set()


def _headers_of(hook: OutgoingWebhook) -> tuple[str, dict[str, str]]:
    stored = crypto.decrypt(hook.secrets)
    saved = stored.get("headers") or {}
    extra = {h["name"]: (saved.get(h["name"].lower(), "") if h.get("secret") else h.get("value", "")) for h in hook.headers or []}
    return stored.get("signing_secret", ""), {k: v for k, v in extra.items() if v}


async def deliver(delivery_id: str, force: bool = False) -> None:
    """Send one queued delivery and record the answer (retry later, done, or failed). force: send
    even if the webhook is turned off (a test the client asked for)."""
    if delivery_id in _inflight:
        return
    _inflight.add(delivery_id)
    try:
        with Session(engine) as db:
            delivery = db.get(WebhookDelivery, delivery_id)
            if delivery is None or delivery.status != "pending":
                return
            hook = db.get(OutgoingWebhook, delivery.webhook_id)
            if hook is None or not (hook.enabled or force):
                delivery.status, delivery.error = "failed", "Not sent: the webhook was deleted or turned off."
                db.add(delivery)
                db.commit()
                return
            url, payload = hook.url, dict(delivery.payload or {})
            signing_secret, extra = _headers_of(hook)
        sent = await send(url, signing_secret, extra, payload, delivery_id)
        with Session(engine) as db:
            delivery = db.get(WebhookDelivery, delivery_id)
            hook = db.get(OutgoingWebhook, delivery.webhook_id) if delivery else None
            if delivery is None:
                return
            stamp = now()
            delivery.attempts += 1
            delivery.response_code, delivery.response_body, delivery.duration_ms = sent.code, sent.body, sent.duration_ms
            if sent.ok:
                delivery.status, delivery.error, delivery.delivered_at = "done", "", stamp
            elif sent.retry and not payload.get("test") and delivery.attempts <= len(RETRY_DELAYS):
                delivery.error = sent.error
                delivery.next_at = stamp + timedelta(seconds=RETRY_DELAYS[delivery.attempts - 1])
            else:
                delivery.status, delivery.error = "failed", sent.error
            db.add(delivery)
            if hook is not None:
                hook.last_delivery_at = stamp
                hook.last_status = "ok" if sent.ok else "error"
                hook.last_error = "" if sent.ok else f"{EVENTS.get(delivery.event, (delivery.event,))[0]}: {sent.error}"[:300]
                db.add(hook)
            db.commit()
            if not sent.ok:
                logger.warning(f"Webhook delivery {delivery_id} ({delivery.event}) attempt {delivery.attempts}: {sent.error}")
    except Exception:
        logger.exception(f"Webhook delivery {delivery_id} failed unexpectedly")
    finally:
        _inflight.discard(delivery_id)


async def deliver_due() -> int:
    with Session(engine) as db:
        due = db.exec(
            select(WebhookDelivery.id).where(WebhookDelivery.status == "pending", WebhookDelivery.next_at <= now()).order_by(WebhookDelivery.next_at).limit(BATCH)
        ).all()
    ids = [d for d in due if d not in _inflight]
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(delivery_id: str) -> None:
        async with gate:
            await deliver(delivery_id)

    await asyncio.gather(*(one(d) for d in ids))
    return len(due)


def prune() -> None:
    cutoff = now() - timedelta(days=KEEP_DAYS)
    with Session(engine) as db:
        db.exec(delete(WebhookDelivery).where(WebhookDelivery.status.in_(("done", "failed")), WebhookDelivery.created_at < cutoff))
        db.commit()


async def run_forever() -> None:
    global _loop, _wake
    _loop, _wake = asyncio.get_running_loop(), asyncio.Event()
    logger.info("Webhook sender started")
    last_prune = 0.0
    while True:
        try:
            try:
                await asyncio.wait_for(_wake.wait(), timeout=POLL_SECS)
            except TimeoutError:
                pass
            _wake.clear()
            if await deliver_due() >= BATCH:
                _wake.set()  # more are waiting
            if time.monotonic() - last_prune > 6 * 3600:
                await asyncio.to_thread(prune)
                last_prune = time.monotonic()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Webhook sender tick failed")
            await asyncio.sleep(5)


def resend(db: Session, delivery: WebhookDelivery) -> None:
    """Send a delivery again (same event id, so a receiver that already has it can skip it)."""
    delivery.status, delivery.attempts, delivery.next_at, delivery.error = "pending", 0, now(), ""
    db.add(delivery)
    db.commit()
    _wake_soon()


# ---------------------------------------------------------------- outgoing: test events


def _sample(db: Session, hook: OutgoingWebhook, event: str) -> dict:
    """Realistic data for a test event, using the client's own agent and campaign names when there are some."""
    client = db.get(Client, hook.client_id)
    agent = db.exec(select(Agent).where(Agent.client_id == hook.client_id).order_by(Agent.created_at)).first()
    agent_ref = {"id": agent.id, "name": agent.name} if agent else {"id": "agent_test", "name": "Sample agent"}
    stamp = now()
    lead = {
        "id": "lead_test",
        "phone": "+919876543210",
        "name": "Asha Verma",
        "first_name": "Asha",
        "last_name": "Verma",
        "email": "asha@example.com",
        "source": "webhook",
        "external_id": "",
        "status": "answered",
        "outcome": "interested",
        "do_not_call": False,
        "attempts": 1,
        "fields": {"city": "Pune"},
    }
    call = {
        "id": "call_test",
        "direction": "outbound",
        "status": "completed",
        "phone_number": "+919876543210",
        "started_at": (stamp - timedelta(minutes=2)).isoformat(),
        "ended_at": stamp.isoformat(),
        "duration_secs": 96.0,
        "agent": agent_ref,
        "campaign": None,
        "url": app_link("/#/calls"),
        "analysis": {
            "summary": "Asha is looking for a two-bedroom flat in Pune and agreed to a site visit on Saturday.",
            "outcome": "interested",
            "callback_time": "",
            "fields": {"budget": "80 lakh"},
        },
    }
    if event == "call.completed":
        transcript = [
            {"role": "agent", "text": f"Hello Asha, this is {agent_ref['name']} from {client.name if client else 'us'}."},
            {"role": "caller", "text": "Hi, yes, I filled in the form about the flats."},
        ]
        return {"call": {**call, **({"transcript": transcript} if hook.include_transcript else {})}, "lead": lead}
    if event == "call.missed":
        return {"call": {**call, "status": "no_answer", "duration_secs": 0, "analysis": None}, "lead": {**lead, "status": "no_answer", "outcome": ""}, "reason": "no_answer", "final": True}
    if event == "appointment.booked":
        start = (stamp + timedelta(days=2)).replace(hour=11, minute=0, second=0, microsecond=0)
        return {
            "appointment": {"start": start.isoformat(), "when": "Saturday at eleven in the morning", "calendar": "google_calendar", "name": "Asha Verma", "notes": "Site visit"},
            "lead": lead,
            "call": {"id": "call_test", "direction": "outbound", "phone_number": "+919876543210", "agent": agent_ref, "url": app_link("/#/calls")},
        }
    campaign = {"id": "campaign_test", "name": "Sample campaign", "status": event.split(".")[1].replace("started", "running"), "always_on": False, "leads": 120, "agent": agent_ref, "started_at": stamp.isoformat(), "finished_at": stamp.isoformat() if event == "campaign.completed" else None, "url": app_link("/#/campaigns")}
    if event == "campaign.paused":
        campaign["reason"] = "Sample reason: the phone number stopped accepting calls."
    return {"campaign": campaign}


async def send_test(db: Session, hook: OutgoingWebhook, event: str) -> WebhookDelivery:
    """Send a sample event now (marked "test": true, never retried) and return the delivery."""
    delivery = WebhookDelivery(
        client_id=hook.client_id,
        webhook_id=hook.id,
        event=event,
        payload=_envelope(event, f"evt_test_{uuid4().hex[:16]}", _sample(db, hook, event), test=True),
        next_at=now() + timedelta(days=1),  # the worker leaves it alone; sent right here
    )
    db.add(delivery)
    db.commit()
    db.refresh(delivery)
    await deliver(delivery.id, force=True)
    db.refresh(delivery)
    db.refresh(hook)
    return delivery
