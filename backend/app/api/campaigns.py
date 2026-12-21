"""Campaigns: call a client's new leads with one agent from one of its numbers (app.outreach.campaigns)."""

import re
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlmodel import Session, select

from app.api.deps import agent_or_404, client_or_404, line_or_404
from app.core.db import Agent, CallbackRequest, CallSession, Campaign, CampaignEntry, Lead, PhoneLine, WhatsAppMessage, get_session
from app.core.security import Principal, principal
from app.integrations import whatsapp
from app.outreach import callbacks, campaigns
from app.outreach.leads import SOURCES, aware, now

router = APIRouter(tags=["campaigns"])

_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class LeadFilterIn(BaseModel):
    sources: list[str] = Field(default_factory=list)
    created_after: datetime | None = None

    @field_validator("sources")
    @classmethod
    def _known_sources(cls, v: list[str]) -> list[str]:
        if any(s not in SOURCES for s in v):
            raise ValueError(f"Lead sources are {', '.join(SOURCES)}")
        return v


class WhatsAppChoice(BaseModel):
    """The template a lead gets on WhatsApp when its call ends a certain way (app.integrations.whatsapp)."""

    name: str = ""  # "" = no message
    language: str = ""
    when: str = "final"  # not_answered only: final (every try used) | first (the first missed call)


def _whatsapp_choices(db: Session, client_id: str, choices: dict[str, WhatsAppChoice]) -> dict:
    try:
        return whatsapp.clean_choices(db, client_id, {k: v.model_dump() for k, v in choices.items()})
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


class CallbackIn(BaseModel):
    """What a tap on a quick-reply button of the campaign's WhatsApp messages does (app.outreach.callbacks)."""

    enabled: bool = False
    buttons: dict[str, Literal["call", "not_interested", "stop", "none"]] = Field(default_factory=dict)  # button text -> action
    after_hours: Literal["wait", "now"] = "wait"  # tapped outside calling hours: wait for them | call right away
    valid_days: int = Field(default=7, ge=1, le=30)  # a later tap isn't called back
    max_attempts: int = Field(default=2, ge=1, le=3)  # calls per tap, including the first
    retry_gap_minutes: int = Field(default=15, ge=5, le=240)
    greeting: str = Field(default="", max_length=callbacks.GREETING_CHARS)
    reply_now: str = Field(default=callbacks.DEFAULT_REPLY_NOW, max_length=callbacks.REPLY_CHARS)
    reply_later: str = Field(default=callbacks.DEFAULT_REPLY_LATER, max_length=callbacks.REPLY_CHARS)
    reply_late: str = Field(default="", max_length=callbacks.REPLY_CHARS)


def _callback_settings(db: Session, client_id: str, choices: dict, settings: dict | None) -> dict:
    try:
        return callbacks.clean_settings(db, client_id, choices, settings)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


class CampaignIn(LeadFilterIn):
    name: str = Field(min_length=1, max_length=120)
    agent_id: str
    line_id: str
    start_at: datetime | None = None
    window_start: str = "09:00"  # India time
    window_end: str = "21:00"
    days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])
    always_on: bool = False
    max_concurrent: int = Field(default=2, ge=1, le=5)
    max_attempts: int = Field(default=3, ge=1, le=5)
    retry_gap_minutes: int = Field(default=120, ge=15, le=1440)
    whatsapp: dict[str, WhatsAppChoice] = Field(default_factory=dict)  # trigger -> template
    callback: CallbackIn = Field(default_factory=CallbackIn)  # what tapping their buttons does

    @field_validator("window_start", "window_end")
    @classmethod
    def _time(cls, v: str) -> str:
        if not _TIME.match(v):
            raise ValueError("Times are HH:MM, e.g. 09:00")
        return v

    @field_validator("days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        days = sorted(set(v))
        if not days or any(d < 0 or d > 6 for d in days):
            raise ValueError("Pick at least one calling day")
        return days


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _campaign_or_404(db: Session, campaign_id: str, who: Principal) -> Campaign:
    campaign = db.get(Campaign, campaign_id)
    if campaign is None or not (who.is_admin or who.client_id == campaign.client_id):
        raise HTTPException(404, "Campaign not found")
    return campaign


def campaign_out(db: Session, campaign: Campaign) -> dict:
    agent = db.get(Agent, campaign.agent_id)
    line = db.get(PhoneLine, campaign.line_id)
    stamp = now()
    waiting = campaign.status == "running" and not campaigns.in_window(campaign, stamp)
    rows = db.exec(select(CallbackRequest.status, func.count()).where(CallbackRequest.campaign_id == campaign.id).group_by(CallbackRequest.status)).all()
    interested = db.exec(select(func.count()).select_from(CallbackRequest).where(CallbackRequest.campaign_id == campaign.id, CallbackRequest.outcome == "interested")).one()
    return {
        **campaign.model_dump(),
        "callback": callbacks.settings_of(campaign),
        "agent_name": agent.name if agent else "Deleted agent",
        "line_number": line.number if line else "Deleted number",
        "stats": campaigns.stats(db, campaign.id),
        "whatsapp_stats": whatsapp.counts(db, campaign_id=campaign.id),
        # Leads who tapped a call-me-back button: by status, and how many turned out interested.
        "callback_stats": {"by_status": {status: n for status, n in rows}, "interested": interested},
        # Running but outside its calling hours: when calls start again.
        "next_window_at": campaigns.next_window_start(campaign, stamp) if waiting else None,
    }


@router.get("/api/campaigns")
def list_campaigns(client_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    client_or_404(db, who, client_id)
    rows = db.exec(select(Campaign).where(Campaign.client_id == client_id).order_by(Campaign.created_at.desc())).all()
    return [campaign_out(db, c) for c in rows]


@router.post("/api/clients/{client_id}/campaigns/preview")
def preview_campaign(client_id: str, body: LeadFilterIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    client_or_404(db, who, client_id)
    return campaigns.preview(db, client_id, body.sources, body.created_after)


@router.post("/api/clients/{client_id}/campaigns", status_code=201)
def create_campaign(client_id: str, body: CampaignIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    client_or_404(db, who, client_id)
    agent = agent_or_404(db, body.agent_id, who)
    line = line_or_404(db, body.line_id, who)
    if agent.client_id != client_id or line.client_id != client_id:
        raise HTTPException(422, "Pick an agent and a phone number of this client.")
    start, end = _minutes(body.window_start), _minutes(body.window_end)
    if end - start < 30:
        raise HTTPException(422, "The calling window must be at least 30 minutes, and end after it starts.")
    choices = _whatsapp_choices(db, client_id, body.whatsapp)
    campaign = Campaign(
        client_id=client_id,
        name=body.name.strip(),
        agent_id=agent.id,
        line_id=line.id,
        start_at=body.start_at,
        window_start=start,
        window_end=end,
        days=body.days,
        max_concurrent=body.max_concurrent,
        max_attempts=body.max_attempts,
        retry_gap_minutes=body.retry_gap_minutes,
        always_on=body.always_on,
        whatsapp=choices,
        callback=_callback_settings(db, client_id, choices, body.callback.model_dump()),
    )
    campaign = campaigns.create(db, campaign, body.sources, body.created_after)
    return campaign_out(db, campaign)


@router.get("/api/campaigns/{campaign_id}")
def get_campaign(campaign_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    campaign = _campaign_or_404(db, campaign_id, who)
    entries = db.exec(select(CampaignEntry).where(CampaignEntry.campaign_id == campaign.id).order_by(CampaignEntry.id)).all()
    leads = {x.id: x for x in db.exec(select(Lead).where(Lead.id.in_([e.lead_id for e in entries]))).all()} if entries else {}
    call_ids = [e.last_call_id for e in entries if e.last_call_id]
    calls = {c.id: c for c in db.exec(select(CallSession).where(CallSession.id.in_(call_ids))).all()} if call_ids else {}
    # Each lead's latest WhatsApp template from this campaign, and the last button they tapped.
    sent: dict[str, WhatsAppMessage] = {}
    tapped: dict[str, WhatsAppMessage] = {}
    for m in db.exec(select(WhatsAppMessage).where(WhatsAppMessage.campaign_id == campaign.id).order_by(WhatsAppMessage.created_at)).all():
        if m.kind == "text":
            continue
        sent[m.lead_id] = m
        if m.reply and (m.lead_id not in tapped or aware(m.replied_at) >= aware(tapped[m.lead_id].replied_at)):
            tapped[m.lead_id] = m
    rows = []
    for e in entries:
        lead = leads.get(e.lead_id)
        call = calls.get(e.last_call_id)
        message = sent.get(e.lead_id)
        rows.append(
            {
                **e.model_dump(),
                "next_attempt_at": aware(e.next_attempt_at),
                "last_call_status": call.status if call else "",
                "last_call_error": call.error if call else "",
                "whatsapp": {"status": message.status, "trigger": message.trigger, "template": message.template, "error": message.error} if message else None,
                "tapped": tapped[e.lead_id].reply if e.lead_id in tapped else "",
                "lead": {
                    "id": e.lead_id,
                    "name": " ".join(p for p in (lead.first_name, lead.last_name) if p) if lead else "Deleted lead",
                    "phone": lead.phone if lead else "",
                    "summary": lead.summary if lead and lead.last_call_id == e.last_call_id else "",
                },
            }
        )
    return {**campaign_out(db, campaign), "entries": rows, "callbacks": _callback_rows(db, campaign.id)}


def _callback_rows(db: Session, campaign_id: str, limit: int = 500) -> list[dict]:
    """The campaign's call-me-back taps, newest first."""
    requests = db.exec(select(CallbackRequest).where(CallbackRequest.campaign_id == campaign_id).order_by(CallbackRequest.created_at.desc()).limit(limit)).all()
    if not requests:
        return []
    leads = {x.id: x for x in db.exec(select(Lead).where(Lead.id.in_({r.lead_id for r in requests}))).all()}
    call_ids = {r.last_call_id for r in requests if r.last_call_id}
    calls = {c.id: c for c in db.exec(select(CallSession).where(CallSession.id.in_(call_ids))).all()} if call_ids else {}
    reply_ids = {r.reply_message_id for r in requests if r.reply_message_id}
    replies = {m.id: m for m in db.exec(select(WhatsAppMessage).where(WhatsAppMessage.id.in_(reply_ids))).all()} if reply_ids else {}
    out = []
    for r in requests:
        call, reply = calls.get(r.last_call_id), replies.get(r.reply_message_id)
        out.append(callbacks.request_out(r, leads.get(r.lead_id), call.status if call else "", whatsapp.message_state(reply) if reply else ""))
    return out


@router.post("/api/campaigns/{campaign_id}/{action}")
def campaign_action(campaign_id: str, action: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    if action not in ("pause", "resume", "cancel"):
        raise HTTPException(404, "Unknown action")
    campaign = campaigns.set_status(db, _campaign_or_404(db, campaign_id, who), action)
    return campaign_out(db, campaign)


class CampaignWhatsAppIn(BaseModel):
    whatsapp: dict[str, WhatsAppChoice] = Field(default_factory=dict)
    callback: CallbackIn | None = None  # None keeps the current button-tap settings


@router.put("/api/campaigns/{campaign_id}/whatsapp")
def update_campaign_whatsapp(campaign_id: str, body: CampaignWhatsAppIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Change which WhatsApp template goes out for which call outcome, and what tapping their buttons
    does. Applies to calls that end and buttons tapped from now on; callbacks already waiting keep
    the hours and tries they were given."""
    campaign = _campaign_or_404(db, campaign_id, who)
    choices = _whatsapp_choices(db, campaign.client_id, body.whatsapp)
    settings = body.callback.model_dump() if body.callback is not None else campaign.callback
    campaign.callback = _callback_settings(db, campaign.client_id, choices, settings)
    campaign.whatsapp = choices
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    return campaign_out(db, campaign)


@router.post("/api/callbacks/{request_id}/cancel")
def cancel_callback(request_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Don't call this lead back after all (only while the call hasn't started)."""
    request = db.get(CallbackRequest, request_id)
    if request is None or not (who.is_admin or who.client_id == request.client_id):
        raise HTTPException(404, "Callback not found")
    if request.status not in ("queued", "retry"):
        raise HTTPException(409, "Only a callback that is still waiting can be cancelled.")
    request.status, request.detail, request.updated_at = "cancelled", "Cancelled by you.", now()
    db.add(request)
    db.commit()
    lead = db.get(Lead, request.lead_id)
    return callbacks.request_out(request, lead)
