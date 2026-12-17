"""WhatsApp (sidebar → WhatsApp): after a campaign call ends, send the lead an approved WhatsApp
template message from the client's own WhatsApp Business number, through Meta's WhatsApp Cloud API.

Setup, per client: the WhatsApp Business Account id, the phone number id and an access token (best a
permanent System User token with whatsapp_business_messaging and whatsapp_business_management).
Saving checks them with Meta and lists the account's message templates.

A template's variables ({{1}} or {{name}}), a media header's link and a dynamic link button's ending
are filled from the lead: the client maps each one to text with {{variables}} ({{first_name|there}},
{{phone}}, any imported column, {{business_name}}, {{callback_time}}) on the WhatsApp page.

Each campaign picks a template per trigger (TRIGGERS). When a lead's call ends that way, the message
is queued (WhatsAppMessage), at most one per trigger per lead per campaign, never to do-not-call
leads, and only for real phone calls. A worker (run_forever, started in app.main) sends it within
seconds, retrying when Meta is busy. "Not answered" goes either after the first missed call or
only once the campaign has used every try on the lead, as the campaign chooses.

"Sent" means Meta accepted the message. Whether it was then delivered or read, or why it couldn't be
(e.g. 131049: WhatsApp held back a marketing message for someone who gets too many), comes later
through Meta's webhook (handle_webhook). For that, the client points its Meta app's webhook at
WEBHOOK_PATH with verify_token(), and saves the app's App secret here: every event must be signed
with it. See docs/whatsapp-marketing-message-limits.md.

The same webhook brings the quick-reply buttons leads tap on those messages ("Interested", "Stop"):
app.outreach.callbacks decides what each tap does (call them back, reply, stop calling them). A
reply to a tap is a plain text message (kind "text"): WhatsApp allows those for 24 hours after the
person wrote or tapped, without a template.
"""

import asyncio
import hashlib
import hmac
import json
import re
from datetime import UTC, datetime, timedelta

import httpx
from loguru import logger
from sqlalchemy import func
from sqlmodel import Session, select

from app.core import config, crypto
from app.core.db import CallSession, Campaign, Client, Lead, WhatsAppAccount, WhatsAppMessage, engine
from app.outreach.leads import aware, lead_variables, now, render

GRAPH = f"https://graph.facebook.com/{config.WHATSAPP_GRAPH_VERSION}"
TIMEOUT_SECS = 15
MAX_TEMPLATE_PAGES = 10  # of 100 templates each
PHONE_CHANNELS = ("twilio", "exotel", "plivo")  # browser and chat tests never send

# What a campaign can send a template for: the call's ending. Do not call and wrong number are left
# out on purpose: the person asked not to be contacted, or isn't the person meant.
TRIGGERS: dict[str, tuple[str, str]] = {
    "not_answered": ("Not answered", "No answer or busy, or they picked up and nobody spoke."),
    "interested": ("Interested", "Wants the product or agreed to a next step."),
    "callback": ("Call back", "Asked to be called again later."),
    "not_interested": ("Not interested", "Clearly declined."),
    "no_decision": ("No decision", "Spoke, but nothing was decided."),
}
NOT_ANSWERED_WHEN = ("final", "first")  # once every try is used | after the first missed call

# Extra {{variables}} for messages, besides the lead's own (first_name, phone, imported columns...).
EXTRA_VARIABLES = {"business_name": "Your business name", "callback_time": "When they asked to be called back"}
# A variable named like one of these is filled with it by default.
DEFAULTABLE = ("first_name", "last_name", "name", "phone", "email", "business_name", "callback_time")

# Meta answers that are worth trying again later: rate limits and temporary trouble on its side.
RETRY_CODES = {1, 2, 4, 17, 341, 80007, 130429, 131000, 131016, 131056, 133004}
TOKEN_CODES = {190}  # the token expired or was revoked
PERMISSION_CODES = {3, 10, 200, 294}
FRIENDLY = {
    190: "Meta refused the access token: it expired or was revoked. Paste a new one (a permanent System User token doesn't expire).",
    131026: "Meta couldn't deliver it: the number may not be on WhatsApp.",
    131030: "This number isn't on your test number's list of allowed recipients. Add it in Meta's API Setup, or send from your real business number.",
    131031: "Meta has locked or restricted this WhatsApp Business account.",
    131042: "Meta refused it because of a payment problem on the WhatsApp Business account. Check its payment method in Meta Business Suite.",
    131047: "More than 24 hours have passed since the person last wrote to you, so only a template can be sent.",
    131049: "WhatsApp held this back, so it wasn't delivered: the person gets a lot of marketing messages and hasn't been reading them (or has a US number). Wait at least 24 hours before sending it again.",
    131050: "The person has turned off marketing messages from your business on WhatsApp. Don't send them marketing templates.",
    130472: "WhatsApp held this back: the person's number is part of a Meta experiment that limits marketing messages.",
    131051: "Meta doesn't support this message type.",
    132001: "This template doesn't exist in that language, or Meta hasn't approved it. Refresh templates on the WhatsApp page.",
    132007: "The template's content breaks one of Meta's policies.",
    132015: "Meta has paused this template because of its quality. Use another one.",
    132016: "Meta has turned this template off because of its quality. Use another one.",
    133010: "The sending number isn't registered with the WhatsApp Cloud API yet. Register it in Meta's API Setup.",
    368: "Meta has temporarily blocked this account for policy violations.",
}
RETRY_DELAYS = (60, 300, 1800, 7200)  # 1 min, 5 min, 30 min, 2 h; then failed
# Reported later by the webhook: how long Meta asks us to wait before sending again (None: don't).
WAIT_BEFORE_RESEND: dict[int, timedelta | None] = {131049: timedelta(hours=24), 131050: None}
WEBHOOK_PATH = "/api/integrations/whatsapp/webhook"
POLL_SECS = 15  # the worker also wakes as soon as a message is queued
BATCH = 50
CONCURRENCY = 4

_VAR = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
# Most characters Meta takes per filled-in value, by where it goes.
LIMITS = {"header": 60, "body": 700, "url": 500, "coupon": 15, "media": 2000}


class MetaError(Exception):
    def __init__(self, message: str, *, code: int | None = None, retry: bool = False):
        super().__init__(message)
        self.code = code
        self.retry = retry


# ---------------------------------------------------------------- Meta's Graph API


def _describe(status: int, data: dict) -> MetaError:
    err = data.get("error") if isinstance(data.get("error"), dict) else {}
    code = err.get("code") if isinstance(err.get("code"), int) else None
    subcode = err.get("error_subcode")
    detail = str((err.get("error_data") or {}).get("details") or err.get("error_user_msg") or err.get("message") or f"HTTP {status}")
    retry = status == 429 or status >= 500 or code in RETRY_CODES
    if code in FRIENDLY:
        text = FRIENDLY[code]
    elif code in PERMISSION_CODES:
        text = "The access token doesn't have permission for this. It needs whatsapp_business_messaging and whatsapp_business_management, with this WhatsApp account assigned to it."
    elif code == 100 and subcode == 33:
        text = "Meta found nothing with that id, or this access token can't see it. Check the ids in WhatsApp Manager and the token's access."
    elif retry:
        text = f"Meta is busy or rate-limiting: {detail}"
    else:
        text = f"{detail} (Meta error {code})" if code else detail
    return MetaError(text[:500], code=code, retry=retry)


async def graph(method: str, path: str, token: str, *, params: dict | None = None, json: dict | None = None) -> dict:
    """Call Meta's Graph API. path: "<id>/<edge>", or a paging URL Meta gave."""
    url = path if path.startswith("https://graph.facebook.com/") else f"{GRAPH}/{path}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECS) as http:
            r = await http.request(method, url, params=params, json=json, headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError as e:
        raise MetaError(f"Couldn't reach Meta ({e.__class__.__name__}).", retry=True) from e
    try:
        data = r.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    if r.status_code >= 400 or "error" in data:
        raise _describe(r.status_code, data)
    return data


async def check(business_account_id: str, phone_number_id: str, token: str) -> dict:
    """The number's details from Meta, after checking that the token sees it and that it belongs to
    that WhatsApp Business Account. Raises MetaError."""
    phone = await graph("GET", phone_number_id, token, params={"fields": "display_phone_number,verified_name,quality_rating"})
    numbers = await graph("GET", f"{business_account_id}/phone_numbers", token, params={"fields": "id", "limit": 100})
    if phone_number_id not in {str(n.get("id")) for n in numbers.get("data") or []}:
        raise MetaError("That phone number id isn't in this WhatsApp Business Account. Check both ids in WhatsApp Manager (or Meta's API Setup).")
    return {
        "display_phone": str(phone.get("display_phone_number") or ""),
        "verified_name": str(phone.get("verified_name") or ""),
        "quality_rating": str(phone.get("quality_rating") or ""),
    }


async def fetch_templates(business_account_id: str, token: str) -> list[dict]:
    """Every message template of the account (any status). Raises MetaError."""
    out: list[dict] = []
    path, params = f"{business_account_id}/message_templates", {"fields": "id,name,language,status,category,components", "limit": 100}
    for _ in range(MAX_TEMPLATE_PAGES):
        data = await graph("GET", path, token, params=params)
        for t in data.get("data") or []:
            if isinstance(t, dict) and t.get("name"):
                out.append({k: t.get(k) for k in ("id", "name", "language", "status", "category")} | {"components": t.get("components") or []})
        following = (data.get("paging") or {}).get("next")
        if not following:
            break
        path, params = following, None
    return sorted(out, key=lambda t: (str(t["name"]), str(t["language"])))


def token_of(account: WhatsAppAccount) -> str:
    return crypto.decrypt(account.secrets).get("access_token", "")


def connection(db: Session, client_id: str) -> WhatsAppAccount | None:
    return db.exec(select(WhatsAppAccount).where(WhatsAppAccount.client_id == client_id)).first()


# ---------------------------------------------------------------- delivery reports (Meta's webhook)


def webhook_url() -> str:
    """Where the client's Meta app sends webhooks: "" when this server's public address isn't set."""
    base = config.PUBLIC_BASE_URL or config.OAUTH_REDIRECT_BASE
    return f"{base}{WEBHOOK_PATH}" if base else ""


def verify_token() -> str:
    """What the client types as "Verify token" in its Meta app; Meta sends it back once, when the
    webhook is saved. One for the whole workspace: each event is trusted by its signature instead."""
    return crypto.derive("whatsapp-webhook-verify-token")[:32]


def app_secret_of(account: WhatsAppAccount) -> str:
    return crypto.decrypt(account.secrets).get("app_secret", "")


async def enable_delivery_reports(business_account_id: str, phone_number_id: str, token: str, app_secret: str) -> None:
    """Check that the App secret is the one of the app the token was made for, then subscribe that
    app to the WhatsApp Business Account's webhooks. Other apps subscribed to it (another system on
    the same number) keep theirs. Raises MetaError."""
    proof = hmac.new(app_secret.encode(), token.encode(), hashlib.sha256).hexdigest()
    try:
        await graph("GET", phone_number_id, token, params={"fields": "id", "appsecret_proof": proof})
    except MetaError as e:
        if "appsecret" in str(e).lower():
            raise MetaError(
                "That App secret isn't the one of the app this access token was made for. Copy it from the same app: Meta for Developers → your app → App settings → Basic → App secret."
            ) from e
        raise
    try:
        await graph("POST", f"{business_account_id}/subscribed_apps", token)
    except MetaError as e:
        raise MetaError(f"Couldn't turn on delivery reports for this WhatsApp account: {e}", code=e.code) from e


def valid_signature(body: bytes, signature: str, app_secret: str) -> bool:
    """Meta signs each webhook: X-Hub-Signature-256 = "sha256=" + HMAC-SHA256(App secret, raw body)."""
    if not app_secret or not signature.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.removeprefix("sha256="))


def _when(value: object) -> datetime:
    try:
        return datetime.fromtimestamp(int(str(value)), tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return now()


def _record_status(db: Session, client_ids: list[str], status: dict) -> None:
    wamid, kind = str(status.get("id") or ""), str(status.get("status") or "")
    if not wamid or kind not in ("delivered", "read", "failed"):
        return  # "sent" we know already
    message = db.exec(select(WhatsAppMessage).where(WhatsAppMessage.wa_message_id == wamid, WhatsAppMessage.client_id.in_(client_ids))).first()
    if message is None or message.status != "sent":
        return  # not ours (another system on the same number), or already failed / being sent again
    at = _when(status.get("timestamp"))
    if kind == "failed":
        if message.delivered_at is not None:
            return
        errors = status.get("errors") if isinstance(status.get("errors"), list) else []
        err = errors[0] if errors and isinstance(errors[0], dict) else {}
        code = err.get("code") if isinstance(err.get("code"), int) else None
        detail = str((err.get("error_data") or {}).get("details") or err.get("message") or err.get("title") or "")
        text = FRIENDLY.get(code) if code is not None else None
        if not text:
            text = (detail or "WhatsApp couldn't deliver it.") + (f" (Meta error {code})" if code else "")
        message.status, message.error, message.error_code, message.failed_at = "failed", text[:500], code, at
    else:
        message.delivered_at = message.delivered_at or at  # "read" can arrive before "delivered"
        if kind == "read":
            message.read_at = message.read_at or at
    db.add(message)


def button_tap(message: dict) -> dict | None:
    """A quick-reply button tap from the webhook's "messages" list, or None for anything else (text
    the person typed, media...). Template buttons arrive as type "button"; buttons of interactive
    messages as "interactive" / "button_reply". context.id is the id of our message they tapped on."""
    if not isinstance(message, dict):
        return None
    kind = message.get("type")
    if kind == "button":
        button = message.get("button") if isinstance(message.get("button"), dict) else {}
        text, payload = button.get("text"), button.get("payload")
    elif kind == "interactive":
        interactive = message.get("interactive") if isinstance(message.get("interactive"), dict) else {}
        button = interactive.get("button_reply") if isinstance(interactive.get("button_reply"), dict) else {}
        text, payload = button.get("title"), button.get("id")
    else:
        return None
    context = message.get("context") if isinstance(message.get("context"), dict) else {}
    tap = {
        "id": str(message.get("id") or "")[:200],
        "context": str(context.get("id") or "")[:200],
        "text": str(text or "").strip()[:200],
        "payload": str(payload or "").strip()[:200],
        "at": _when(message.get("timestamp")),
    }
    return tap if tap["id"] and tap["context"] and (tap["text"] or tap["payload"]) else None


def handle_webhook(db: Session, body: bytes, signature: str) -> bool:
    """Meta's webhook: record delivered / read / failed for the messages we sent, and act on the
    buttons leads tap on them (app.outreach.callbacks). False (nothing recorded) when the events are
    for a connected account but aren't signed with its App secret. Events for numbers that aren't
    connected here are ignored. The caller commits."""
    from app.outreach import callbacks  # avoids an import cycle at load

    try:
        data = json.loads(body or b"{}")
    except ValueError:
        return False
    entries = [e for e in (data.get("entry") or []) if isinstance(e, dict)] if isinstance(data, dict) else []
    wabas = {str(e.get("id")) for e in entries if e.get("id")}
    accounts = db.exec(select(WhatsAppAccount).where(WhatsAppAccount.business_account_id.in_(wabas))).all() if wabas else []
    if not accounts:
        return True
    trusted = [a for a in accounts if valid_signature(body, signature, app_secret_of(a))]
    if not trusted:
        return False
    for entry in entries:
        client_ids = [a.client_id for a in trusted if a.business_account_id == str(entry.get("id"))]
        if not client_ids:
            continue
        for change in entry.get("changes") or []:
            value = change.get("value") if isinstance(change, dict) and change.get("field") == "messages" else None
            if not isinstance(value, dict):
                continue
            for status in value.get("statuses") or []:
                if isinstance(status, dict):
                    _record_status(db, client_ids, status)
            for message in value.get("messages") or []:
                if tap := button_tap(message):
                    callbacks.on_tap(db, client_ids, tap)
    return True


def resend_blocked(message: WhatsAppMessage) -> str:
    """Why this failed message shouldn't be sent again yet ("" if it may be)."""
    if message.error_code not in WAIT_BEFORE_RESEND:
        return ""
    wait = WAIT_BEFORE_RESEND[message.error_code]
    if wait is None:
        return message.error or "WhatsApp won't deliver marketing messages to this person."
    failed_at = aware(message.failed_at)
    if failed_at and now() < failed_at + wait:
        return f"WhatsApp held this back and asks to wait at least 24 hours before sending it again. Try after {(failed_at + wait).strftime('%d %b %H:%M')} UTC."
    return ""


# ---------------------------------------------------------------- templates and their variables


def template_key(name: str, language: str) -> str:
    return f"{name}:{language}"


def _vars(text: object) -> list[str]:
    """A text's variables in the order Meta wants them: {{1}}, {{2}}... by number; named ones as written."""
    found = list(dict.fromkeys(_VAR.findall(str(text or ""))))
    return sorted(found, key=int) if found and all(v.isdigit() for v in found) else found


def _first(value: object) -> str:
    while isinstance(value, list):
        value = value[0] if value else ""
    return str(value or "")


def describe_template(t: dict) -> dict:
    """What the WhatsApp page and the sender need to know about a template: its texts, the slots to
    fill (variables, media link, link-button ending, coupon code) and why it can't be sent, if so."""
    slots: list[dict] = []
    problem = ""
    header: dict = {}
    body = footer = ""
    buttons: list[dict] = []
    if str(t.get("category", "")).upper() == "AUTHENTICATION":
        problem = "One-time-code (authentication) templates can't be sent as follow-ups."
    for comp in t.get("components") or []:
        kind = str(comp.get("type", "")).upper()
        example = comp.get("example") or {}
        if kind == "HEADER":
            fmt = str(comp.get("format", "TEXT")).upper()
            header = {"format": fmt, "text": str(comp.get("text") or "")}
            if fmt == "TEXT":
                named = {x.get("param_name"): x.get("example") for x in example.get("header_text_named_params") or [] if isinstance(x, dict)}
                positional = example.get("header_text") or []
                for i, v in enumerate(_vars(comp.get("text"))):
                    hint = named.get(v) or (_first(positional[i]) if i < len(positional) else "")
                    slots.append({"id": f"header:{v}", "part": "header", "var": v, "label": f"Header {{{{{v}}}}}", "example": str(hint or "")})
            elif fmt in ("IMAGE", "VIDEO", "DOCUMENT"):
                # Meta's example for a media header is an upload handle, not a link: nothing to show.
                slots.append({"id": "header:media", "part": "media", "var": fmt.lower(), "label": f"{fmt.title()} link", "example": ""})
            else:
                problem = problem or f"Templates with a {fmt.lower()} header can't be sent yet."
        elif kind == "BODY":
            body = str(comp.get("text") or "")
            named = {x.get("param_name"): x.get("example") for x in example.get("body_text_named_params") or [] if isinstance(x, dict)}
            positional = (example.get("body_text") or [[]])[0] or []
            for i, v in enumerate(_vars(body)):
                hint = named.get(v) or (_first(positional[i]) if i < len(positional) else "")
                slots.append({"id": f"body:{v}", "part": "body", "var": v, "label": f"{{{{{v}}}}}", "example": str(hint or "")})
        elif kind == "FOOTER":
            footer = str(comp.get("text") or "")
        elif kind == "BUTTONS":
            for i, b in enumerate(comp.get("buttons") or []):
                btype = str(b.get("type", "")).upper()
                buttons.append({"type": btype, "text": str(b.get("text") or "")})
                if btype == "URL" and _VAR.search(str(b.get("url") or "")):
                    slots.append({"id": f"button:{i}", "part": "url", "var": str(i), "label": f"Link ending for “{b.get('text', '')}”", "example": _first(b.get("example"))})
                elif btype == "COPY_CODE":
                    slots.append({"id": f"button:{i}", "part": "coupon", "var": str(i), "label": "Coupon code", "example": _first(b.get("example"))})
                elif btype not in ("QUICK_REPLY", "PHONE_NUMBER", "URL", "VOICE_CALL"):
                    problem = problem or f"Templates with a {btype.lower().replace('_', ' ')} button can't be sent yet."
        else:
            problem = problem or f"Templates with a {kind.lower().replace('_', ' ')} can't be sent yet."
    return {
        "key": template_key(str(t.get("name")), str(t.get("language"))),
        "name": str(t.get("name")),
        "language": str(t.get("language")),
        "status": str(t.get("status") or "").upper(),
        "category": str(t.get("category") or "").upper(),
        "header": header,
        "body": body,
        "footer": footer,
        "buttons": buttons,
        "slots": slots,
        "problem": problem,
    }


def _default(slot: dict) -> str:
    if slot["part"] in ("header", "body"):
        if slot["part"] == "body" and slot["var"] == "1":
            return "{{first_name|there}}"
        if slot["var"] in DEFAULTABLE:
            return f"{{{{{slot['var']}}}}}"
    return ""


def templates_out(account: WhatsAppAccount) -> list[dict]:
    """The account's templates, each with what fills its slots and whether it can be sent."""
    out = []
    saved = account.template_params or {}
    for t in account.templates or []:
        info = describe_template(t)
        params = saved.get(info["key"]) or {}
        for slot in info["slots"]:
            slot["value"] = str(params.get(slot["id"], _default(slot)))
        if info["problem"]:
            why = info["problem"]
        elif info["status"] != "APPROVED":
            why = f"Meta hasn't approved it (status: {info['status'].lower() or 'unknown'})."
        elif missing := [s["label"] for s in info["slots"] if not s["value"].strip()]:
            why = f"Fill in {', '.join(missing)} on the WhatsApp page."
        else:
            why = ""
        out.append({**info, "ready": not why, "not_ready": why})
    return out


def find_template(account: WhatsAppAccount, name: str, language: str) -> dict | None:
    key = template_key(name, language)
    return next((t for t in templates_out(account) if t["key"] == key), None)


def _clean(text: str, limit: int) -> str:
    # Meta refuses new lines, tabs and runs of spaces inside a variable's value.
    return re.sub(r"\s+", " ", text).strip()[:limit]


def fill(template: dict, values: dict[str, str]) -> tuple[list[dict], str]:
    """The template's components with every slot filled from `values` (the lead's variables), and
    the body as the person will read it. Raises ValueError when a slot comes out empty."""
    header: list[dict] = []
    body: list[dict] = []
    buttons: list[dict] = []
    filled: dict[str, str] = {}
    for slot in template["slots"]:
        text = _clean(render(slot["value"], values), LIMITS[slot["part"]])
        if not text:
            raise ValueError(f"{slot['label']} of the template {template['name']} came out empty for this lead. Give it a fallback on the WhatsApp page, e.g. {{{{first_name|there}}}}.")
        filled[slot["id"]] = text
        named = {} if slot["var"].isdigit() else {"parameter_name": slot["var"]}
        if slot["part"] == "media":
            if not text.startswith("https://"):
                raise ValueError(f"The {slot['var']} link of the template {template['name']} must start with https://.")
            header.append({"type": slot["var"], slot["var"]: {"link": text}})
        elif slot["part"] == "header":
            header.append({"type": "text", "text": text, **named})
        elif slot["part"] == "body":
            body.append({"type": "text", "text": text, **named})
        elif slot["part"] == "url":
            buttons.append({"type": "button", "sub_type": "url", "index": slot["var"], "parameters": [{"type": "text", "text": text}]})
        elif slot["part"] == "coupon":
            buttons.append({"type": "button", "sub_type": "copy_code", "index": slot["var"], "parameters": [{"type": "coupon_code", "coupon_code": text}]})
    components = ([{"type": "header", "parameters": header}] if header else []) + ([{"type": "body", "parameters": body}] if body else []) + buttons
    preview = _VAR.sub(lambda m: filled.get(f"body:{m.group(1)}", m.group(0)), template["body"])
    return components, preview


def message_values(db: Session, client_id: str, lead: Lead | None, phone: str = "") -> dict[str, str]:
    client = db.get(Client, client_id)
    values = {"business_name": client.name if client else "", "phone": phone}
    if lead is not None:
        values["callback_time"] = lead.callback_time
        values.update({k: v for k, v in lead_variables(lead).items() if v})
    return values


def new_message(db: Session, account: WhatsAppAccount, lead: Lead | None, phone: str, name: str, language: str) -> WhatsAppMessage:
    """A message to queue (not added to the session). When it can't be built (template gone, a
    variable empty), it comes back already failed, with the reason, so the log shows it."""
    message = WhatsAppMessage(client_id=account.client_id, lead_id=lead.id if lead else "", to_phone=phone, template=name, language=language)
    template = find_template(account, name, language)
    if template is None:
        message.status, message.error = "failed", f"The template {name} ({language}) isn't in your WhatsApp account any more. Refresh templates on the WhatsApp page."
        return message
    if not template["ready"]:
        message.status, message.error = "failed", f"The template {name} can't be sent: {template['not_ready']}"
        return message
    try:
        message.components, message.preview = fill(template, message_values(db, account.client_id, lead, phone))
    except ValueError as e:
        message.status, message.error = "failed", str(e)
    return message


TEXT_LIMIT = 4096  # most characters Meta takes in a text message


def new_text(account: WhatsAppAccount, lead: Lead | None, phone: str, text: str) -> WhatsAppMessage:
    """A plain text message to queue (not added to the session): the reply to a button the lead
    tapped. WhatsApp only allows it within 24 hours of the tap, so it is sent right away."""
    return WhatsAppMessage(client_id=account.client_id, lead_id=lead.id if lead else "", to_phone=phone, kind="text", trigger="reply", preview=text[:TEXT_LIMIT])


def queue_for_call(db: Session, call: CallSession, trigger: str, *, final: bool = True) -> None:
    """A campaign call ended with `trigger`: queue the campaign's template for it, if it has one.
    final: no more tries are coming for this lead. Never raises; the caller commits."""
    try:
        if trigger not in TRIGGERS or not call.campaign_id or not call.lead_id or call.channel not in PHONE_CHANNELS:
            return
        campaign = db.get(Campaign, call.campaign_id)
        choice = (campaign.whatsapp or {}).get(trigger) if campaign else None
        if not choice or not choice.get("name"):
            return
        if trigger == "not_answered" and choice.get("when", "final") == "final" and not final:
            return
        account = connection(db, campaign.client_id)
        lead = db.get(Lead, call.lead_id)
        if account is None or not account.enabled or lead is None or lead.do_not_call:
            return
        dedupe = f"{campaign.id}:{lead.id}:{trigger}"
        if db.exec(select(WhatsAppMessage.id).where(WhatsAppMessage.dedupe_key == dedupe)).first():
            return
        message = new_message(db, account, lead, lead.phone, str(choice["name"]), str(choice.get("language", "")))
        message.campaign_id, message.call_id, message.trigger, message.dedupe_key = campaign.id, call.id, trigger, dedupe
        db.add(message)
        _wake_soon()
    except Exception as e:
        logger.warning(f"Couldn't queue the WhatsApp message for call {call.id}: {e}")


def clean_choices(db: Session, client_id: str, choices: dict[str, dict]) -> dict[str, dict]:
    """A campaign's trigger -> template choices, checked against the client's WhatsApp account.
    Raises ValueError with what to fix."""
    picked = {k: v for k, v in (choices or {}).items() if v and v.get("name")}
    if not picked:
        return {}
    account = connection(db, client_id)
    if account is None:
        raise ValueError("Connect WhatsApp first (sidebar → WhatsApp), or turn the WhatsApp follow-ups off.")
    out = {}
    for trigger, choice in picked.items():
        if trigger not in TRIGGERS:
            raise ValueError(f"Unknown WhatsApp trigger: {trigger}")
        name, language = str(choice["name"]), str(choice.get("language", ""))
        template = find_template(account, name, language)
        if template is None:
            raise ValueError(f"The WhatsApp template {name} ({language}) isn't in your account. Refresh templates on the WhatsApp page.")
        if not template["ready"]:
            raise ValueError(f"The WhatsApp template {name} can't be sent yet: {template['not_ready']}")
        out[trigger] = {"name": name, "language": language}
        if trigger == "not_answered":
            out[trigger]["when"] = choice.get("when") if choice.get("when") in NOT_ANSWERED_WHEN else "final"
    return out


# ---------------------------------------------------------------- payloads


def account_out(account: WhatsAppAccount) -> dict:
    token = token_of(account)
    data = account.model_dump(exclude={"secrets", "templates", "template_params"})  # the token never leaves the server
    data["token_set"] = bool(token)
    data["token_hint"] = f"…{token[-4:]}" if len(token) > 16 else ""
    data["delivery_reports"] = bool(app_secret_of(account))  # the App secret is saved: webhooks are trusted
    return data


def message_out(message: WhatsAppMessage, leads: dict[str, Lead], campaigns: dict[str, Campaign]) -> dict:
    lead = leads.get(message.lead_id)
    campaign = campaigns.get(message.campaign_id)
    return {
        **message.model_dump(exclude={"components", "dedupe_key"}),
        "lead_name": " ".join(p for p in (lead.first_name, lead.last_name) if p) if lead else "",
        "campaign_name": campaign.name if campaign else "",
    }


def message_state(message: WhatsAppMessage) -> str:
    """pending | sent | delivered | read | failed: "sent" refined by Meta's delivery reports."""
    if message.status == "sent":
        return "read" if message.read_at else "delivered" if message.delivered_at else "sent"
    return message.status


def counts(db: Session, client_id: str = "", campaign_id: str = "") -> dict[str, int]:
    query = select(WhatsAppMessage.status, func.count()).group_by(WhatsAppMessage.status)
    scope = WhatsAppMessage.campaign_id == campaign_id if campaign_id else WhatsAppMessage.client_id == client_id
    found = {status: n for status, n in db.exec(query.where(scope)).all()}
    out = {s: found.get(s, 0) for s in ("pending", "sent", "failed")}
    # Of the sent ones, what Meta's webhook confirmed (0 without delivery reports).
    for key, column in (("delivered", WhatsAppMessage.delivered_at), ("read", WhatsAppMessage.read_at)):
        out[key] = db.exec(select(func.count()).select_from(WhatsAppMessage).where(scope, WhatsAppMessage.status == "sent", column.is_not(None))).one()
    return out


# ---------------------------------------------------------------- sending

_loop: asyncio.AbstractEventLoop | None = None
_wake: asyncio.Event | None = None
_inflight: set[str] = set()


def _wake_soon() -> None:
    """Nudge the worker to send within a second (after the caller's commit). Safe from any thread."""
    loop, wake = _loop, _wake
    if loop is None or wake is None or loop.is_closed():
        return
    try:
        loop.call_soon_threadsafe(loop.call_later, 1.0, wake.set)
    except RuntimeError:
        pass


def payload_of(message: WhatsAppMessage) -> dict:
    to = message.to_phone.lstrip("+")
    if message.kind == "text":
        return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "text", "text": {"preview_url": False, "body": message.preview}}
    template: dict = {"name": message.template, "language": {"code": message.language}}
    if message.components:
        template["components"] = message.components
    return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "template", "template": template}


def wake_sender() -> None:
    """Send queued messages within a second (after the caller's commit)."""
    _wake_soon()


async def send(message_id: str) -> None:
    """Send one queued message and record Meta's answer (sent, retry later, or failed)."""
    if message_id in _inflight:
        return
    _inflight.add(message_id)
    try:
        with Session(engine) as db:
            message = db.get(WhatsAppMessage, message_id)
            if message is None or message.status != "pending":
                return
            account = connection(db, message.client_id)
            if account is None or not account.enabled:
                message.status, message.error = "failed", "Not sent: WhatsApp was disconnected or turned off."
                db.add(message)
                db.commit()
                return
            token, path, payload = token_of(account), f"{account.phone_number_id}/messages", payload_of(message)
        error: MetaError | None = None
        data: dict = {}
        try:
            data = await graph("POST", path, token, json=payload)
        except MetaError as e:
            error = e
        with Session(engine) as db:
            message = db.get(WhatsAppMessage, message_id)
            if message is None:
                return
            stamp = now()
            message.attempts += 1
            if error is None:
                message.status, message.error, message.sent_at = "sent", "", stamp
                message.wa_message_id = str(((data.get("messages") or [{}])[0] or {}).get("id") or "")[:200]
            elif error.retry and message.trigger != "test" and message.attempts <= len(RETRY_DELAYS):
                message.error = str(error)
                message.next_at = stamp + timedelta(seconds=RETRY_DELAYS[message.attempts - 1])
            else:
                message.status, message.error = "failed", str(error)
            db.add(message)
            if error is not None and error.code in TOKEN_CODES | PERMISSION_CODES:
                account = connection(db, message.client_id)
                if account is not None:
                    account.status, account.status_detail, account.updated_at = "error", str(error), stamp
                    db.add(account)
            db.commit()
            if error is not None:
                logger.warning(f"WhatsApp message {message_id} attempt {message.attempts}: {error}")
    except Exception:
        logger.exception(f"WhatsApp message {message_id} failed unexpectedly")
    finally:
        _inflight.discard(message_id)


async def send_due() -> int:
    with Session(engine) as db:
        due = db.exec(
            select(WhatsAppMessage.id).where(WhatsAppMessage.status == "pending", WhatsAppMessage.next_at <= now()).order_by(WhatsAppMessage.next_at).limit(BATCH)
        ).all()
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(message_id: str) -> None:
        async with gate:
            await send(message_id)

    await asyncio.gather(*(one(m) for m in due if m not in _inflight))
    return len(due)


def resend(db: Session, message: WhatsAppMessage) -> None:
    """Try a failed message again. The caller commits."""
    message.status, message.attempts, message.next_at, message.error = "pending", 0, now(), ""
    message.error_code, message.wa_message_id = None, ""  # a late report about the old copy mustn't touch this one
    message.delivered_at = message.read_at = message.failed_at = None
    db.add(message)
    _wake_soon()


async def run_forever() -> None:
    global _loop, _wake
    _loop, _wake = asyncio.get_running_loop(), asyncio.Event()
    logger.info("WhatsApp sender started")
    while True:
        try:
            try:
                await asyncio.wait_for(_wake.wait(), timeout=POLL_SECS)
            except TimeoutError:
                pass
            _wake.clear()
            if await send_due() >= BATCH:
                _wake.set()  # more are waiting
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("WhatsApp sender tick failed")
            await asyncio.sleep(5)
