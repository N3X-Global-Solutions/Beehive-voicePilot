"""Campaigns: call a client's new leads with one agent, from one of the client's numbers.

Rules:
- Only NEW leads (never called, not do-not-call, not in another campaign) are added when a campaign
  is created, so old leads are never re-called. The list is fixed at creation.
- Calls go out only inside the daily calling window, in India time (IST, no daylight saving).
- At most max_concurrent calls per campaign, and CAMPAIGN_MAX_CONCURRENT across all campaigns
  (live calls run in this one process on a shared server).
- A lead that doesn't answer (or is busy) is retried after retry_gap_minutes, up to max_attempts
  calls in total; then it is "unreachable".
- Three dial errors in a row (bad credentials, number not set up...) pause the campaign with the error.
- An always-on campaign keeps adding new leads as they arrive (CRM and sheet syncs, imports,
  inbound callers) until it is paused or cancelled, so new leads are called within minutes.
- Leads who tapped a call-me-back button on the campaign's WhatsApp message (CallbackRequest,
  app.outreach.callbacks) are called first, with the campaign's agent and number, within the same
  limits, even after the campaign has completed or was cancelled; while it is paused they wait.
  The campaign doesn't call a lead whose callback is still open.

The runner is an asyncio task in this process (started in app.main), ticking every few seconds.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta, timezone

from fastapi import HTTPException
from loguru import logger
from sqlalchemy import func
from sqlmodel import Session, select

from app.agents.models import AgentConfig
from app.core.db import Agent, CallbackRequest, Campaign, CampaignEntry, CallSession, Lead, PhoneLine, engine
from app.outreach.leads import TERMINAL_CALL_STATUSES, aware, mark_calling, now, on_call_ended
from app.providers.factory import missing_keys_message
from app.telephony.outbound import place_call, sweep_stale_dials

IST = timezone(timedelta(hours=5, minutes=30))
TICK_SECS = 5
GLOBAL_MAX_CONCURRENT = int(os.getenv("CAMPAIGN_MAX_CONCURRENT", "4"))
ACTIVE = ("scheduled", "running", "paused")
PENDING_ENTRY = ("queued", "retry", "calling")
CALLBACK_OPEN = ("queued", "calling", "retry")  # callback requests still to be called
LIVE_CALL_HOURS = 2  # a call still "active" after this is a leftover (the server restarted mid-call)


# ---------------------------------------------------------------- choosing leads


def lead_filter(client_id: str, sources: list[str], created_after: datetime | None):
    query = select(Lead).where(Lead.client_id == client_id)
    if sources:
        query = query.where(Lead.source.in_(sources))
    if created_after:
        query = query.where(Lead.created_at >= created_after)
    return query


def preview(db: Session, client_id: str, sources: list[str], created_after: datetime | None) -> dict:
    """How many leads a campaign with these filters would call, and why the others are left out."""
    leads = db.exec(lead_filter(client_id, sources, created_after)).all()
    eligible = [x for x in leads if x.status == "new" and not x.do_not_call]
    return {
        "matching": len(leads),
        "eligible": len(eligible),
        "excluded": {
            "already_called": sum(1 for x in leads if x.status in ("answered", "no_answer", "unreachable")),
            "existing": sum(1 for x in leads if x.status == "existing"),
            "in_campaign": sum(1 for x in leads if x.status in ("queued", "calling")),
            "do_not_call": sum(1 for x in leads if x.status == "new" and x.do_not_call),
        },
        "sample": [{"id": x.id, "name": " ".join(p for p in (x.first_name, x.last_name) if p), "phone": x.phone} for x in eligible[:5]],
    }


def create(db: Session, campaign: Campaign, sources: list[str], created_after: datetime | None) -> Campaign:
    """Add the campaign with every eligible new lead queued. The caller has validated agent and line."""
    leads = [x for x in db.exec(lead_filter(campaign.client_id, sources, created_after).order_by(Lead.created_at)).all() if x.status == "new" and not x.do_not_call]
    if not leads and not campaign.always_on:
        raise HTTPException(422, "No new leads match. Only leads that were never called can be added to a campaign.")
    campaign.total = len(leads)
    campaign.filters = {"sources": sources, "created_after": created_after.isoformat() if created_after else None, "new_only": True}
    campaign.status = "scheduled" if campaign.start_at and aware(campaign.start_at) > now() else "running"
    db.add(campaign)
    db.flush()
    stamp = now()
    for lead in leads:
        db.add(CampaignEntry(campaign_id=campaign.id, lead_id=lead.id))
        lead.status = "queued"
        lead.updated_at = stamp
        db.add(lead)
    if campaign.status == "running":
        _slack(db, campaign, "started")
    db.commit()
    db.refresh(campaign)
    return campaign


def _slack(db: Session, campaign: Campaign, event: str, reason: str = "") -> None:
    """Tell the client's Slack (if connected) and outgoing webhooks that the campaign started,
    paused or finished."""
    from app.integrations import slack, webhooks  # avoids an import cycle at load

    slack.notify_campaign(db, campaign, event, reason)
    webhooks.notify_campaign(db, campaign, event, reason)


def add_arrivals(db: Session, campaign: Campaign) -> int:
    """Always-on: queue new leads that arrived since the last look (same filters as at creation)."""
    created_after = campaign.filters.get("created_after")
    after = datetime.fromisoformat(created_after) if created_after else None
    query = lead_filter(campaign.client_id, campaign.filters.get("sources") or [], after).where(Lead.status == "new", Lead.do_not_call.is_(False))
    arrivals = db.exec(query.order_by(Lead.created_at)).all()
    stamp = now()
    for lead in arrivals:
        db.add(CampaignEntry(campaign_id=campaign.id, lead_id=lead.id))
        lead.status = "queued"
        lead.updated_at = stamp
        db.add(lead)
    if arrivals:
        campaign.total += len(arrivals)
        db.add(campaign)
        db.commit()
    return len(arrivals)


def stats(db: Session, campaign_id: str) -> dict:
    rows = db.exec(select(CampaignEntry.status, func.count()).where(CampaignEntry.campaign_id == campaign_id).group_by(CampaignEntry.status)).all()
    by_status = {status: count for status, count in rows}
    outcomes = db.exec(
        select(CampaignEntry.outcome, func.count()).where(CampaignEntry.campaign_id == campaign_id, CampaignEntry.outcome != "").group_by(CampaignEntry.outcome)
    ).all()
    return {"by_status": by_status, "outcomes": {o: c for o, c in outcomes}}


def set_status(db: Session, campaign: Campaign, action: str) -> Campaign:
    if action == "pause":
        if campaign.status not in ("scheduled", "running"):
            raise HTTPException(409, "Only a running or scheduled campaign can be paused.")
        campaign.status = "paused"
    elif action == "resume":
        if campaign.status != "paused":
            raise HTTPException(409, "Only a paused campaign can be resumed.")
        campaign.status = "scheduled" if campaign.start_at and aware(campaign.start_at) > now() else "running"
        campaign.fail_streak = 0
        campaign.last_error = ""
    elif action == "cancel":
        if campaign.status not in ACTIVE:
            raise HTTPException(409, "This campaign has already finished.")
        campaign.status = "cancelled"
        campaign.finished_at = now()
        # Leads still waiting go back to "new" if they were never called; calls in progress finish.
        for entry in db.exec(select(CampaignEntry).where(CampaignEntry.campaign_id == campaign.id, CampaignEntry.status.in_(("queued", "retry")))).all():
            lead = db.get(Lead, entry.lead_id)
            if lead is not None and lead.status == "queued" and entry.attempts == 0:
                lead.status = "new"
                db.add(lead)
            entry.status = "cancelled"
            db.add(entry)
    else:
        raise HTTPException(404, "Unknown action")
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    return campaign


# ---------------------------------------------------------------- the runner


def in_window(campaign: Campaign, at: datetime) -> bool:
    local = at.astimezone(IST)
    minutes = local.hour * 60 + local.minute
    return local.weekday() in (campaign.days or []) and campaign.window_start <= minutes < campaign.window_end


def next_window_start(campaign: Campaign, at: datetime) -> datetime | None:
    """When the campaign may call next (for the UI), within the coming week."""
    local = at.astimezone(IST)
    for day in range(8):
        date = (local + timedelta(days=day)).date()
        if date.weekday() not in (campaign.days or []):
            continue
        start = datetime(date.year, date.month, date.day, tzinfo=IST) + timedelta(minutes=campaign.window_start)
        end = datetime(date.year, date.month, date.day, tzinfo=IST) + timedelta(minutes=campaign.window_end)
        if end > local:
            return max(start, local).astimezone(UTC)
    return None


def _pause(db: Session, campaign: Campaign, reason: str) -> None:
    campaign.status = "paused"
    campaign.last_error = reason[:500]
    db.add(campaign)
    _slack(db, campaign, "paused", reason)
    db.commit()
    logger.warning(f"Campaign {campaign.id} paused: {reason}")


async def _dial(db: Session, campaign: Campaign, entry: CampaignEntry, agent: Agent, line: PhoneLine) -> None:
    lead = db.get(Lead, entry.lead_id)
    if lead is None or lead.do_not_call:
        entry.status = "skipped"
        db.add(entry)
        db.commit()
        return
    entry.status = "calling"
    entry.attempts += 1
    entry.updated_at = now()
    db.add(entry)
    db.commit()
    try:
        call = await place_call(db, agent, lead.phone, line=line, lead_id=lead.id, campaign_id=campaign.id)
    except HTTPException as e:
        # place_call already marked the call failed; link the entry to it so retries are counted.
        failed = db.exec(select(CallSession).where(CallSession.campaign_id == campaign.id, CallSession.lead_id == lead.id).order_by(CallSession.started_at.desc())).first()
        db.refresh(entry)
        if failed is not None and entry.status == "calling":
            entry.last_call_id = failed.id
            db.add(entry)
            on_call_ended(db, failed)
        db.refresh(campaign)
        campaign.fail_streak += 1
        campaign.last_error = str(e.detail)[:500]
        db.add(campaign)
        db.commit()
        if campaign.fail_streak >= 3:
            _pause(db, campaign, f"Paused after 3 failed calls in a row. Last error: {e.detail}")
        return
    entry.last_call_id = call.id
    db.add(entry)
    db.refresh(campaign)
    campaign.fail_streak = 0
    campaign.last_error = ""
    db.add(campaign)
    db.commit()
    mark_calling(db, lead, call)


def _calls_in_progress(db: Session, campaign_id: str) -> int:
    """The campaign's calls ringing or in progress: its own leads and its callbacks."""
    entries = db.exec(select(func.count()).select_from(CampaignEntry).where(CampaignEntry.campaign_id == campaign_id, CampaignEntry.status == "calling")).one()
    callbacks = db.exec(select(func.count()).select_from(CallbackRequest).where(CallbackRequest.campaign_id == campaign_id, CallbackRequest.status == "calling")).one()
    return entries + callbacks


def _on_live_call(db: Session, lead_id: str, stamp: datetime) -> bool:
    live = db.exec(select(CallSession).where(CallSession.lead_id == lead_id, CallSession.status.in_(("dialing", "active")))).all()
    return any(aware(c.started_at) > stamp - timedelta(hours=LIVE_CALL_HOURS) for c in live)


def _close_callback(db: Session, request: CallbackRequest, status: str, why: str) -> None:
    request.status, request.detail, request.updated_at = status, why[:500], now()
    db.add(request)
    db.commit()
    logger.info(f"Callback request {request.id} {status}: {why}")


async def _dial_callback(db: Session, request: CallbackRequest, campaign: Campaign, agent: Agent, line: PhoneLine, lead: Lead) -> None:
    request.status, request.detail = "calling", ""
    request.attempts += 1
    request.updated_at = now()
    db.add(request)
    db.commit()
    try:
        call = await place_call(db, agent, lead.phone, line=line, lead_id=lead.id, campaign_id=campaign.id)
    except HTTPException as e:
        # place_call already marked the call failed; link it so on_call_ended counts the try.
        failed = db.exec(select(CallSession).where(CallSession.campaign_id == campaign.id, CallSession.lead_id == lead.id).order_by(CallSession.started_at.desc())).first()
        db.refresh(request)
        if failed is not None and request.status == "calling":
            request.last_call_id = failed.id
            request.detail = str(e.detail)[:500]
            db.add(request)
            on_call_ended(db, failed)
        db.commit()
        logger.warning(f"Callback call to lead {lead.id} failed: {e.detail}")
        return
    request.last_call_id = call.id
    db.add(request)
    db.commit()
    db.refresh(call)
    if call.status in TERMINAL_CALL_STATUSES:
        on_call_ended(db, call)  # it ended before it was linked to the request: count it now
        db.commit()
    else:
        mark_calling(db, lead, call)


async def _dial_callbacks(db: Session, stamp: datetime, busy_total: int) -> int:
    """Call the leads who tapped a call-me-back button on WhatsApp, before any campaign's own leads.
    Returns the campaign calls now ringing or in progress."""
    open_requests = db.exec(
        select(CallbackRequest).where(CallbackRequest.status.in_(("queued", "retry"))).order_by(CallbackRequest.next_attempt_at, CallbackRequest.created_at)
    ).all()
    for request in open_requests:
        if busy_total >= GLOBAL_MAX_CONCURRENT:
            break
        if request.next_attempt_at is not None and aware(request.next_attempt_at) > stamp:
            continue
        campaign = db.get(Campaign, request.campaign_id)
        lead = db.get(Lead, request.lead_id)
        if campaign is None or lead is None:
            _close_callback(db, request, "cancelled", "The campaign or the lead was deleted.")
            continue
        if lead.do_not_call:
            _close_callback(db, request, "skipped", "Marked do not call before the call went out.")
            continue
        if campaign.status == "paused":
            continue  # waits until the campaign is resumed
        if not request.any_time and not in_window(campaign, stamp):
            continue
        if _on_live_call(db, lead.id, stamp):
            continue  # on another call right now
        agent = db.get(Agent, campaign.agent_id)
        line = db.get(PhoneLine, campaign.line_id)
        if agent is None or line is None or agent.client_id != campaign.client_id or line.client_id != campaign.client_id:
            _close_callback(db, request, "cancelled", "The campaign's agent or phone number no longer exists.")
            continue
        if missing := missing_keys_message(AgentConfig.model_validate(agent.config)):
            why = f"Waiting: calls with this agent aren't available. {missing}"[:500]
            if request.detail != why:
                request.detail = why
                db.add(request)
                db.commit()
            continue
        if _calls_in_progress(db, campaign.id) >= campaign.max_concurrent:
            continue
        await _dial_callback(db, request, campaign, agent, line, lead)
        busy_total += 1
    return busy_total


async def tick() -> None:
    stamp = now()
    with Session(engine) as db:
        sweep_stale_dials(db)
        for campaign in db.exec(select(Campaign).where(Campaign.status == "scheduled")).all():
            if not campaign.start_at or aware(campaign.start_at) <= stamp:
                campaign.status = "running"
                db.add(campaign)
                _slack(db, campaign, "started")
        db.commit()

        busy_total = db.exec(select(func.count()).select_from(CallSession).where(CallSession.campaign_id != "", CallSession.status.in_(("dialing", "active")))).one()
        busy_total = await _dial_callbacks(db, stamp, busy_total)
        # Leads with a callback still open aren't called by their campaign meanwhile.
        called_back = set(db.exec(select(CallbackRequest.lead_id).where(CallbackRequest.status.in_(CALLBACK_OPEN))).all())
        for campaign in db.exec(select(Campaign).where(Campaign.status == "running").order_by(Campaign.created_at)).all():
            if campaign.always_on:
                add_arrivals(db, campaign)
            pending = db.exec(select(func.count()).select_from(CampaignEntry).where(CampaignEntry.campaign_id == campaign.id, CampaignEntry.status.in_(PENDING_ENTRY))).one()
            if pending == 0 and campaign.always_on:
                continue  # waits for the next new lead
            if pending == 0:
                campaign.status = "completed"
                campaign.finished_at = stamp
                db.add(campaign)
                _slack(db, campaign, "completed")
                db.commit()
                continue
            if not in_window(campaign, stamp):
                continue
            agent = db.get(Agent, campaign.agent_id)
            line = db.get(PhoneLine, campaign.line_id)
            if agent is None or line is None or line.client_id != campaign.client_id or agent.client_id != campaign.client_id:
                _pause(db, campaign, "The campaign's agent or phone number no longer exists.")
                continue
            if missing := missing_keys_message(AgentConfig.model_validate(agent.config)):
                _pause(db, campaign, f"Calls with this agent aren't available: {missing}")
                continue
            calling = _calls_in_progress(db, campaign.id)
            slots = min(campaign.max_concurrent - calling, GLOBAL_MAX_CONCURRENT - busy_total)
            if slots <= 0:
                continue
            due = db.exec(
                select(CampaignEntry)
                .where(CampaignEntry.campaign_id == campaign.id, CampaignEntry.status.in_(("queued", "retry")))
                .order_by(CampaignEntry.status.desc(), CampaignEntry.next_attempt_at, CampaignEntry.id)  # retries first once due
            ).all()
            due = [e for e in due if (e.next_attempt_at is None or aware(e.next_attempt_at) <= stamp) and e.lead_id not in called_back][:slots]
            if due and campaign.started_at is None:
                campaign.started_at = stamp
                db.add(campaign)
                db.commit()
            for entry in due:
                await _dial(db, campaign, entry, agent, line)
                busy_total += 1
                if campaign.status != "running":
                    break


async def run_forever() -> None:
    logger.info(f"Campaign runner started (every {TICK_SECS}s, at most {GLOBAL_MAX_CONCURRENT} campaign calls at once)")
    while True:
        try:
            await tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Campaign runner tick failed")
        await asyncio.sleep(TICK_SECS)
