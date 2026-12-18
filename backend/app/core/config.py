"""Environment-driven settings. Secrets come only from .env / the environment."""

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BACKEND_DIR.parent / ".env")
load_dotenv(BACKEND_DIR / ".env")


def _float(name: str, default: float) -> float:
    return float(os.getenv(name, default))


def env_float(name: str, default: float) -> float:
    return _float(name, default)


# Voice AI providers. Each agent picks one per part (speech recognition, AI model, voice);
# a provider is usable once its key is set. See app/providers/catalog.py.
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "")
# Sarvam speech recognition for agents that follow the caller's language. "codemix" keeps English
# words in English letters ("Can you change to English?", "premium room"); "transcribe" writes the
# whole utterance in the script of the language it guessed, so a caller's English could come back
# in Telugu letters. Set to "transcribe" to go back to the old behaviour.
SARVAM_STT_FOLLOW_MODE = os.getenv("SARVAM_STT_FOLLOW_MODE", "codemix").strip() or "codemix"
# Navana (Bodhi) keys from platform.navana.ai (bd_...). A legacy bodhi.navana.ai account also
# needs NAVANA_CUSTOMER_ID and NAVANA_STT_URL=wss://bodhi.navana.ai.
NAVANA_API_KEY = os.getenv("NAVANA_API_KEY", "")
NAVANA_CUSTOMER_ID = os.getenv("NAVANA_CUSTOMER_ID", "")
NAVANA_STT_URL = os.getenv("NAVANA_STT_URL", "wss://stt.navana.ai")
NAVANA_TTS_URL = os.getenv("NAVANA_TTS_URL", "https://tts.navana.ai/tts/bytes")
# Gnani (Vachana) key from app.gnani.ai. Its AI model (Evon) needs early access.
GNANI_API_KEY = os.getenv("GNANI_API_KEY", "")
# Plivo voice (Koyal TTS): the Auth ID and Auth Token from console.plivo.com. This is the
# workspace's own Plivo account; clients' Plivo phone numbers keep their own credentials.
PLIVO_AUTH_ID = os.getenv("PLIVO_AUTH_ID", "").strip()
PLIVO_AUTH_TOKEN = os.getenv("PLIVO_AUTH_TOKEN", "").strip()


def provider_api_key(provider: str) -> str:
    """The provider's secret, or "" if it isn't fully configured (Plivo needs both of its values)."""
    plivo = PLIVO_AUTH_TOKEN if PLIVO_AUTH_ID else ""
    return {"sarvam": SARVAM_API_KEY, "navana": NAVANA_API_KEY, "gnani": GNANI_API_KEY, "plivo": plivo}.get(provider, "")

# Public https base URL of this backend (ngrok / AWS). Needed only for phone calls,
# because the telephony provider must reach our WebSocket from the internet.
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")

# SQLite database and the generated session secret live here (a Docker volume in production).
DATA_DIR = Path(os.getenv("DATA_DIR", BACKEND_DIR / "data"))
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'app.db'}")

# Admin sign-in. Override both in .env on the server.
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@n3xglobalsolutions.com").strip()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "n3xadminpassword")
# Signs the session cookie. If empty, one is generated and stored in DATA_DIR.
SESSION_SECRET = os.getenv("SESSION_SECRET", "")
SESSION_TTL_HOURS = int(os.getenv("SESSION_TTL_HOURS", "72"))
# Encrypts clients' phone-provider credentials in the database (a Fernet key). If empty, one is
# generated once and kept in DATA_DIR. Back it up with the database: without it they can't be read.
CREDENTIALS_KEY = os.getenv("CREDENTIALS_KEY", "")

# Integrations (app.integrations): N3X's own OAuth apps, one per provider. Clients just click
# Connect and sign in to their own account. Register these redirect URLs with each provider:
#   {OAUTH_REDIRECT_BASE}/api/integrations/zoho/callback     (Zoho API Console)
#   {OAUTH_REDIRECT_BASE}/api/integrations/google/callback   (Google Cloud Console)
#   {OAUTH_REDIRECT_BASE}/api/integrations/calendly/callback (Calendly developer portal)
#   {OAUTH_REDIRECT_BASE}/api/integrations/hubspot/callback  (HubSpot developer account)
#   {OAUTH_REDIRECT_BASE}/api/integrations/salesforce/callback (Salesforce External Client App)
#   {OAUTH_REDIRECT_BASE}/api/integrations/slack/callback    (Slack app: OAuth & Permissions)
ZOHO_CLIENT_ID = os.getenv("ZOHO_CLIENT_ID", "").strip()
ZOHO_CLIENT_SECRET = os.getenv("ZOHO_CLIENT_SECRET", "").strip()
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
CALENDLY_CLIENT_ID = os.getenv("CALENDLY_CLIENT_ID", "").strip()
CALENDLY_CLIENT_SECRET = os.getenv("CALENDLY_CLIENT_SECRET", "").strip()
HUBSPOT_CLIENT_ID = os.getenv("HUBSPOT_CLIENT_ID", "").strip()
HUBSPOT_CLIENT_SECRET = os.getenv("HUBSPOT_CLIENT_SECRET", "").strip()
# HubSpot's dated API version, used for every HubSpot call (OAuth and CRM).
HUBSPOT_API_VERSION = os.getenv("HUBSPOT_API_VERSION", "2026-03").strip()
# Salesforce: the External Client App's Consumer Key and Consumer Secret.
SALESFORCE_CLIENT_ID = os.getenv("SALESFORCE_CLIENT_ID", "").strip()
SALESFORCE_CLIENT_SECRET = os.getenv("SALESFORCE_CLIENT_SECRET", "").strip()
# Where clients sign in. https://test.salesforce.com signs in to sandboxes instead of real orgs.
SALESFORCE_LOGIN_URL = os.getenv("SALESFORCE_LOGIN_URL", "https://login.salesforce.com").strip().rstrip("/")
SALESFORCE_API_VERSION = os.getenv("SALESFORCE_API_VERSION", "v64.0").strip()
# Slack: the Slack app's Client ID, Client Secret and Signing Secret (Basic Information page). The
# signing secret checks that button clicks, /voicepilot commands and events really come from Slack.
SLACK_CLIENT_ID = os.getenv("SLACK_CLIENT_ID", "").strip()
SLACK_CLIENT_SECRET = os.getenv("SLACK_CLIENT_SECRET", "").strip()
SLACK_SIGNING_SECRET = os.getenv("SLACK_SIGNING_SECRET", "").strip()
# WhatsApp follow-ups (app.integrations.whatsapp): each client enters its own WhatsApp Business
# account, number id and token on the WhatsApp page; only Meta's Graph API version is set here.
WHATSAPP_GRAPH_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v24.0").strip()
# The address people open the app on (the sign-in comes back here). Defaults to PUBLIC_BASE_URL;
# locally set it to http://localhost:5173 (dev UI) or http://localhost:7860.
OAUTH_REDIRECT_BASE = (os.getenv("OAUTH_REDIRECT_BASE", "") or PUBLIC_BASE_URL).rstrip("/")
# How often connected CRMs and sheets are checked for new leads.
SYNC_INTERVAL_SECS = int(os.getenv("SYNC_INTERVAL_SECS", "180"))

# Credit guards: every call is hard-capped, whatever the agent config says.
MAX_CALL_SECONDS_CAP = int(os.getenv("MAX_CALL_SECONDS_CAP", "300"))
# Voice AI cost cap per call (phone line not included). ~Rs 2.8/min at current rates, so Rs 10 ~ 3.5 min.
MAX_COST_PER_CALL_INR = _float("MAX_COST_PER_CALL_INR", 10.0)

# Phone calls: the greeting waits for the caller's first "Hello?" (or this many seconds), so it
# isn't spoken into a line that isn't playing audio yet and lost.
GREETING_WAIT_OUTBOUND_SECS = _float("GREETING_WAIT_OUTBOUND_SECS", 2.5)
GREETING_WAIT_INBOUND_SECS = _float("GREETING_WAIT_INBOUND_SECS", 1.0)

# Outbound phone calls: hang up when the line's first words are a voicemail greeting or a network
# message ("leave a message after the tone", "the number you are calling is switched off"), and
# count the call as not answered. Only what the line says in the first VOICEMAIL_DETECT_SECS counts.
VOICEMAIL_DETECTION = os.getenv("VOICEMAIL_DETECTION", "true").lower() not in ("0", "false", "no", "off")
VOICEMAIL_DETECT_SECS = _float("VOICEMAIL_DETECT_SECS", 30.0)
# More phrases to listen for, comma-separated: e.g. a network message seen in a call's transcript.
VOICEMAIL_EXTRA_PHRASES = [p.strip() for p in os.getenv("VOICEMAIL_EXTRA_PHRASES", "").split(",") if p.strip()]

# Telephony: Twilio
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_PHONE_NUMBER = os.getenv("TWILIO_PHONE_NUMBER", "")

# Telephony: Exotel
EXOTEL_API_KEY = os.getenv("EXOTEL_API_KEY", "")
EXOTEL_API_TOKEN = os.getenv("EXOTEL_API_TOKEN", "")
EXOTEL_ACCOUNT_SID = os.getenv("EXOTEL_ACCOUNT_SID", "")
EXOTEL_SUBDOMAIN = os.getenv("EXOTEL_SUBDOMAIN", "api.exotel.com")  # api.in.exotel.com for Mumbai
EXOTEL_CALLER_ID = os.getenv("EXOTEL_CALLER_ID", "")  # your ExoPhone
EXOTEL_FLOW_APP_ID = os.getenv("EXOTEL_FLOW_APP_ID", "")  # flow containing the Voicebot applet

# Voice AI prices (INR, ex-GST) are per provider: see app/providers/catalog.py for every
# PRICE_* variable and its default.

# Phone line prices in INR per minute, billed in whole pulses from when the call is
# answered. Exotel and Twilio quote rates per account: copy yours from your invoice/plan.
PRICE_EXOTEL_PER_MIN = _float("PRICE_EXOTEL_PER_MIN", 1.00)
EXOTEL_PULSE_SECS = int(os.getenv("EXOTEL_PULSE_SECS", "60"))
PRICE_TWILIO_PER_MIN = _float("PRICE_TWILIO_PER_MIN", 0.0)
TWILIO_PULSE_SECS = int(os.getenv("TWILIO_PULSE_SECS", "60"))
# Default for clients' Plivo numbers; each number can override its rate.
PRICE_PLIVO_PER_MIN = _float("PRICE_PLIVO_PER_MIN", 0.0)
PLIVO_PULSE_SECS = int(os.getenv("PLIVO_PULSE_SECS", "60"))


def telephony_rate(channel: str) -> tuple[float, int]:
    """(INR per minute, pulse seconds) for a call channel; browser/chat calls have no line cost."""
    if channel == "exotel":
        return PRICE_EXOTEL_PER_MIN, EXOTEL_PULSE_SECS
    if channel == "twilio":
        return PRICE_TWILIO_PER_MIN, TWILIO_PULSE_SECS
    if channel == "plivo":
        return PRICE_PLIVO_PER_MIN, PLIVO_PULSE_SECS
    return 0.0, 0


def twilio_configured() -> bool:
    return bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER)


def exotel_configured() -> bool:
    return bool(
        EXOTEL_API_KEY
        and EXOTEL_API_TOKEN
        and EXOTEL_ACCOUNT_SID
        and EXOTEL_CALLER_ID
        and EXOTEL_FLOW_APP_ID
    )
