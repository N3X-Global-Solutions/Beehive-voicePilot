"""WhatsApp page: a client connects its own WhatsApp Business number, sets what fills each template's
variables, sends a test, and sees the messages sent after campaign calls (app.integrations.whatsapp).
Which template goes out for which call outcome is chosen per campaign (app.api.campaigns).

Meta calls /api/integrations/whatsapp/webhook (public) with delivery reports for those messages:
checked once with the verify token, then every event by its signature (the app's App secret)."""

import hmac
import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlmodel import Session, select

from app.api import paging
from app.api.deps import client_or_404
from app.core import crypto
from app.core.db import Campaign, Lead, WhatsAppAccount, WhatsAppMessage, get_session
from app.core.security import Principal, principal
from app.integrations import whatsapp
from app.integrations.whatsapp import MetaError
from app.outreach.leads import find_lead, normalize_phone, now

router = APIRouter(tags=["whatsapp"])

_DIGITS = re.compile(r"^\d{5,30}$")
MAX_PARAM_CHARS = 500


def _overview(db: Session, client_id: str) -> dict:
    account = whatsapp.connection(db, client_id)
    return {
        "account": whatsapp.account_out(account) if account else None,
        "templates": whatsapp.templates_out(account) if account else [],
        "triggers": [{"id": k, "label": label, "hint": hint} for k, (label, hint) in whatsapp.TRIGGERS.items()],
        "variables": ["first_name", "last_name", "name", "phone", "email", *whatsapp.EXTRA_VARIABLES],
        "counts": whatsapp.counts(db, client_id=client_id),
        # What the client pastes into its Meta app (WhatsApp → Configuration) for delivery reports.
        "webhook": {"url": whatsapp.webhook_url(), "path": whatsapp.WEBHOOK_PATH, "verify_token": whatsapp.verify_token()},
    }


def _account_or_404(db: Session, client_id: str) -> WhatsAppAccount:
    account = whatsapp.connection(db, client_id)
    if account is None:
        raise HTTPException(404, "WhatsApp isn't connected.")
    return account


@router.get("/api/clients/{client_id}/whatsapp")
def get_whatsapp(client_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    client_or_404(db, who, client_id)
    return _overview(db, client_id)


class AccountIn(BaseModel):
    business_account_id: str
    phone_number_id: str
    access_token: str = Field(default="", max_length=2000)  # "" keeps the saved token
    app_secret: str = Field(default="", max_length=200)  # for delivery reports; "" keeps the saved one
    enabled: bool = True

    @field_validator("business_account_id", "phone_number_id")
    @classmethod
    def _id(cls, v: str) -> str:
        v = v.strip()
        if not _DIGITS.match(v):
            raise ValueError("The WhatsApp Business Account id and the phone number id are long numbers, from WhatsApp Manager or Meta's API Setup.")
        return v


@router.put("/api/clients/{client_id}/whatsapp")
async def save_whatsapp(client_id: str, body: AccountIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Connect, or change the connection. New ids, a new token or a new App secret are checked with
    Meta first; with an App secret, the app is also subscribed to the account's webhooks."""
    client_or_404(db, who, client_id)
    account = whatsapp.connection(db, client_id)
    token = body.access_token.strip() or (whatsapp.token_of(account) if account else "")
    if not token:
        raise HTTPException(422, "Paste the access token.")
    secret = body.app_secret.strip() or (whatsapp.app_secret_of(account) if account else "")
    saved = (account.business_account_id, account.phone_number_id, whatsapp.token_of(account), whatsapp.app_secret_of(account)) if account else None
    changed = saved != (body.business_account_id, body.phone_number_id, token, secret)
    if changed or account.status != "ok":
        try:
            info = await whatsapp.check(body.business_account_id, body.phone_number_id, token)
            templates = await whatsapp.fetch_templates(body.business_account_id, token)
            if secret:
                await whatsapp.enable_delivery_reports(body.business_account_id, body.phone_number_id, token, secret)
        except MetaError as e:
            raise HTTPException(422, str(e)) from e
        if account is None:
            account = WhatsAppAccount(client_id=client_id, business_account_id=body.business_account_id, phone_number_id=body.phone_number_id)
        elif account.business_account_id != body.business_account_id:
            account.template_params = {}  # another account's templates
        account.business_account_id, account.phone_number_id = body.business_account_id, body.phone_number_id
        account.secrets = crypto.encrypt({"access_token": token, **({"app_secret": secret} if secret else {})})
        account.display_phone, account.verified_name, account.quality_rating = info["display_phone"], info["verified_name"], info["quality_rating"]
        account.status, account.status_detail, account.checked_at = "ok", "", now()
        account.templates, account.templates_synced_at = templates, now()
    account.enabled = body.enabled
    account.updated_at = now()
    db.add(account)
    db.commit()
    return _overview(db, client_id)


@router.delete("/api/clients/{client_id}/whatsapp", status_code=204)
def disconnect_whatsapp(client_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Forget the number and its token. Messages not sent yet are marked failed; the log stays."""
    client_or_404(db, who, client_id)
    account = _account_or_404(db, client_id)
    for message in db.exec(select(WhatsAppMessage).where(WhatsAppMessage.client_id == client_id, WhatsAppMessage.status == "pending")).all():
        message.status, message.error = "failed", "Not sent: WhatsApp was disconnected."
        db.add(message)
    db.delete(account)
    db.commit()
    return Response(status_code=204)


@router.post("/api/clients/{client_id}/whatsapp/sync")
async def sync_templates(client_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """List the account's templates from Meta again (after creating or editing one in WhatsApp Manager)."""
    client_or_404(db, who, client_id)
    account = _account_or_404(db, client_id)
    try:
        templates = await whatsapp.fetch_templates(account.business_account_id, whatsapp.token_of(account))
    except MetaError as e:
        if e.code in whatsapp.TOKEN_CODES | whatsapp.PERMISSION_CODES:
            account.status, account.status_detail = "error", str(e)
            db.add(account)
            db.commit()
        raise HTTPException(422, str(e)) from e
    account.templates, account.templates_synced_at, account.updated_at = templates, now(), now()
    db.add(account)
    db.commit()
    return _overview(db, client_id)


class TemplateParamsIn(BaseModel):
    name: str
    language: str
    params: dict[str, str] = Field(default_factory=dict)  # slot id -> text with {{variables}}


@router.put("/api/clients/{client_id}/whatsapp/template-params")
def save_template_params(client_id: str, body: TemplateParamsIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """What fills one template's variables, media link and button ending."""
    client_or_404(db, who, client_id)
    account = _account_or_404(db, client_id)
    template = whatsapp.find_template(account, body.name, body.language)
    if template is None:
        raise HTTPException(404, "That template isn't in your WhatsApp account. Refresh templates.")
    params = {}
    for slot in template["slots"]:
        value = body.params.get(slot["id"], "").strip()
        if len(value) > MAX_PARAM_CHARS:
            raise HTTPException(422, f"{slot['label']} is too long (at most {MAX_PARAM_CHARS} characters).")
        if slot["part"] == "media" and value and not value.startswith(("https://", "{{")):
            raise HTTPException(422, f"The {slot['var']} link must start with https:// (Meta downloads it from there).")
        params[slot["id"]] = value
    account.template_params = {**(account.template_params or {}), template["key"]: params}
    account.updated_at = now()
    db.add(account)
    db.commit()
    return _overview(db, client_id)


class TestIn(BaseModel):
    name: str
    language: str
    phone: str


@router.post("/api/clients/{client_id}/whatsapp/test")
async def send_test(client_id: str, body: TestIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Send a template to a number now. Variables are filled from the lead with that number, if
    there is one; otherwise only {{phone}} and {{business_name}} are known (fallbacks apply)."""
    client_or_404(db, who, client_id)
    account = _account_or_404(db, client_id)
    phone = normalize_phone(body.phone)
    if not phone:
        raise HTTPException(422, "Enter a phone number with its country code, e.g. +91 98765 43210.")
    lead = find_lead(db, client_id, phone)
    message = whatsapp.new_message(db, account, lead, phone, body.name, body.language)
    if message.status == "failed":
        raise HTTPException(422, message.error)
    message.trigger = "test"
    db.add(message)
    db.commit()
    await whatsapp.send(message.id)
    db.refresh(message)
    return whatsapp.message_out(message, {lead.id: lead} if lead else {}, {})


@router.get("/api/clients/{client_id}/whatsapp/messages")
def list_messages(
    client_id: str,
    status: str = "",
    campaign_id: str = "",
    cursor: str | None = None,
    ids: str | None = None,
    limit: int = paging.PAGE_SIZE,
    who: Principal = Depends(principal),
    db: Session = Depends(get_session),
):
    """The message log a page at a time, newest first (app.api.paging): {items, next_cursor, total,
    counts}; total and counts on the first page only. ids: just those messages, if they still match."""
    client_or_404(db, who, client_id)
    where = [WhatsAppMessage.client_id == client_id]
    if status in ("pending", "sent", "failed"):
        where.append(WhatsAppMessage.status == status)
    if campaign_id:
        where.append(WhatsAppMessage.campaign_id == campaign_id)
    newest_first = (WhatsAppMessage.created_at.desc(), WhatsAppMessage.id.desc())
    if ids is not None:
        rows = db.exec(select(WhatsAppMessage).where(WhatsAppMessage.id.in_(paging.id_list(ids)), *where).order_by(*newest_first)).all()
        return {"items": _message_rows(db, list(rows)), "next_cursor": None}
    limit = paging.page_size(limit)
    query = select(WhatsAppMessage).where(*where)
    if cursor:
        query = query.where(paging.older_than(WhatsAppMessage.created_at, WhatsAppMessage.id, cursor))
    rows = db.exec(query.order_by(*newest_first).limit(limit + 1)).all()
    page, next_cursor = paging.page_of(list(rows), limit, lambda m: paging.time_cursor(m.created_at, m.id))
    out = {"items": _message_rows(db, page), "next_cursor": next_cursor}
    if not cursor:
        out["total"] = db.exec(select(func.count()).select_from(WhatsAppMessage).where(*where)).one()
        out["counts"] = whatsapp.counts(db, client_id=client_id)
    return out


@router.get("/api/clients/{client_id}/whatsapp/counts")
def message_counts(client_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """How many of the client's messages are pending, sent, failed, delivered and read."""
    client_or_404(db, who, client_id)
    return whatsapp.counts(db, client_id=client_id)


def _message_rows(db: Session, rows: list[WhatsAppMessage]) -> list[dict]:
    lead_ids = {m.lead_id for m in rows if m.lead_id}
    campaign_ids = {m.campaign_id for m in rows if m.campaign_id}
    leads = {x.id: x for x in db.exec(select(Lead).where(Lead.id.in_(lead_ids))).all()} if lead_ids else {}
    campaigns = {x.id: x for x in db.exec(select(Campaign).where(Campaign.id.in_(campaign_ids))).all()} if campaign_ids else {}
    return [whatsapp.message_out(m, leads, campaigns) for m in rows]


@router.post("/api/whatsapp-messages/{message_id}/resend")
def resend_message(message_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    message = db.get(WhatsAppMessage, message_id)
    if message is None or not (who.is_admin or who.client_id == message.client_id):
        raise HTTPException(404, "Message not found")
    if message.status != "failed":
        raise HTTPException(400, "Only a failed message can be sent again.")
    if why := whatsapp.resend_blocked(message):
        raise HTTPException(409, why)
    if message.attempts == 0 and message.kind != "text":
        # It never got as far as Meta (template gone, a variable empty, WhatsApp disconnected):
        # build it again with today's settings.
        account = _account_or_404(db, message.client_id)
        lead = db.get(Lead, message.lead_id) if message.lead_id else None
        rebuilt = whatsapp.new_message(db, account, lead, message.to_phone, message.template, message.language)
        if rebuilt.status == "failed":
            raise HTTPException(422, rebuilt.error)
        message.components, message.preview = rebuilt.components, rebuilt.preview
    whatsapp.resend(db, message)
    db.commit()
    db.refresh(message)
    lead = db.get(Lead, message.lead_id) if message.lead_id else None
    campaign = db.get(Campaign, message.campaign_id) if message.campaign_id else None
    return whatsapp.message_out(message, {lead.id: lead} if lead else {}, {campaign.id: campaign} if campaign else {})


# ---------------------------------------------------------------- Meta's webhook (public)


@router.get(whatsapp.WEBHOOK_PATH)
def verify_webhook(request: Request):
    """Meta checks the webhook when the client saves it in its app: echo the challenge if the verify
    token is ours."""
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and hmac.compare_digest(q.get("hub.verify_token", ""), whatsapp.verify_token()):
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403, "The verify token doesn't match the one on VoicePilot's WhatsApp page.")


@router.post(whatsapp.WEBHOOK_PATH)
async def receive_webhook(request: Request, db: Session = Depends(get_session)):
    """Delivery reports for the messages we sent: trusted only when signed with the App secret of the
    connected account they are for."""
    body = await request.body()
    if not whatsapp.handle_webhook(db, body, request.headers.get("x-hub-signature-256", "")):
        raise HTTPException(401, "Invalid signature")
    db.commit()
    return Response(status_code=200)
