"""Leads: the people a client's agents call. Added by hand, imported from CSV, or inbound callers
(later also synced from the client's CRM). Phone number is the key: one lead per number per client."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_
from sqlmodel import Session, select

from app.api import paging
from app.api.deps import agent_or_404, call_out, client_or_404, line_or_404, require_provider_keys
from app.core.db import CallSession, CampaignEntry, Integration, Lead, get_session
from app.core.security import Principal, principal
from app.integrations import bitrix24, salesforce
from app.outreach.leads import LEAD_STATUSES, field_key, mark_calling, normalize_phone, now
from app.telephony.outbound import place_call

router = APIRouter(tags=["leads"])

MAX_IMPORT_ROWS = 5000


class LeadIn(BaseModel):
    phone: str = Field(max_length=40)
    first_name: str = Field(default="", max_length=80)
    last_name: str = Field(default="", max_length=80)
    email: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=2000)
    fields: dict[str, str] = Field(default_factory=dict)


class LeadUpdate(LeadIn):
    do_not_call: bool = False


class ImportIn(BaseModel):
    rows: list[LeadIn] = Field(max_length=MAX_IMPORT_ROWS)
    update_existing: bool = True  # fill in names/fields of leads already there (status is kept)


class CallLeadIn(BaseModel):
    agent_id: str
    line_id: str


def _clean_fields(values: dict[str, str]) -> dict[str, str]:
    out = {}
    for name, value in list(values.items())[:40]:
        key, text = field_key(name), str(value).strip()[:500]
        if key and text:
            out[key] = text
    return out


def lead_out(lead: Lead) -> dict:
    return lead.model_dump()


def _lead_or_404(db: Session, lead_id: str, who: Principal) -> Lead:
    lead = db.get(Lead, lead_id)
    if lead is None or not (who.is_admin or who.client_id == lead.client_id):
        raise HTTPException(404, "Lead not found")
    return lead


def _lead_filters(client_id: str, source: str, q: str) -> list:
    where = [Lead.client_id == client_id]
    if source:
        where.append(Lead.source == source)
    if q.strip():
        term = f"%{q.strip()}%"
        where.append(or_(Lead.first_name.ilike(term), Lead.last_name.ilike(term), Lead.phone.ilike(term), Lead.email.ilike(term)))
    return where


def _status_filter(status: str) -> list:
    if status == "do_not_call":
        return [Lead.do_not_call.is_(True)]
    return [Lead.status == status] if status else []


@router.get("/api/leads")
def list_leads(
    client_id: str,
    status: str = "",
    source: str = "",
    q: str = "",
    cursor: str | None = None,
    ids: str | None = None,
    limit: int = paging.PAGE_SIZE,
    who: Principal = Depends(principal),
    db: Session = Depends(get_session),
):
    """A page of a client's leads, newest first (app.api.paging): {items, next_cursor, total}; total
    on the first page only. ids: just those leads, if they still match. Counts per status:
    GET /api/leads/counts."""
    client_or_404(db, who, client_id)
    where = _lead_filters(client_id, source, q) + _status_filter(status)
    newest_first = (Lead.created_at.desc(), Lead.id.desc())
    if ids is not None:
        rows = db.exec(select(Lead).where(Lead.id.in_(paging.id_list(ids)), *where).order_by(*newest_first)).all()
        return {"items": [lead_out(x) for x in rows], "next_cursor": None}
    limit = paging.page_size(limit)
    query = select(Lead).where(*where)
    if cursor:
        query = query.where(paging.older_than(Lead.created_at, Lead.id, cursor))
    rows = db.exec(query.order_by(*newest_first).limit(limit + 1)).all()
    page, next_cursor = paging.page_of(rows, limit, lambda x: paging.time_cursor(x.created_at, x.id))
    out = {"items": [lead_out(x) for x in page], "next_cursor": next_cursor}
    if not cursor:
        out["total"] = db.exec(select(func.count()).select_from(Lead).where(*where)).one()
    return out


@router.get("/api/leads/counts")
def lead_counts(client_id: str, source: str = "", q: str = "", who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Leads per status (and do-not-call) for the filter chips, with the search and source applied."""
    client_or_404(db, who, client_id)
    where = _lead_filters(client_id, source, q)
    counts = dict(db.exec(select(Lead.status, func.count()).where(*where).group_by(Lead.status)).all())
    dnc = db.exec(select(func.count()).select_from(Lead).where(*where, Lead.do_not_call.is_(True))).one()
    return {**{s: counts.get(s, 0) for s in LEAD_STATUSES}, "do_not_call": dnc}


@router.post("/api/clients/{client_id}/leads", status_code=201)
def add_lead(client_id: str, body: LeadIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    client_or_404(db, who, client_id)
    phone = normalize_phone(body.phone)
    if not phone:
        raise HTTPException(422, "Enter a valid phone number, e.g. 98765 43210 or +91 98765 43210.")
    if db.exec(select(Lead).where(Lead.client_id == client_id, Lead.phone == phone)).first():
        raise HTTPException(409, f"{phone} is already a lead.")
    lead = Lead(
        client_id=client_id,
        phone=phone,
        first_name=body.first_name.strip(),
        last_name=body.last_name.strip(),
        email=body.email.strip(),
        notes=body.notes.strip(),
        fields=_clean_fields(body.fields),
        source="manual",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead_out(lead)


@router.post("/api/clients/{client_id}/leads/import")
def import_leads(client_id: str, body: ImportIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Add CSV rows as leads. A number already there is updated (names, email, fields) but keeps its
    status and history, so an old lead never comes back as new."""
    client_or_404(db, who, client_id)
    existing = {x.phone: x for x in db.exec(select(Lead).where(Lead.client_id == client_id)).all()}
    added = updated = 0
    errors: list[dict] = []
    seen: set[str] = set()
    stamp = now()
    for i, row in enumerate(body.rows, start=1):
        phone = normalize_phone(row.phone)
        if not phone:
            errors.append({"row": i, "reason": f"Not a valid phone number: {row.phone!r}"})
            continue
        if phone in seen:
            errors.append({"row": i, "reason": f"{phone} appears twice in the file"})
            continue
        seen.add(phone)
        fields = _clean_fields(row.fields)
        lead = existing.get(phone)
        if lead is None:
            db.add(Lead(client_id=client_id, phone=phone, first_name=row.first_name.strip(), last_name=row.last_name.strip(), email=row.email.strip(), notes=row.notes.strip(), fields=fields, source="csv"))
            added += 1
        elif body.update_existing:
            lead.first_name = row.first_name.strip() or lead.first_name
            lead.last_name = row.last_name.strip() or lead.last_name
            lead.email = row.email.strip() or lead.email
            lead.fields = {**(lead.fields or {}), **fields}
            lead.updated_at = stamp
            db.add(lead)
            updated += 1
        else:
            errors.append({"row": i, "reason": f"{phone} is already a lead"})
    db.commit()
    return {"added": added, "updated": updated, "skipped": len(errors), "errors": errors[:50]}


@router.get("/api/leads/{lead_id}")
def get_lead(lead_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    lead = _lead_or_404(db, lead_id, who)
    calls = db.exec(select(CallSession).where(CallSession.lead_id == lead.id).order_by(CallSession.started_at.desc()).limit(50)).all()
    return {**lead_out(lead), "crm_url": _crm_url(db, lead), "calls": [call_out(c, who) for c in calls]}


def _crm_url(db: Session, lead: Lead) -> str:
    """The lead's page in its CRM, when the browser can't work it out itself (Salesforce: the org's
    address; Bitrix24: the portal's)."""
    if lead.external_id.startswith("bitrix24:"):
        integration = db.exec(select(Integration).where(Integration.client_id == lead.client_id, Integration.provider == "bitrix24")).first()
        return bitrix24.record_url(integration, lead)
    if not lead.external_id.startswith("salesforce:"):
        return ""
    integration = db.exec(select(Integration).where(Integration.client_id == lead.client_id, Integration.provider == "salesforce")).first()
    return salesforce.record_url(integration, lead) if integration else ""


@router.put("/api/leads/{lead_id}")
def update_lead(lead_id: str, body: LeadUpdate, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    lead = _lead_or_404(db, lead_id, who)
    phone = normalize_phone(body.phone)
    if not phone:
        raise HTTPException(422, "Enter a valid phone number.")
    if phone != lead.phone and db.exec(select(Lead).where(Lead.client_id == lead.client_id, Lead.phone == phone)).first():
        raise HTTPException(409, f"{phone} is already another lead.")
    lead.phone = phone
    lead.first_name = body.first_name.strip()
    lead.last_name = body.last_name.strip()
    lead.email = body.email.strip()
    lead.notes = body.notes.strip()
    lead.fields = _clean_fields(body.fields)
    lead.do_not_call = body.do_not_call
    lead.updated_at = now()
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead_out(lead)


@router.post("/api/leads/{lead_id}/reset")
def reset_lead(lead_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Make an old lead "new" again, so the next campaign calls it. History is kept."""
    lead = _lead_or_404(db, lead_id, who)
    if lead.status in ("queued", "calling"):
        raise HTTPException(409, "This lead is in a running campaign or on a call right now.")
    lead.status = "new"
    lead.updated_at = now()
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead_out(lead)


@router.delete("/api/leads/{lead_id}", status_code=204)
def delete_lead(lead_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    lead = _lead_or_404(db, lead_id, who)
    if lead.status == "calling":
        raise HTTPException(409, "This lead is on a call right now.")
    db.exec(delete(CampaignEntry).where(CampaignEntry.lead_id == lead.id, CampaignEntry.status.in_(("queued", "retry"))))
    db.delete(lead)  # its calls stay in the call logs
    db.commit()


@router.post("/api/leads/{lead_id}/call")
async def call_lead(lead_id: str, body: CallLeadIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Call one lead now, outside any campaign."""
    lead = _lead_or_404(db, lead_id, who)
    if lead.do_not_call:
        raise HTTPException(409, "This lead is marked do not call.")
    if lead.status in ("queued", "calling"):
        raise HTTPException(409, "This lead is in a running campaign or already on a call.")
    agent = agent_or_404(db, body.agent_id, who)
    line = line_or_404(db, body.line_id, who)
    if agent.client_id != lead.client_id or line.client_id != lead.client_id:
        raise HTTPException(404, "Pick an agent and a number of this lead's client.")
    require_provider_keys(agent, who)
    call = await place_call(db, agent, lead.phone, line=line, lead_id=lead.id)
    mark_calling(db, lead, call)
    return {"call_session_id": call.id, "started_at": datetime.isoformat(call.started_at)}
