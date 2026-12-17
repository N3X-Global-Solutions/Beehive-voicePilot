"""Leads: phone numbers, the variables an agent can use on a call, and what a finished call does to
its lead and campaign entry.

Lead status:
  new          never called. Only new leads go into a campaign, so old leads are never re-called.
  existing     was already in the client's CRM or sheet when it was connected: not called
               automatically ("Mark as new" to call it)
  queued       waiting in a running campaign
  calling      a call is ringing or in progress
  answered     spoke with an agent (the outcome comes from the after-call analysis)
  no_answer    the last call wasn't answered (a campaign may still retry)
  unreachable  every attempt in a campaign went unanswered
"""

import re
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, select

from app.core.db import CallbackRequest, Campaign, CampaignEntry, CallSession, Lead

LEAD_STATUSES = ("new", "existing", "queued", "calling", "answered", "no_answer", "unreachable")
SOURCES = ("manual", "csv", "inbound", "crm", "sheets", "webhook")
OUTCOMES = ("interested", "not_interested", "callback", "do_not_call", "wrong_number", "no_decision")
# A call's outcome (not a lead's) when a machine took it: a voicemail greeting or a network message.
VOICEMAIL = "voicemail"
VOICEMAIL_SUMMARY = "A voicemail or an automated message answered, so nobody was reached. The agent hung up without leaving a message."
ANSWERED_STATUSES = ("completed",)  # call statuses that mean someone spoke with the agent
TERMINAL_CALL_STATUSES = ("completed", "failed", "no_answer", "busy")


def now() -> datetime:
    return datetime.now(UTC)


def aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; ours are all UTC."""
    return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


# ---------------------------------------------------------------- phone numbers


def normalize_phone(raw: str) -> str | None:
    """E.164 (+919876543210), or None if it can't be a phone number. Numbers without a country
    code are taken as Indian: 98765 43210, 098765 43210, 919876543210 and 080 2345 6789 all work."""
    text = (raw or "").strip()
    international = text.startswith("+") or text.startswith("00")
    digits = re.sub(r"\D", "", text)
    if text.startswith("00"):
        digits = digits[2:]
    if international:
        return f"+{digits}" if 8 <= len(digits) <= 15 else None
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    return None


def field_key(name: str) -> str:
    """A custom field name usable as a {{variable}}: "Budget (INR)" -> "budget_inr"."""
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")[:40]


def find_lead(db: Session, client_id: str, phone: str) -> Lead | None:
    return db.exec(select(Lead).where(Lead.client_id == client_id, Lead.phone == phone)).first()


# ---------------------------------------------------------------- variables in greeting and prompt

_VARIABLE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:\|([^}]*))?\}\}")


def display_name(lead: Lead) -> str:
    return " ".join(p for p in (lead.first_name, lead.last_name) if p) or lead.phone


def lead_variables(lead: Lead | None) -> dict[str, str]:
    if lead is None:
        return {}
    values = {k: str(v) for k, v in (lead.fields or {}).items() if v not in (None, "")}
    values.update(
        {
            "first_name": lead.first_name,
            "last_name": lead.last_name,
            "name": " ".join(p for p in (lead.first_name, lead.last_name) if p),
            "phone": lead.phone,
            "email": lead.email,
        }
    )
    return {k: v for k, v in values.items() if v}


def render(text: str, values: dict[str, str]) -> str:
    """Fill {{first_name}} or {{first_name|there}} (with a fallback when the value is unknown)."""
    return _VARIABLE.sub(lambda m: values.get(m.group(1)) or (m.group(2) or "").strip(), text)


# ---------------------------------------------------------------- calls and leads


def link_inbound_caller(db: Session, call: CallSession, client_id: str) -> Lead | None:
    """An inbound call on a client's own number: find the caller among the client's leads, or add
    them (source "inbound"), so the agent knows who is calling and the call shows on the lead."""
    phone = normalize_phone(call.phone_number)
    if not phone:
        return None
    lead = find_lead(db, client_id, phone)
    if lead is None:
        lead = Lead(client_id=client_id, phone=phone, source="inbound")
    lead.status = "calling"
    lead.updated_at = now()
    db.add(lead)
    db.flush()
    call.lead_id = lead.id
    return lead


def on_call_ended(db: Session, call: CallSession) -> None:
    """Update the call's lead (and campaign entry) once the call has its final status. Idempotent:
    callers may run it more than once for the same call. The caller commits."""
    if not call.lead_id or call.status not in TERMINAL_CALL_STATUSES:
        return
    lead = db.get(Lead, call.lead_id)
    entry = (
        db.exec(select(CampaignEntry).where(CampaignEntry.last_call_id == call.id)).first() if call.campaign_id else None
    )
    # A WhatsApp "call me back" tap this call was placed for (app.outreach.callbacks).
    request = (
        db.exec(select(CallbackRequest).where(CallbackRequest.last_call_id == call.id)).first() if call.campaign_id else None
    )
    # A call that failed mid-conversation still reached the person (a voicemail, no_answer, didn't).
    answered = call.status in ANSWERED_STATUSES or (call.status == "failed" and call.turns > 0)
    stamp = now()

    # (Once the after-call analysis confirms a conversation, callbacks.after_conversation closes
    # what that makes pointless: the campaign's retries, or a callback still waiting.)
    if request is not None and request.status == "calling":
        if answered:
            request.status = "done"
        elif request.attempts < request.max_attempts:
            request.status = "retry"
            request.next_attempt_at = stamp + timedelta(minutes=request.retry_gap_minutes)
        else:
            request.status = "unreachable"
        request.updated_at = stamp
        db.add(request)

    if entry is not None and entry.status == "calling":
        campaign = db.get(Campaign, entry.campaign_id)
        if answered:
            entry.status = "done"
        elif campaign and entry.attempts < campaign.max_attempts and campaign.status in ("running", "scheduled", "paused"):
            entry.status = "retry"
            entry.next_attempt_at = stamp + timedelta(minutes=campaign.retry_gap_minutes)
        else:
            entry.status = "unreachable"
        entry.updated_at = stamp
        db.add(entry)

    if lead is None:
        return
    # A manual call that never left (bad credentials, no number...) didn't reach the lead.
    if entry is None and call.status == "failed" and not call.provider_call_id and not answered:
        return
    lead.last_call_id = call.id
    lead.last_called_at = aware(call.ended_at) or stamp
    if answered:
        lead.status = "answered"
    elif entry is not None:
        lead.status = "unreachable" if entry.status == "unreachable" else "no_answer"
        if entry.status == "unreachable":
            from app.integrations.sync import enqueue_write_back  # avoids an import cycle at load

            enqueue_write_back(db, lead, call.id, "unreachable")
    elif request is not None:
        lead.status = "unreachable" if request.status == "unreachable" else "no_answer"
    elif lead.status in ("calling", "new", "queued"):
        lead.status = "no_answer"  # a manual call that wasn't answered
    lead.updated_at = stamp
    db.add(lead)
    if not answered:
        from app.integrations import slack, webhooks, whatsapp  # avoids an import cycle at load

        # Final when no more tries are coming: a manual call, or the campaign (or the callback) gave up.
        if request is not None:
            final = request.status == "unreachable"
        else:
            final = entry is None or entry.status == "unreachable"
        slack.notify_missed(db, call, final=final)
        webhooks.notify_missed(db, call, final=final)
        if call.status in ("no_answer", "busy"):  # rang out or busy (not a dial error on our side)
            whatsapp.queue_for_call(db, call, "not_answered", final=final)


def count_as_voicemail(db: Session, call: CallSession, summary: str = VOICEMAIL_SUMMARY) -> None:
    """A machine took the call (a voicemail greeting, a network message), so nobody was reached: it
    counts as not answered. A campaign tries again, the missed-call notes and WhatsApp message go out
    as for a call that rang out, and the lead is never marked do-not-call from what a recording said.

    Works on a call that has just ended (the agent heard the machine and hung up) and on one that
    on_call_ended already counted as answered (the after-call analysis found it). The caller commits."""
    recount = call.status in TERMINAL_CALL_STATUSES  # on_call_ended has seen it already
    lead = db.get(Lead, call.lead_id) if call.lead_id else None
    entry = db.exec(select(CampaignEntry).where(CampaignEntry.last_call_id == call.id)).first() if call.campaign_id else None
    request = db.exec(select(CallbackRequest).where(CallbackRequest.last_call_id == call.id)).first() if call.campaign_id else None
    call.status = "no_answer"
    call.analysis = {"summary": summary, "outcome": VOICEMAIL, "at": now().isoformat()}
    db.add(call)
    if entry is not None:
        entry.outcome = VOICEMAIL
        db.add(entry)
    if recount:
        if lead is not None and lead.last_call_id != call.id:
            return  # the lead has had a newer call since: leave it as that call left it
        # Undo "answered", so on_call_ended decides again: a retry, unreachable or a missed call.
        if entry is not None and entry.status == "done":
            entry.status = "calling"
        if request is not None and request.status == "done":
            request.status = "calling"
        if lead is not None and lead.status == "answered":
            lead.status = "calling"
    on_call_ended(db, call)


def mark_calling(db: Session, lead: Lead, call: CallSession) -> None:
    """A call to the lead has been placed (skipped if the provider already reported it ended)."""
    db.refresh(lead)
    db.refresh(call)
    if call.status != "dialing" or lead.last_call_id == call.id:
        return
    lead.status = "calling"
    lead.attempts += 1
    lead.updated_at = now()
    db.add(lead)
    db.commit()


def finish_unconnected_call(db: Session, call: CallSession, status: str, error: str = "") -> None:
    """A dialled call that never reached the agent: no answer, busy or failed."""
    if call.status != "dialing":
        return
    call.status = status
    call.error = error[:500]
    call.ended_at = now()
    note = {"no_answer": "Not answered.", "busy": "The line was busy.", "failed": error or "The call could not be connected."}[status]
    call.transcript = [*(call.transcript or []), {"role": "event", "text": note}]
    db.add(call)
    on_call_ended(db, call)
