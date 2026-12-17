"""SQLite (via SQLModel) for the prototype. Swap DATABASE_URL for Postgres later."""

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import JSON, Column, Index, UniqueConstraint, inspect, text
from sqlmodel import Field, Session, SQLModel, create_engine

from app.core.config import DATABASE_URL


def _now() -> datetime:
    return datetime.now(UTC)


def _id() -> str:
    return uuid4().hex[:12]


class Client(SQLModel, table=True):
    id: str = Field(default_factory=_id, primary_key=True)
    name: str
    industry: str = ""
    contact_name: str = ""
    contact_phone: str = ""
    contact_email: str = ""
    notes: str = ""
    created_at: datetime = Field(default_factory=_now)


class ClientUser(SQLModel, table=True):
    """A sign-in to the client portal. It sees and manages only its own client's agents, numbers
    and calls. (The administrator is not a row: it signs in with ADMIN_EMAIL from .env.)"""

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True)
    email: str = Field(index=True, unique=True)  # stored lower-case
    name: str = ""
    password_hash: str
    # A password the admin generated or set, encrypted (app.core.crypto) so the admin can see it and
    # share it with the client. Cleared once the client sets their own password.
    temp_password: str = ""
    active: bool = True
    # Part of every session token: bumped when the password changes or the login is disabled,
    # which signs out that login's existing sessions.
    session_epoch: int = 0
    last_login_at: datetime | None = None
    created_at: datetime = Field(default_factory=_now)


class Agent(SQLModel, table=True):
    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True)
    name: str
    config: dict = Field(sa_column=Column(JSON, nullable=False))
    version: int = 1
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


class PhoneLine(SQLModel, table=True):
    """A client's own phone number on their own Exotel or Plivo account (bring your own number)."""

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True)
    provider: str  # exotel | plivo
    label: str = ""
    number: str  # the number customers call, and the caller ID for outbound calls
    inbound_agent_id: str = ""  # the agent that answers calls to this number
    # Non-secret account settings: exotel {account_sid, subdomain, flow_app_id};
    # plivo {auth_id, app_id, previous_app_id}. The app ids are set by us when we connect the number.
    settings: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    # API key/token, encrypted (app.telephony.lines). Never sent to the browser.
    secrets: str = ""
    # Phone-line rate for this number's calls; None = the provider default from .env.
    price_per_min: float | None = None
    pulse_secs: int | None = None
    status: str = "unchecked"  # unchecked | ok | warning | error
    status_detail: str = ""
    checked_at: datetime | None = None
    created_at: datetime = Field(default_factory=_now)


class CallSession(SQLModel, table=True):
    # The call logs list newest first, a page at a time (app.api.calls), for everyone or one agent.
    __table_args__ = (
        Index("ix_callsession_started", "started_at", "id"),
        Index("ix_callsession_agent_started", "agent_id", "started_at", "id"),
    )

    id: str = Field(default_factory=_id, primary_key=True)
    agent_id: str = Field(foreign_key="agent.id", index=True)
    agent_version: int
    channel: str  # browser | twilio | exotel | plivo | chat
    direction: str = "inbound"  # inbound | outbound
    phone_number: str = ""
    line_id: str = ""  # the client's PhoneLine the call used; "" = the workspace number from .env
    lead_id: str = Field(default="", index=True)  # the Lead this call was with, if known
    campaign_id: str = Field(default="", index=True)  # the Campaign that placed it, if any
    provider_call_id: str = ""
    status: str = "active"  # dialing | active | completed | failed | no_answer | busy
    started_at: datetime = Field(default_factory=_now)
    ended_at: datetime | None = None
    duration_secs: float = 0
    turns: int = 0
    latency_avg_ms: float | None = None
    latency_p50_ms: float | None = None
    latency_p95_ms: float | None = None
    latency_max_ms: float | None = None
    stt_seconds: float = 0
    tts_chars: int = 0
    llm_prompt_tokens: int = 0
    llm_cached_tokens: int = 0
    llm_completion_tokens: int = 0
    cost_inr: float = 0  # total: voice AI + phone line
    # Per-part cost in INR: {stt, tts, llm, telephony, telephony_billed_secs}. Empty for older calls.
    cost_breakdown: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=True))
    # Provider per part: {stt, llm, tts}. Empty for calls made before provider choice existed (all Sarvam).
    providers: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=True))
    transcript: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    latency_turns: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    error: str = ""
    # After-call extraction (app.outreach.analysis): {summary, outcome, callback_time, fields, at}.
    analysis: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=True))


class Lead(SQLModel, table=True):
    """A person a client's agents can call: imported from CSV, added by hand, or an inbound caller.
    Later also synced from the client's CRM (source "crm", with its record id in external_id)."""

    __table_args__ = (
        UniqueConstraint("client_id", "phone", name="uq_lead_client_phone"),
        Index("ix_lead_client_created", "client_id", "created_at", "id"),  # the Leads page, newest first
    )

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True)
    phone: str = Field(index=True)  # E.164, e.g. +919876543210: the key leads are matched on
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    source: str = "manual"  # manual | csv | inbound | crm | sheets | webhook
    external_id: str = ""  # the lead's id in the source system (CRM), for syncing back later
    fields: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))  # custom fields
    # new (never called) | existing (already in the CRM/sheet when it was connected: not called
    # automatically) | queued | calling | answered | no_answer | unreachable
    status: str = Field(default="new", index=True)
    # From the last answered call's analysis: interested | not_interested | callback | do_not_call |
    # wrong_number | no_decision ("" until a call is answered).
    outcome: str = ""
    summary: str = ""
    callback_time: str = ""
    do_not_call: bool = False
    notes: str = ""
    attempts: int = 0  # calls placed to this lead, all campaigns and manual calls together
    last_call_id: str = ""
    last_called_at: datetime | None = None
    created_at: datetime = Field(default_factory=_now, index=True)
    updated_at: datetime = Field(default_factory=_now)


class Campaign(SQLModel, table=True):
    """Calls a fixed list of a client's new leads with one agent from one of the client's numbers,
    inside a daily calling window, a few at a time, retrying no-answers (app.outreach.campaigns)."""

    __table_args__ = (Index("ix_campaign_client_created", "client_id", "created_at", "id"),)  # the Campaigns page

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True)
    name: str
    agent_id: str
    line_id: str
    status: str = Field(default="running", index=True)  # scheduled | running | paused | completed | cancelled
    start_at: datetime | None = None  # None = as soon as it's created
    # Calling window in India time (IST), as minutes after midnight, and the days it runs (0 = Monday).
    window_start: int = 9 * 60
    window_end: int = 21 * 60
    days: list = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6], sa_column=Column(JSON, nullable=False))
    # Always on: keeps adding new leads as they arrive (CRM, sheet, imports) instead of a fixed list.
    always_on: bool = False
    max_concurrent: int = 2
    max_attempts: int = 3  # calls per lead, including the first
    retry_gap_minutes: int = 120
    filters: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))  # how the leads were chosen
    # WhatsApp follow-ups (app.integrations.whatsapp): which approved template goes to a lead after
    # its call ends this way. {trigger: {"name": template name, "language": code}}; trigger is
    # not_answered or an outcome. Empty = no WhatsApp messages.
    whatsapp: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    # What a tap on a quick-reply button of those messages does (app.outreach.callbacks): call the
    # lead back, mark them not interested or stop calling them. Empty = taps are only logged.
    callback: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    total: int = 0
    fail_streak: int = 0  # dial errors in a row; 3 pauses the campaign
    last_error: str = ""
    created_at: datetime = Field(default_factory=_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class CampaignEntry(SQLModel, table=True):
    """One lead in one campaign."""

    # A campaign's leads a page at a time, all or by status (app.api.campaigns).
    __table_args__ = (
        Index("ix_campaignentry_campaign_id_id", "campaign_id", "id"),
        Index("ix_campaignentry_campaign_status", "campaign_id", "status", "id"),
    )

    id: str = Field(default_factory=_id, primary_key=True)
    campaign_id: str = Field(foreign_key="campaign.id", index=True)
    lead_id: str = Field(index=True)
    # queued | calling | retry | done (answered) | unreachable | skipped | cancelled
    status: str = Field(default="queued", index=True)
    attempts: int = 0
    next_attempt_at: datetime | None = None
    last_call_id: str = Field(default="", index=True)
    outcome: str = ""
    updated_at: datetime = Field(default_factory=_now)


class KnowledgeDoc(SQLModel, table=True):
    """Text an agent can answer from: written, uploaded (PDF, Word, text) or read from a web page."""

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True)
    title: str
    kind: str = "text"  # text | file | url
    source: str = ""  # file name or URL
    content: str = ""
    chars: int = 0
    all_agents: bool = True  # False = only the agents in agent_ids
    agent_ids: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


class Integration(SQLModel, table=True):
    """A client's connection to an outside tool (app.integrations): Zoho CRM, HubSpot, Google Sheets,
    Google Calendar or Calendly. One per provider per client. OAuth tokens are encrypted
    (app.core.crypto)."""

    __table_args__ = (UniqueConstraint("client_id", "provider", name="uq_integration_client_provider"),)

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True)
    provider: str  # zoho_crm | hubspot | google_sheets | google_calendar | calendly
    status: str = "connected"  # connected | error
    account: str = ""  # who is connected: Zoho organisation, Google email
    # Provider settings (non-secret): Zoho api/accounts domains, which statuses mean "new",
    # outcome -> status mapping; sheet id and columns; calendar id and booking hours...
    settings: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    secrets: str = ""  # encrypted {refresh_token, access_token, expires_at}
    sync_cursor: str = ""  # where the last import stopped (e.g. Zoho Modified_Time)
    last_sync_at: datetime | None = None
    last_sync_result: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    last_error: str = ""
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


class SyncJob(SQLModel, table=True):
    """A call result to write back to a lead's CRM or sheet. Kept in the database, so a restart or a
    provider outage doesn't lose it; retried a few times (app.integrations.sync)."""

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(index=True)
    integration_id: str = Field(index=True)
    lead_id: str = ""
    call_id: str = ""
    kind: str = "call_result"  # call_result (answered, analysed) | unreachable
    status: str = Field(default="pending", index=True)  # pending | done | failed
    attempts: int = 0
    next_at: datetime = Field(default_factory=_now)
    message: str = ""  # what was written, or why it failed
    # Steps already done, so a retry doesn't repeat them (HubSpot: contact, call, task, deal ids).
    progress: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=True))
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


class CustomTool(SQLModel, table=True):
    """One of the client's own APIs that agents can call during calls (Integrations → Custom tools),
    e.g. "check an order's status". The client chooses which agents may use it
    (app.integrations.custom_tools). Header values marked secret are encrypted (app.core.crypto)."""

    __table_args__ = (UniqueConstraint("client_id", "name", name="uq_customtool_client_name"),)

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True)
    name: str  # the function name the AI model sees, snake_case
    description: str = ""  # when to use it and what it returns (for the AI model)
    method: str = "POST"  # GET | POST | PUT | PATCH | DELETE
    url: str = ""  # may hold {{placeholders}}, filled from the details the agent collects or the caller
    # [{name, value, secret}]: a secret header's value is "" here and lives in `secrets`.
    headers: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    secrets: str = ""  # encrypted {header name (lower-case): value}
    # [{name, type, description, required, enum}]: the details the agent collects and sends.
    parameters: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    timeout_secs: float = 8.0
    wait_message: str = ""  # said while the request runs, e.g. "One moment, let me check."
    enabled: bool = True
    all_agents: bool = True  # False = only the agents in agent_ids
    agent_ids: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    last_used_at: datetime | None = None
    last_status: str = ""  # ok | error (the last call made during a conversation)
    last_error: str = ""
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


class IncomingWebhook(SQLModel, table=True):
    """A URL the client's other apps (website forms, Zapier, Make, n8n, their own software) send
    leads to (app.integrations.webhooks). The URL holds a random token: anyone with it can add
    leads, so only its hash is searchable and the token itself is encrypted; it can be replaced."""

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True)
    name: str
    token_hash: str = Field(index=True, unique=True)  # sha256 of the URL's token
    secrets: str = ""  # encrypted {"token": ...}
    # Where each lead detail is in the request, as a dotted path: {phone: "data.mobile", ...}.
    # Empty = found automatically from common names (phone, mobile, name, email...).
    mapping: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    update_existing: bool = True  # a number that's already a lead gets its details filled in
    enabled: bool = True
    received: int = 0  # requests accepted
    leads_added: int = 0
    last_received_at: datetime | None = None
    last_error: str = ""
    recent: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))  # last 20 requests
    last_payload: str = ""  # the last request body (cut to 8 KB), to help match fields
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


class OutgoingWebhook(SQLModel, table=True):
    """A URL of the client's that VoicePilot sends events to (call results, missed calls, bookings,
    campaign updates), signed with the webhook's secret (app.integrations.webhooks)."""

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True)
    name: str
    url: str
    events: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    all_agents: bool = True  # False = only events from the agents in agent_ids
    agent_ids: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    headers: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))  # as CustomTool.headers
    secrets: str = ""  # encrypted {"signing_secret": ..., "headers": {name: value}}
    include_transcript: bool = True
    enabled: bool = True
    last_delivery_at: datetime | None = None
    last_status: str = ""  # ok | error
    last_error: str = ""
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


class WebhookDelivery(SQLModel, table=True):
    """One event to send to one outgoing webhook. Kept in the database, so a restart or the client's
    server being down doesn't lose it; retried with growing gaps (app.integrations.webhooks)."""

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(index=True)
    webhook_id: str = Field(index=True)
    event: str
    dedupe_key: str = Field(default="", index=True)  # e.g. "call.completed:<call id>": queued once
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    status: str = Field(default="pending", index=True)  # pending | done | failed
    attempts: int = 0
    next_at: datetime = Field(default_factory=_now, index=True)
    response_code: int | None = None
    response_body: str = ""
    error: str = ""
    duration_ms: int | None = None
    created_at: datetime = Field(default_factory=_now, index=True)
    delivered_at: datetime | None = None


class WhatsAppAccount(SQLModel, table=True):
    """A client's own WhatsApp Business number on Meta's WhatsApp Cloud API, used to send approved
    template messages after campaign calls (app.integrations.whatsapp). One per client. The access
    token is encrypted (app.core.crypto) and never sent to the browser."""

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(foreign_key="client.id", index=True, unique=True)
    business_account_id: str  # the WhatsApp Business Account (WABA) id: where the templates live
    phone_number_id: str  # the sending number's id (not the number itself)
    secrets: str = ""  # encrypted {"access_token": ...}
    enabled: bool = True  # False = nothing is sent (queued messages wait)
    # From Meta when the connection is checked.
    display_phone: str = ""
    verified_name: str = ""
    quality_rating: str = ""
    status: str = "ok"  # ok | error (Meta refused the token or the number)
    status_detail: str = ""
    checked_at: datetime | None = None
    # The account's message templates as Meta last listed them (name, language, status, category,
    # components...), refreshed on connect and on "Refresh templates".
    templates: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    templates_synced_at: datetime | None = None
    # What fills each template's variables: {"<name>:<language>": {slot id: text with {{variables}}}}.
    template_params: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


class WhatsAppMessage(SQLModel, table=True):
    """One WhatsApp message to one lead: a template queued when a campaign call ends, or a text
    reply to a button the lead tapped. Sent by a background worker with retries, and kept as the
    log on the WhatsApp page."""

    __table_args__ = (Index("ix_whatsappmessage_client_created", "client_id", "created_at", "id"),)  # the WhatsApp page's log

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(index=True)
    campaign_id: str = Field(default="", index=True)
    lead_id: str = Field(default="", index=True)
    call_id: str = ""
    # template | text (a plain reply, allowed for 24 hours after the lead wrote or tapped a button;
    # its text is in preview)
    kind: str = "template"
    trigger: str = ""  # not_answered | an outcome (interested, callback...) | reply (to a button tap) | test
    # "<campaign id>:<lead id>" so a lead gets at most one follow-up per campaign; "" for tests.
    dedupe_key: str = Field(default="", index=True)
    to_phone: str = ""  # E.164
    template: str = ""
    language: str = ""
    # The template's filled-in components, exactly as sent to Meta.
    components: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    preview: str = ""  # the message body with its variables filled in, for the log
    # pending | sent (Meta accepted it) | failed (Meta refused it, or reported later that it couldn't deliver it)
    status: str = Field(default="pending", index=True)
    attempts: int = 0
    next_at: datetime = Field(default_factory=_now, index=True)
    wa_message_id: str = Field(default="", index=True)  # Meta's id for the sent message (wamid...)
    error: str = ""
    error_code: int | None = None  # Meta's error code, e.g. 131049 (held back: per-user marketing limit)
    created_at: datetime = Field(default_factory=_now, index=True)
    sent_at: datetime | None = None
    # From Meta's webhook (delivery reports), when the client's app sends them to us.
    delivered_at: datetime | None = None
    read_at: datetime | None = None
    failed_at: datetime | None = None
    # The quick-reply button the lead last tapped on this message (from Meta's webhook).
    reply: str = ""
    replied_at: datetime | None = None
    reply_id: str = ""  # Meta's id for that tap, so a webhook Meta sends twice is handled once


class CallbackRequest(SQLModel, table=True):
    """A lead asked to be called back by tapping a button such as "Interested" on a campaign's
    WhatsApp message (app.outreach.callbacks). The campaign runner calls them with the campaign's
    agent and number, before the campaign's other leads, and even after the campaign has ended."""

    id: str = Field(default_factory=_id, primary_key=True)
    client_id: str = Field(index=True)
    campaign_id: str = Field(index=True)
    lead_id: str = Field(index=True)
    message_id: str = ""  # the WhatsAppMessage they tapped the button on
    reply_id: str = Field(default="", index=True)  # Meta's id for the tap: one request per tap
    button: str = ""  # the button's text, e.g. "Interested"
    tapped_at: datetime = Field(default_factory=_now)
    # queued | calling | retry | done (answered) | unreachable | skipped (not called: why in
    # detail) | cancelled
    status: str = Field(default="queued", index=True)
    detail: str = ""  # why it was skipped or cancelled, or the last dial error
    # Copied from the campaign when they tapped, so the call keeps the promise the reply made.
    any_time: bool = False  # call even outside the campaign's calling hours
    max_attempts: int = 2  # calls for this tap, including the first
    retry_gap_minutes: int = 15
    attempts: int = 0
    next_attempt_at: datetime | None = None
    last_call_id: str = Field(default="", index=True)
    outcome: str = ""  # from the answered call's after-call analysis
    reply_message_id: str = ""  # the WhatsAppMessage that told them when we'd call
    created_at: datetime = Field(default_factory=_now, index=True)
    updated_at: datetime = Field(default_factory=_now)


class UsageCharge(SQLModel, table=True):
    """Provider spend outside calls: text chat tests and phrase translation (AI model tokens)."""

    id: str = Field(default_factory=_id, primary_key=True)
    at: datetime = Field(default_factory=_now, index=True)
    provider: str = Field(index=True)
    part: str = "llm"
    source: str = "chat"  # chat | translate | analysis
    agent_id: str = ""
    amount_inr: float = 0
    input_tokens: int = 0
    output_tokens: int = 0


class CreditEntry(SQLModel, table=True):
    """Credits you hold with a provider. "balance" = the balance its dashboard showed at that time;
    "topup" = credits added. Remaining = latest balance + later top-ups - spend since."""

    id: str = Field(default_factory=_id, primary_key=True)
    provider: str = Field(index=True)
    kind: str  # balance | topup
    amount_inr: float
    note: str = ""
    at: datetime = Field(default_factory=_now)


class Setting(SQLModel, table=True):
    key: str = Field(primary_key=True)
    value: str = ""


if DATABASE_URL.startswith("sqlite:///"):
    Path(DATABASE_URL.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})


def init_db() -> None:
    SQLModel.metadata.create_all(engine)
    _add_missing_columns()
    with engine.begin() as conn:  # columns added above are NULL in existing rows
        conn.execute(text("UPDATE client SET contact_email = '' WHERE contact_email IS NULL"))
        conn.execute(text("UPDATE callsession SET lead_id = '' WHERE lead_id IS NULL"))
        conn.execute(text("UPDATE callsession SET campaign_id = '' WHERE campaign_id IS NULL"))
        conn.execute(text("UPDATE campaign SET always_on = 0 WHERE always_on IS NULL"))
        conn.execute(text("UPDATE campaign SET whatsapp = '{}' WHERE whatsapp IS NULL"))
        conn.execute(text("UPDATE campaign SET callback = '{}' WHERE callback IS NULL"))
        conn.execute(text("UPDATE whatsappmessage SET kind = 'template' WHERE kind IS NULL"))
        conn.execute(text("UPDATE whatsappmessage SET reply = '' WHERE reply IS NULL"))
        conn.execute(text("UPDATE whatsappmessage SET reply_id = '' WHERE reply_id IS NULL"))
        conn.execute(text("UPDATE syncjob SET progress = '{}' WHERE progress IS NULL"))
        # create_all() doesn't add indexes to tables that already existed.
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_callsession_lead_id ON callsession (lead_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_callsession_campaign_id ON callsession (campaign_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_whatsappmessage_wa_message_id ON whatsappmessage (wa_message_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_callsession_started ON callsession (started_at, id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_callsession_agent_started ON callsession (agent_id, started_at, id)"))
        # Lists read a page at a time, newest first (app.api.paging): tables made before these existed.
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_lead_client_created ON lead (client_id, created_at, id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_campaign_client_created ON campaign (client_id, created_at, id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_campaignentry_campaign_id_id ON campaignentry (campaign_id, id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_campaignentry_campaign_status ON campaignentry (campaign_id, status, id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_whatsappmessage_client_created ON whatsappmessage (client_id, created_at, id)"))


def _add_missing_columns() -> None:
    """create_all() never alters existing tables, so add columns introduced since (SQLite-safe)."""
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name not in existing:
                    kind = column.type.compile(engine.dialect)
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {kind}'))


def get_session():
    with Session(engine) as session:
        yield session


def get_setting(key: str) -> str:
    """A workspace-wide setting (e.g. inbound_agent_id), or "" if unset."""
    with Session(engine) as db:
        row = db.get(Setting, key)
        return row.value if row else ""


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(Setting, key) or Setting(key=key)
    row.value = value
    db.add(row)
