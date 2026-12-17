"""Call-me-back taps: a lead taps a quick-reply button such as "Interested" on a campaign's WhatsApp
message, gets a short reply ("Our team will call you shortly"), and VoicePilot calls them back with
the campaign's agent and number, even after the campaign has finished.

Each campaign chooses, when it's created or later under WhatsApp follow-ups (Campaign.callback):
- what each quick-reply button of its templates does: call them back, mark them not interested,
  stop calling them (do not call), or nothing;
- a tap outside the calling hours: wait for the next calling hours (the reply says when), or call
  right away;
- how long after the message a tap still gets a call. A later tap isn't called; Slack is told;
- how many calls one tap gets, and the wait between them;
- the replies, and optionally what the agent says first on the callback.

A tap that asks for a call becomes a CallbackRequest. The campaign runner (app.outreach.campaigns)
calls due requests before the campaign's own leads, within the same limits on calls at once,
whatever the campaign's status, except while it is paused: then they wait until it is resumed.
Leads marked do not call are never called; Slack is told so a person can decide. A lead has at most
one open request: tapping again, or Meta sending the same webhook twice, doesn't call twice.

On the call, the agent is told why it is calling (call_context), so it doesn't open with a cold pitch.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from loguru import logger
from sqlmodel import Session, select

from app.core.db import CallbackRequest, CallSession, Campaign, CampaignEntry, Client, Lead, WhatsAppAccount, WhatsAppMessage
from app.integrations import whatsapp
from app.outreach.campaigns import CALLBACK_OPEN, IST, in_window, next_window_start
from app.outreach.leads import aware, display_name, now, render

# What a quick-reply button can do.
ACTIONS: dict[str, str] = {
    "call": "Call them back",
    "not_interested": "Mark not interested",
    "stop": "Stop: never call again",
    "none": "Do nothing",
}
AFTER_HOURS = ("wait", "now")  # a tap outside calling hours: call at the next calling hours | right away
OPEN = CALLBACK_OPEN  # requests still to be called
STATUSES = (*OPEN, "done", "unreachable", "skipped", "cancelled")

DEFAULT_REPLY_NOW = "Thank you! Our team will call you shortly."
DEFAULT_REPLY_LATER = "Thank you! Our team will call you {{call_time}}."
DEFAULTS: dict = {
    "enabled": False,
    "buttons": {},  # button text -> action
    "after_hours": "wait",
    "valid_days": 7,
    "max_attempts": 2,
    "retry_gap_minutes": 15,
    "greeting": "",  # what the agent says first on a callback ("" = its usual greeting)
    "reply_now": DEFAULT_REPLY_NOW,  # when the call goes out now
    "reply_later": DEFAULT_REPLY_LATER,  # when it waits for the calling hours; {{call_time}} says when
    "reply_late": "",  # to a tap after valid_days ("" = no reply)
}
LIMITS = {"valid_days": (1, 30), "max_attempts": (1, 3), "retry_gap_minutes": (5, 240)}
REPLY_CHARS = 1000
GREETING_CHARS = 500
BUTTON_CHARS = 60  # Meta allows 25 for a quick reply; a little room for other button kinds


# ---------------------------------------------------------------- a campaign's settings


def settings_of(campaign: Campaign) -> dict:
    return {**DEFAULTS, **(campaign.callback or {})}


def quick_replies(account: WhatsAppAccount | None, choices: dict[str, dict]) -> list[str]:
    """The quick-reply buttons of the templates a campaign sends, each once, in order."""
    out: list[str] = []
    if account is None:
        return out
    for choice in (choices or {}).values():
        template = whatsapp.find_template(account, str(choice.get("name", "")), str(choice.get("language", "")))
        for button in (template or {}).get("buttons") or []:
            if button.get("type") == "QUICK_REPLY" and button.get("text") and button["text"] not in out:
                out.append(button["text"])
    return out


def _bounded(raw: dict, key: str) -> int:
    lo, hi = LIMITS[key]
    try:
        value = int(raw.get(key, DEFAULTS[key]))
    except (TypeError, ValueError):
        raise ValueError(f"{key.replace('_', ' ').capitalize()} must be a number.") from None
    if not lo <= value <= hi:
        raise ValueError(f"{key.replace('_', ' ').capitalize()} must be between {lo} and {hi}.")
    return value


def _text(raw: dict, key: str, limit: int, label: str) -> str:
    value = str(raw.get(key) if raw.get(key) is not None else DEFAULTS[key]).strip()
    if len(value) > limit:
        raise ValueError(f"{label} is too long (at most {limit} characters).")
    return value


def clean_settings(db: Session, client_id: str, choices: dict[str, dict], raw: dict | None) -> dict:
    """A campaign's button-tap settings, checked against the templates it sends (choices, already
    cleaned). {} when turned off. Raises ValueError with what to fix."""
    if not raw or not raw.get("enabled"):
        return {}
    buttons = quick_replies(whatsapp.connection(db, client_id), choices)
    if not buttons:
        raise ValueError(
            "None of this campaign's WhatsApp templates has a quick-reply button (like “Interested”). Pick one that has, or turn off acting on button taps."
        )
    mapping: dict[str, str] = {}
    for text, action in (raw.get("buttons") or {}).items():
        text = str(text).strip()[:BUTTON_CHARS]
        if not text:
            continue
        if action not in ACTIONS:
            raise ValueError(f"Choose what the “{text}” button does.")
        mapping[text] = action  # "none" kept too, so the choice is remembered
    if not any(action != "none" for action in mapping.values()):
        raise ValueError("Choose what at least one button does, or turn off acting on button taps.")
    after_hours = raw.get("after_hours", DEFAULTS["after_hours"])
    if after_hours not in AFTER_HOURS:
        raise ValueError("Choose what happens when someone taps outside the calling hours.")
    return {
        "enabled": True,
        "buttons": mapping,
        "after_hours": after_hours,
        "valid_days": _bounded(raw, "valid_days"),
        "max_attempts": _bounded(raw, "max_attempts"),
        "retry_gap_minutes": _bounded(raw, "retry_gap_minutes"),
        "greeting": _text(raw, "greeting", GREETING_CHARS, "The callback greeting"),
        "reply_now": _text(raw, "reply_now", REPLY_CHARS, "The reply"),
        "reply_later": _text(raw, "reply_later", REPLY_CHARS, "The reply outside calling hours"),
        "reply_late": _text(raw, "reply_late", REPLY_CHARS, "The reply to late taps"),
    }


def action_for(settings: dict, tap: dict) -> str:
    """What the tapped button does: matched on its text, or on its payload (for a template's quick
    reply, Meta sends the button's text as the payload unless the sender set another)."""
    buttons = {str(k).strip().casefold(): v for k, v in (settings.get("buttons") or {}).items()}
    for key in (tap.get("text"), tap.get("payload")):
        if key and (action := buttons.get(key.strip().casefold())):
            return action
    return "none"


# ---------------------------------------------------------------- times, in words


def _clock(local: datetime) -> str:
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def when_words(at: datetime, stamp: datetime) -> str:
    """"today at 9:00 AM", "tomorrow at 9:00 AM", "on Monday at 9:00 AM" (India time)."""
    local, today = aware(at).astimezone(IST), stamp.astimezone(IST).date()
    days = (local.date() - today).days
    if days == 0:
        day = "today"
    elif days == 1:
        day = "tomorrow"
    elif days == -1:
        day = "yesterday"
    elif 1 < days < 7:
        day = f"on {local.strftime('%A')}"
    else:
        day = f"on {local.strftime('%A')} {local.day} {local.strftime('%B')}"
    return f"{day} at {_clock(local)}"


# ---------------------------------------------------------------- a tap (from Meta's webhook)


def on_tap(db: Session, client_ids: list[str], tap: dict) -> None:
    """A lead tapped a quick-reply button on one of our messages (whatsapp.button_tap). Records it on
    the message and does what the campaign set for that button. Never raises: one odd event mustn't
    fail the webhook for the others. The caller commits."""
    try:
        _on_tap(db, client_ids, tap)
    except Exception:
        logger.exception(f"Couldn't handle the WhatsApp button tap {tap.get('id')}")


def _on_tap(db: Session, client_ids: list[str], tap: dict) -> None:
    message = db.exec(select(WhatsAppMessage).where(WhatsAppMessage.wa_message_id == tap["context"], WhatsAppMessage.client_id.in_(client_ids))).first()
    if message is None:
        return  # a reply to a message we didn't send (another system on the same number)
    if message.reply_id == tap["id"]:
        return  # Meta sent the same tap again
    last = aware(message.replied_at)
    if last is not None and tap["at"] < last:
        return  # an older tap arriving late: the newer one stands
    button = tap["text"] or tap["payload"]
    message.reply, message.replied_at, message.reply_id = button, tap["at"], tap["id"]
    db.add(message)

    campaign = db.get(Campaign, message.campaign_id) if message.campaign_id else None
    lead = db.get(Lead, message.lead_id) if message.lead_id else None
    if campaign is None or lead is None or lead.client_id != campaign.client_id:
        return  # a test message, or the lead was deleted: only logged
    settings = settings_of(campaign)
    if not settings.get("enabled"):
        return
    action = action_for(settings, tap)
    stamp = now()
    if action == "call":
        _request_call(db, campaign, lead, message, tap, settings, stamp)
    elif action in ("stop", "not_interested"):
        if action == "stop":
            lead.do_not_call = True
        lead.outcome = "do_not_call" if action == "stop" else "not_interested"
        lead.updated_at = stamp
        db.add(lead)
        for request in db.exec(select(CallbackRequest).where(CallbackRequest.lead_id == lead.id, CallbackRequest.status.in_(("queued", "retry")))).all():
            request.status, request.detail, request.updated_at = "cancelled", f"They tapped “{button}” on WhatsApp.", stamp
            db.add(request)
        # Nor does the campaign try them again.
        for entry in db.exec(select(CampaignEntry).where(CampaignEntry.lead_id == lead.id, CampaignEntry.status.in_(("queued", "retry")))).all():
            entry.status, entry.outcome, entry.updated_at = "skipped", lead.outcome, stamp
            db.add(entry)
        logger.info(f"Lead {lead.id} tapped “{button}” on WhatsApp: {action}")


def _request_call(db: Session, campaign: Campaign, lead: Lead, message: WhatsAppMessage, tap: dict, settings: dict, stamp: datetime) -> None:
    if db.exec(select(CallbackRequest.id).where(CallbackRequest.reply_id == tap["id"])).first():
        return
    request = CallbackRequest(
        client_id=campaign.client_id,
        campaign_id=campaign.id,
        lead_id=lead.id,
        message_id=message.id,
        reply_id=tap["id"],
        button=tap["text"] or tap["payload"],
        tapped_at=tap["at"],
        any_time=settings["after_hours"] == "now",
        max_attempts=settings["max_attempts"],
        retry_gap_minutes=settings["retry_gap_minutes"],
        created_at=stamp,
        updated_at=stamp,
    )
    sent = aware(message.sent_at) or aware(message.created_at)
    late = sent is not None and tap["at"] - sent > timedelta(days=settings["valid_days"])
    if lead.do_not_call or late:
        # Not called back: say so once per message, however often they tap.
        if db.exec(select(CallbackRequest.id).where(CallbackRequest.message_id == message.id, CallbackRequest.status == "skipped")).first():
            return
    if lead.do_not_call:
        _skip(db, request, "Marked do not call, so VoicePilot didn't call them back. Call them yourself if they should be called.")
        return
    if late:
        days = max(1, round((tap["at"] - sent).total_seconds() / 86400))
        _skip(db, request, f"Tapped {days} days after the message; this campaign calls back only within {settings['valid_days']} day{'s' if settings['valid_days'] != 1 else ''}.")
        _reply(db, campaign, lead, message, request, settings["reply_late"], "")
        return
    if db.exec(select(CallbackRequest.id).where(CallbackRequest.lead_id == lead.id, CallbackRequest.status.in_(OPEN))).first():
        return  # already being called back: no second call, no second reply

    if campaign.status != "paused" and not request.any_time and not in_window(campaign, stamp):
        request.next_attempt_at = next_window_start(campaign, stamp) or stamp
        text, call_time = settings["reply_later"], when_words(request.next_attempt_at, stamp)
    else:
        # Now (a paused campaign's callbacks wait until it is resumed, which may well be soon).
        request.next_attempt_at = stamp
        text, call_time = settings["reply_now"], "shortly"
    db.add(request)
    _reply(db, campaign, lead, message, request, text, call_time)
    logger.info(f"Lead {lead.id} tapped “{request.button}” on WhatsApp: call back {call_time}")


def _skip(db: Session, request: CallbackRequest, why: str) -> None:
    from app.integrations import slack  # avoids an import cycle at load

    request.status, request.detail = "skipped", why
    db.add(request)
    slack.notify_callback(db, request)
    logger.info(f"Callback for lead {request.lead_id} not placed: {why}")


def _reply(db: Session, campaign: Campaign, lead: Lead, message: WhatsAppMessage, request: CallbackRequest, text: str, call_time: str) -> None:
    """Queue the text reply to the tap, if the campaign has one."""
    if not text.strip():
        return
    account = whatsapp.connection(db, campaign.client_id)
    if account is None:
        return
    values = {**whatsapp.message_values(db, campaign.client_id, lead, message.to_phone), "call_time": call_time}
    body = render(text, values).strip()
    if not body:
        return
    reply = whatsapp.new_text(account, lead, message.to_phone, body)
    reply.campaign_id, reply.dedupe_key = campaign.id, f"reply:{request.reply_id}"
    db.add(reply)
    request.reply_message_id = reply.id
    whatsapp.wake_sender()


# ---------------------------------------------------------------- after a conversation


def after_conversation(db: Session, call: CallSession, outcome: str = "") -> None:
    """An answered call was a real conversation (the after-call analysis found a person, or
    couldn't run). A callback call: keep its outcome, and the campaign needn't try the lead again.
    Any other call (a campaign retry, a manual or inbound call): a callback still waiting would ring
    them again for nothing. The caller commits."""
    if not call.lead_id:
        return
    stamp = now()
    request = for_call(db, call.id)
    if request is not None:
        if outcome:
            request.outcome = outcome
            request.updated_at = stamp
            db.add(request)
        pending = select(CampaignEntry).where(CampaignEntry.campaign_id == request.campaign_id, CampaignEntry.lead_id == call.lead_id, CampaignEntry.status.in_(("queued", "retry")))
        for entry in db.exec(pending).all():
            entry.status, entry.updated_at = "done", stamp
            entry.outcome = outcome or entry.outcome
            db.add(entry)
    waiting = select(CallbackRequest).where(CallbackRequest.lead_id == call.lead_id, CallbackRequest.status.in_(("queued", "retry")))
    for other in db.exec(waiting).all():
        if request is None or other.id != request.id:
            other.status, other.detail, other.updated_at = "cancelled", "They spoke with you on another call first.", stamp
            db.add(other)


# ---------------------------------------------------------------- on the call


@dataclass
class CallContext:
    greeting: str  # what the agent says first ("" = its usual greeting); may hold {{variables}}
    prompt: str  # why it is calling, for its instructions


def for_call(db: Session, call_id: str) -> CallbackRequest | None:
    return db.exec(select(CallbackRequest).where(CallbackRequest.last_call_id == call_id)).first() if call_id else None


def call_context(db: Session, call_id: str, lead: Lead | None) -> CallContext | None:
    """For a callback call: why the agent is calling, and the campaign's callback greeting."""
    request = for_call(db, call_id)
    if request is None:
        return None
    campaign = db.get(Campaign, request.campaign_id)
    message = db.get(WhatsAppMessage, request.message_id) if request.message_id else None
    client = db.get(Client, request.client_id)
    who = display_name(lead) if lead is not None else "This person"
    business = f" from {client.name}" if client and client.name else ""
    earlier = ""
    if message is not None:
        earlier = " after our earlier call didn't reach them" if message.trigger == "not_answered" else " after an earlier call with us"
    when = when_words(request.tapped_at, now())
    lines = [
        f"Why you are making this call: {who} asked for it. {when[:1].upper()}{when[1:]} (India time) they tapped "
        f"“{request.button}” on a WhatsApp message{business}{earlier}."
    ]
    if message is not None and message.kind == "template" and message.preview:
        lines.append(f"The message they replied to: “{message.preview[:600]}”")
    lines.append(
        "They are expecting this call. Early on, say you're calling because they asked for a call back on WhatsApp, then carry on "
        "from there. Don't open as if this were a cold call, and don't ask again whether they're interested: they've already said so."
    )
    greeting = settings_of(campaign).get("greeting", "") if campaign is not None else ""
    return CallContext(greeting=greeting, prompt="\n".join(lines))


def request_out(request: CallbackRequest, lead: Lead | None, last_call_status: str = "", reply_status: str = "") -> dict:
    return {
        **request.model_dump(),
        "tapped_at": aware(request.tapped_at),
        "next_attempt_at": aware(request.next_attempt_at),
        "created_at": aware(request.created_at),
        "updated_at": aware(request.updated_at),
        "last_call_status": last_call_status,
        "reply_status": reply_status,
        "lead": {
            "id": request.lead_id,
            "name": display_name(lead) if lead else "Deleted lead",
            "phone": lead.phone if lead else "",
            "summary": lead.summary if lead and lead.last_call_id and lead.last_call_id == request.last_call_id else "",
        },
    }
