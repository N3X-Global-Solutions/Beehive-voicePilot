"""Clients and their agents.

The administrator onboards a client (client + first agent + portal login, in one step) and manages
every client. A client login sees only its own client, and may add and edit that client's agents;
which voice AI providers an agent runs on stays the administrator's choice.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlmodel import Session, select

from app.agents.models import AgentConfig
from app.api.deps import agent_or_404, agent_out, client_or_404, client_payload
from app.core import accounts
from app.core.db import (
    Agent,
    CallSession,
    Campaign,
    CampaignEntry,
    Client,
    ClientUser,
    CustomTool,
    IncomingWebhook,
    Integration,
    KnowledgeDoc,
    Lead,
    OutgoingWebhook,
    PhoneLine,
    SyncJob,
    WebhookDelivery,
    WhatsAppAccount,
    WhatsAppMessage,
    get_session,
    set_setting,
)
from app.core.security import Principal, principal, require_admin
from app.providers import catalog
from app.telephony import lines

router = APIRouter(tags=["clients & agents"])

PROVIDER_FIELDS = ("stt_provider", "llm_provider", "tts_provider")


class ClientIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    industry: str = Field(default="", max_length=120)
    contact_name: str = Field(default="", max_length=120)
    contact_phone: str = Field(default="", max_length=40)
    contact_email: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=4000)


class AgentIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    config: AgentConfig = Field(default_factory=AgentConfig)


class LoginIn(BaseModel):
    """The client's portal login. Blank email = a generated placeholder; blank password = generated."""

    email: str = Field(default="", max_length=200)
    name: str = Field(default="", max_length=120)
    password: str = Field(default="", max_length=200)


class CreateClientIn(BaseModel):
    client: ClientIn
    agent: AgentIn
    login: LoginIn = Field(default_factory=LoginIn)


def _clean(body: ClientIn) -> dict:
    data = {k: v.strip() for k, v in body.model_dump().items()}
    if data["contact_email"] and not accounts.EMAIL_RE.fullmatch(data["contact_email"]):
        raise HTTPException(422, "Enter a valid contact email, or leave it blank.")
    return data


def _with_client_providers(db: Session, client_id: str, config: dict) -> dict:
    """A client's new agent runs on the providers of its first agent (the admin's choice). If that
    changes the voice provider, keep the language when it still works and pick a fitting voice."""
    first = db.exec(select(Agent).where(Agent.client_id == client_id).order_by(Agent.created_at)).first()
    source = AgentConfig.model_validate(first.config) if first else AgentConfig()
    config = {**config, **{k: getattr(source, k) for k in PROVIDER_FIELDS}}
    if config["language"] not in catalog.call_languages(config["stt_provider"], config["tts_provider"]):
        config["language"] = source.language
    voice = catalog.find_voice(config["tts_provider"], config["voice"])
    if voice is None or not catalog.voice_fits(voice, config["language"]):
        config["voice"] = catalog.default_voice(config["tts_provider"], config["language"]) or source.voice
    return config


@router.get("/api/clients")
def list_clients(who: Principal = Depends(principal), db: Session = Depends(get_session)):
    query = select(Client).order_by(Client.created_at.desc())
    if not who.is_admin:
        query = query.where(Client.id == who.client_id)
    return [client_payload(db, c, who) for c in db.exec(query).all()]


@router.post("/api/clients", status_code=201)
def create_client(body: CreateClientIn, who: Principal = Depends(require_admin), db: Session = Depends(get_session)):
    """Onboard a client: the client, its first agent and its portal login, all or nothing."""
    client = Client(**_clean(body.client))
    db.add(client)
    db.flush()
    db.add(Agent(client_id=client.id, name=body.agent.name, config=body.agent.config.model_dump()))
    login = body.login
    accounts.create_login(db, client, email=login.email or client.contact_email, name=login.name, password=login.password)
    db.commit()
    db.refresh(client)
    return client_payload(db, client, who)


@router.get("/api/clients/{client_id}")
def get_client(client_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    return client_payload(db, client_or_404(db, who, client_id), who)


@router.put("/api/clients/{client_id}")
def update_client(client_id: str, body: ClientIn, who: Principal = Depends(require_admin), db: Session = Depends(get_session)):
    client = client_or_404(db, who, client_id)
    for k, v in _clean(body).items():
        setattr(client, k, v)
    db.add(client)
    db.commit()
    return client_payload(db, client, who)


@router.delete("/api/clients/{client_id}", status_code=204)
async def delete_client(client_id: str, who: Principal = Depends(require_admin), db: Session = Depends(get_session)):
    client = client_or_404(db, who, client_id)
    for line in db.exec(select(PhoneLine).where(PhoneLine.client_id == client_id)).all():
        if line.provider == "plivo":
            await lines.disconnect_plivo(line)  # best effort: give the number back
        db.delete(line)
    agent_ids = db.exec(select(Agent.id).where(Agent.client_id == client_id)).all()
    if agent_ids:
        db.exec(delete(CallSession).where(CallSession.agent_id.in_(agent_ids)))
        db.exec(delete(Agent).where(Agent.id.in_(agent_ids)))
    db.exec(delete(ClientUser).where(ClientUser.client_id == client_id))
    campaign_ids = db.exec(select(Campaign.id).where(Campaign.client_id == client_id)).all()
    if campaign_ids:
        db.exec(delete(CampaignEntry).where(CampaignEntry.campaign_id.in_(campaign_ids)))
        db.exec(delete(Campaign).where(Campaign.id.in_(campaign_ids)))
    db.exec(delete(Lead).where(Lead.client_id == client_id))
    db.exec(delete(KnowledgeDoc).where(KnowledgeDoc.client_id == client_id))
    db.exec(delete(SyncJob).where(SyncJob.client_id == client_id))
    db.exec(delete(Integration).where(Integration.client_id == client_id))
    db.exec(delete(CustomTool).where(CustomTool.client_id == client_id))
    db.exec(delete(WebhookDelivery).where(WebhookDelivery.client_id == client_id))
    db.exec(delete(IncomingWebhook).where(IncomingWebhook.client_id == client_id))
    db.exec(delete(OutgoingWebhook).where(OutgoingWebhook.client_id == client_id))
    db.exec(delete(WhatsAppMessage).where(WhatsAppMessage.client_id == client_id))
    db.exec(delete(WhatsAppAccount).where(WhatsAppAccount.client_id == client_id))
    db.delete(client)
    db.commit()


@router.post("/api/clients/{client_id}/agents", status_code=201)
def add_agent(client_id: str, body: AgentIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    client_or_404(db, who, client_id)
    config = body.config.model_dump()
    if not who.is_admin:
        config = _with_client_providers(db, client_id, config)
    agent = Agent(client_id=client_id, name=body.name, config=AgentConfig.model_validate(config).model_dump())
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


@router.get("/api/agents/{agent_id}")
def get_agent(agent_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    return agent_out(agent_or_404(db, agent_id, who))


@router.put("/api/agents/{agent_id}")
def update_agent(agent_id: str, body: AgentIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    agent = agent_or_404(db, agent_id, who)
    config = body.config.model_dump()
    if not who.is_admin:  # clients edit the agent, not which providers it runs on
        saved = AgentConfig.model_validate(agent.config)
        config.update({k: getattr(saved, k) for k in PROVIDER_FIELDS})
    was_draft = AgentConfig.model_validate(agent.config).is_draft()
    agent.name = body.name
    agent.config = AgentConfig.model_validate(config).model_dump()
    # The Create agent wizard autosaves a draft as you type: that isn't a new version. Going live is.
    if not (was_draft and body.config.is_draft()):
        agent.version += 1
    agent.updated_at = datetime.now(UTC)
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


@router.delete("/api/agents/{agent_id}", status_code=204)
def delete_draft_agent(agent_id: str, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Delete an agent that never went live (the Create agent wizard's "Delete draft"), with its
    test calls. Live agents can't be deleted here: their calls are the client's history."""
    agent = agent_or_404(db, agent_id, who)
    if not AgentConfig.model_validate(agent.config).is_draft():
        raise HTTPException(409, "Only a draft agent can be deleted.")
    if db.exec(select(Campaign.id).where(Campaign.agent_id == agent_id)).first():
        raise HTTPException(409, "A campaign uses this agent, so it can't be deleted.")
    for line in db.exec(select(PhoneLine).where(PhoneLine.inbound_agent_id == agent_id)).all():
        line.inbound_agent_id = ""
        db.add(line)
    for model in (KnowledgeDoc, CustomTool, OutgoingWebhook):
        for row in db.exec(select(model).where(model.client_id == agent.client_id)).all():
            if agent_id in (row.agent_ids or []):
                row.agent_ids = [a for a in row.agent_ids if a != agent_id]
                if not row.agent_ids:  # it was only for this agent: keep it, for every agent
                    row.all_agents = True
                db.add(row)
    db.exec(delete(CallSession).where(CallSession.agent_id == agent_id))
    db.delete(agent)
    db.commit()


@router.put("/api/agents/{agent_id}/inbound")
def set_inbound_agent(agent_id: str, who: Principal = Depends(require_admin), db: Session = Depends(get_session)):
    """The agent that answers calls to the workspace phone number (.env)."""
    agent_or_404(db, agent_id, who)
    set_setting(db, "inbound_agent_id", agent_id)
    db.commit()
    return {"inbound_agent_id": agent_id}
