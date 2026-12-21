"""Call history: every browser, chat and phone call with its transcript, latency and cost.
A client login sees only its own agents' calls, without provider cost.

GET /api/calls lists calls newest first, a page at a time, as slim rows (no transcript, no
per-turn latency): the table's columns. GET /api/calls/{id} has everything about one call.

Pages use a cursor (the last row's start time and id), not an offset, so a page never repeats or
skips a row while new calls arrive at the top, and the query stays an index walk however deep the
page. ids=a,b,c fetches given calls (live updates refresh just the rows that changed).
"""

import base64
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, func, or_
from sqlmodel import Session, select

from app.api.deps import call_out, can_see_client
from app.core.db import Agent, CallSession, Client, get_session
from app.core.security import Principal, principal

router = APIRouter(tags=["calls"])

PAGE_SIZE = 50
MAX_PAGE = 500  # the overview pages read a larger recent window
MAX_IDS = 100

# The table's columns. Everything else (transcript, latency per turn, usage) is in GET /api/calls/{id}.
ROW_FIELDS = (
    "id", "agent_id", "channel", "direction", "phone_number", "status", "started_at", "ended_at",
    "duration_secs", "turns", "latency_avg_ms", "latency_p95_ms", "cost_inr", "lead_id", "campaign_id",
)  # fmt: skip


def call_row(call: CallSession, who: Principal) -> dict:
    row = {name: getattr(call, name) for name in ROW_FIELDS}
    row["analysis"] = {"outcome": call.analysis["outcome"]} if call.analysis and call.analysis.get("outcome") else None
    if not who.is_admin:
        row["cost_inr"] = None  # provider cost is administrator-only (deps.ADMIN_ONLY_CALL_FIELDS)
    return row


def encode_cursor(call: CallSession) -> str:
    return base64.urlsafe_b64encode(f"{call.started_at.isoformat()}|{call.id}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        started, call_id = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode().split("|", 1)
        when = datetime.fromisoformat(started)
        return (when if when.tzinfo else when.replace(tzinfo=UTC)), call_id
    except ValueError as exc:  # includes bad base64 and bad UTF-8
        raise HTTPException(400, "Invalid cursor: load the list again.") from exc


def _filters(who: Principal, agent_id: str | None, q: str | None, channel: str | None, status: str | None) -> list:
    where = []
    if not who.is_admin:
        where.append(CallSession.agent_id.in_(select(Agent.id).where(Agent.client_id == who.client_id)))
    if agent_id:
        where.append(CallSession.agent_id == agent_id)
    if channel:
        where.append(CallSession.channel == channel)
    if status:
        where.append(CallSession.status == status)
    q = (q or "").strip()
    if q:
        # Agent or client name, the number (any part of it, punctuation ignored) or the call id.
        like = f"%{q.lower()}%"
        named = select(Agent.id).join(Client, Client.id == Agent.client_id).where(or_(func.lower(Agent.name).like(like), func.lower(Client.name).like(like)))
        matches = [CallSession.agent_id.in_(named), CallSession.id == q]
        digits = "".join(ch for ch in q if ch.isdigit())
        if len(digits) >= 3:
            matches.append(CallSession.phone_number.like(f"%{digits}%"))
        where.append(or_(*matches))
    return where


@router.get("/api/calls")
def list_calls(
    agent_id: str | None = None,
    q: str | None = None,
    channel: str | None = None,
    status: str | None = None,
    cursor: str | None = None,
    ids: str | None = None,
    limit: int = PAGE_SIZE,
    who: Principal = Depends(principal),
    db: Session = Depends(get_session),
):
    """A page of calls, newest first: {items, next_cursor, total}. Pass next_cursor back as cursor
    for the next page; it is null on the last one. total (calls matching the filters) is on the
    first page only. ids: just those calls, if they still match the filters."""
    where = _filters(who, agent_id, q, channel, status)
    newest_first = (CallSession.started_at.desc(), CallSession.id.desc())

    if ids is not None:
        wanted = [i for i in ids.split(",") if i][:MAX_IDS]
        rows = db.exec(select(CallSession).where(CallSession.id.in_(wanted), *where).order_by(*newest_first)).all()
        return {"items": [call_row(c, who) for c in rows], "next_cursor": None}

    limit = max(1, min(limit, MAX_PAGE))
    query = select(CallSession).where(*where)
    if cursor:
        started, call_id = decode_cursor(cursor)
        query = query.where(or_(CallSession.started_at < started, and_(CallSession.started_at == started, CallSession.id < call_id)))
    rows = db.exec(query.order_by(*newest_first).limit(limit + 1)).all()
    page = rows[:limit]
    out = {"items": [call_row(c, who) for c in page], "next_cursor": encode_cursor(page[-1]) if len(rows) > limit else None}
    if not cursor:
        out["total"] = db.exec(select(func.count()).select_from(CallSession).where(*where)).one()
    return out


@router.get("/api/calls/{call_id}")
def get_call(call_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    call = db.get(CallSession, call_id)
    agent = db.get(Agent, call.agent_id) if call else None
    if not call or (not who.is_admin and (agent is None or not can_see_client(who, agent.client_id))):
        raise HTTPException(404, "Call not found")
    return call_out(call, who)
