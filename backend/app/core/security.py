"""Sign-in sessions, roles and the API guard. The login routes that issue tokens are in app.api.auth.

Two kinds of account sign in:
- the administrator: ADMIN_EMAIL / ADMIN_PASSWORD from .env. Sees and manages every client.
- client logins (ClientUser rows): see and manage only their own client's agents, numbers and calls.

The cookie holds "<subject>|<epoch>|<expiry>|<signature>", HMAC-SHA256-signed with SESSION_SECRET,
so no session table is needed. subject is "admin:<email>" or "client:<login id>"; epoch is the
login's session_epoch, bumped when its password changes or it is disabled, which ends its sessions.
The cookie is HttpOnly (JavaScript can't read it) and SameSite=Lax, and it is marked Secure when the
request came in over HTTPS (via the reverse proxy).

Client logins are denied by default: they may call only the routes in CLIENT_ROUTES, and those
routes check that the agent, number or call belongs to the login's client (app.api.deps).
"""

import base64
import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlmodel import Session
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core import config
from app.core.db import Client, ClientUser, engine

COOKIE_NAME = "vas_session"

# /api paths that work without a session. Everything else under /api needs one.
# - health/login/logout/me: the login page needs them before anyone is signed in.
# - demo/order-status: the agent itself calls this mock tool over HTTP during calls.
# Telephony webhooks (/telephony/*, /ws/telephony*) are outside /api, so they stay
# reachable by Twilio, Exotel and Plivo.
PUBLIC_API_PATHS = {
    "/api/healthz",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/me",
    "/api/demo/order-status",
    # OAuth sign-ins come back here from Zoho/Google/Calendly/HubSpot/Salesforce/Slack; checked by signed state + cookie.
    "/api/integrations/zoho/callback",
    "/api/integrations/google/callback",
    "/api/integrations/calendly/callback",
    "/api/integrations/hubspot/callback",
    "/api/integrations/salesforce/callback",
    "/api/integrations/slack/callback",
    # HubSpot webhooks: checked by HubSpot's request signature (the app's client secret).
    "/api/integrations/hubspot/webhook",
    # WhatsApp delivery reports from Meta: the verify token once, then each event's signature (the
    # client's Meta App secret).
    "/api/integrations/whatsapp/webhook",
    # Slack buttons, /voicepilot and events: checked by Slack's request signature (the signing secret).
    "/api/integrations/slack/interactive",
    "/api/integrations/slack/commands",
    "/api/integrations/slack/events",
}
# Public path prefixes. Bitrix24 outbound webhooks: checked by the application token the client pasted.
# Incoming webhooks (/api/hooks/<token>): leads from the client's other apps, trusted only with the
# secret token in the URL (app.integrations.webhooks).
PUBLIC_API_PREFIXES = ("/api/integrations/bitrix24/event/", "/api/hooks/")

# The only routes a client login may call (method, path). Each one also checks ownership.
# Anything not listed (usage & credits, creating/deleting clients, managing logins, the workspace
# phone number...) is administrator-only.
_ID = r"[A-Za-z0-9_-]+"
CLIENT_ROUTES: list[tuple[set[str], re.Pattern[str]]] = [
    ({"POST"}, re.compile(r"/api/auth/password")),
    ({"GET"}, re.compile(r"/api/health")),
    ({"GET"}, re.compile(r"/api/catalog")),
    ({"GET"}, re.compile(r"/api/clients")),
    ({"GET"}, re.compile(rf"/api/clients/{_ID}")),
    ({"POST"}, re.compile(rf"/api/clients/{_ID}/agents")),
    ({"POST"}, re.compile(rf"/api/clients/{_ID}/phone-lines")),
    ({"GET", "PUT", "DELETE"}, re.compile(rf"/api/agents/{_ID}")),  # DELETE: drafts only (Create agent wizard)
    ({"POST"}, re.compile(rf"/api/agents/{_ID}/chat")),
    ({"POST", "PATCH"}, re.compile(rf"/api/agents/{_ID}/offer")),
    ({"POST"}, re.compile(rf"/api/agents/{_ID}/phone-call")),
    ({"PUT", "DELETE"}, re.compile(rf"/api/phone-lines/{_ID}")),
    ({"PUT"}, re.compile(rf"/api/phone-lines/{_ID}/inbound-agent")),
    ({"POST"}, re.compile(rf"/api/phone-lines/{_ID}/check")),
    ({"GET"}, re.compile(r"/api/calls")),
    ({"GET"}, re.compile(rf"/api/calls/{_ID}")),
    ({"GET"}, re.compile(r"/api/events")),  # live updates; filtered to the login's client
    ({"POST"}, re.compile(r"/api/translate")),
    # Leads, campaigns and knowledge base (each route checks the record is the client's own).
    ({"GET"}, re.compile(r"/api/leads")),
    ({"POST"}, re.compile(rf"/api/clients/{_ID}/leads(/import)?")),
    ({"GET", "PUT", "DELETE"}, re.compile(rf"/api/leads/{_ID}")),
    ({"POST"}, re.compile(rf"/api/leads/{_ID}/(call|reset)")),
    ({"GET"}, re.compile(r"/api/campaigns")),
    ({"POST"}, re.compile(rf"/api/clients/{_ID}/campaigns(/preview)?")),
    ({"GET"}, re.compile(rf"/api/campaigns/{_ID}")),
    ({"GET"}, re.compile(rf"/api/campaigns/{_ID}/entries")),
    ({"POST"}, re.compile(rf"/api/callbacks/{_ID}/cancel")),  # call-me-back taps on the campaign page
    ({"POST"}, re.compile(rf"/api/campaigns/{_ID}/(pause|resume|cancel)")),
    ({"PUT"}, re.compile(rf"/api/campaigns/{_ID}/whatsapp")),
    ({"GET"}, re.compile(r"/api/knowledge")),
    ({"POST"}, re.compile(rf"/api/clients/{_ID}/knowledge")),
    ({"GET", "PUT", "DELETE"}, re.compile(rf"/api/knowledge/{_ID}")),
    ({"GET"}, re.compile(r"/api/integrations")),
    ({"POST"}, re.compile(r"/api/integrations/(zoho_crm|hubspot|salesforce|google_sheets|google_calendar|calendly|slack)/connect")),
    ({"POST"}, re.compile(r"/api/integrations/hubspot/token")),
    ({"POST"}, re.compile(r"/api/integrations/bitrix24/webhook")),
    ({"PUT", "DELETE"}, re.compile(rf"/api/integrations/{_ID}")),
    ({"GET"}, re.compile(rf"/api/integrations/{_ID}/(options|activity)")),
    ({"POST"}, re.compile(rf"/api/integrations/{_ID}/(sync|test)")),
    # Custom tools and webhooks (Integrations page).
    ({"GET", "POST"}, re.compile(rf"/api/clients/{_ID}/tools")),
    ({"POST"}, re.compile(rf"/api/clients/{_ID}/tools/test")),
    ({"PUT", "DELETE"}, re.compile(rf"/api/tools/{_ID}")),
    ({"GET"}, re.compile(rf"/api/clients/{_ID}/webhooks")),
    ({"POST"}, re.compile(rf"/api/clients/{_ID}/webhooks/(incoming|outgoing)")),
    ({"PUT", "DELETE"}, re.compile(rf"/api/webhooks/(incoming|outgoing)/{_ID}")),
    ({"POST"}, re.compile(rf"/api/webhooks/incoming/{_ID}/rotate")),
    ({"POST"}, re.compile(rf"/api/webhooks/outgoing/{_ID}/(secret|rotate|test)")),
    ({"GET"}, re.compile(rf"/api/webhooks/outgoing/{_ID}/deliveries")),
    ({"POST"}, re.compile(rf"/api/webhook-deliveries/{_ID}/resend")),
    # WhatsApp follow-ups (WhatsApp page).
    ({"GET", "PUT", "DELETE"}, re.compile(rf"/api/clients/{_ID}/whatsapp")),
    ({"GET"}, re.compile(rf"/api/clients/{_ID}/whatsapp/(messages|counts)")),
    ({"POST"}, re.compile(rf"/api/clients/{_ID}/whatsapp/(sync|test)")),
    ({"PUT"}, re.compile(rf"/api/clients/{_ID}/whatsapp/template-params")),
    ({"POST"}, re.compile(rf"/api/whatsapp-messages/{_ID}/resend")),
]


def client_may(method: str, path: str) -> bool:
    return any(method in methods and pattern.fullmatch(path) for methods, pattern in CLIENT_ROUTES)


# ---------------------------------------------------------------- who is signed in


@dataclass(frozen=True)
class Principal:
    role: Literal["admin", "client"]
    email: str
    name: str = ""
    client_id: str = ""  # client logins only
    client_name: str = ""
    login_id: str = ""

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def me_payload(who: Principal) -> dict:
    """What the UI needs to know about the signed-in account."""
    return {
        "email": who.email,
        "role": who.role,
        "name": who.name,
        "client": {"id": who.client_id, "name": who.client_name} if who.client_id else None,
    }


# ---------------------------------------------------------------- passwords (client logins)

_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        expected = _unb64(digest)
        actual = hashlib.scrypt(password.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# Checked against when the email is unknown, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def check_password_or_dummy(password: str, stored: str | None) -> bool:
    return verify_password(password, stored or _DUMMY_HASH) and stored is not None


# ---------------------------------------------------------------- session tokens


def _secret() -> bytes:
    """SESSION_SECRET from the environment, else one generated once and kept in the data dir."""
    if config.SESSION_SECRET:
        return config.SESSION_SECRET.encode()
    path = config.DATA_DIR / ".session_secret"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_urlsafe(48))
        path.chmod(0o600)
    return path.read_text().strip().encode()


# The admin password is part of the key, so changing it signs out every existing session.
SIGNING_KEY = hashlib.sha256(_secret() + b"\0" + config.ADMIN_PASSWORD.encode()).digest()


def _sign(payload: str) -> str:
    mac = hmac.new(SIGNING_KEY, payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def sign_value(value: str) -> str:
    """A short signature for values in public callback URLs (e.g. a call's status webhook)."""
    return _sign(f"value|{value}")[:32]


def make_token(subject: str, epoch: int = 0) -> str:
    expires = int(time.time()) + config.SESSION_TTL_HOURS * 3600
    payload = f"{subject}|{epoch}|{expires}"
    return f"{payload}|{_sign(payload)}"


def admin_subject() -> str:
    return f"admin:{config.ADMIN_EMAIL}"


def client_subject(login: ClientUser) -> str:
    return f"client:{login.id}"


def _read_token(token: str | None) -> tuple[str, int] | None:
    """(subject, epoch), or None if the token is missing, tampered with or expired."""
    if not token or token.count("|") != 3:
        return None  # includes tokens from before roles existed: those sign in again
    subject, epoch, expires, signature = token.split("|")
    if not hmac.compare_digest(signature, _sign(f"{subject}|{epoch}|{expires}")):
        return None
    if not expires.isdigit() or int(expires) < time.time() or not epoch.isdigit():
        return None
    return subject, int(epoch)


def principal_from_token(token: str | None) -> Principal | None:
    read = _read_token(token)
    if read is None:
        return None
    subject, epoch = read
    kind, _, ident = subject.partition(":")
    if kind == "admin":
        if ident.lower() != config.ADMIN_EMAIL.lower():  # admin email changed since login
            return None
        return Principal(role="admin", email=config.ADMIN_EMAIL, name="Administrator")
    if kind == "client":
        with Session(engine) as db:
            login = db.get(ClientUser, ident)
            if login is None or not login.active or login.session_epoch != epoch:
                return None
            client = db.get(Client, login.client_id)
            if client is None:
                return None
            return Principal(
                role="client",
                email=login.email,
                name=login.name or client.name,
                client_id=client.id,
                client_name=client.name,
                login_id=login.id,
            )
    return None


def current_principal(request: Request) -> Principal | None:
    """The signed-in account. Resolved once by AuthMiddleware for protected /api routes."""
    who = getattr(request.state, "principal", None)
    return who if who is not None else principal_from_token(request.cookies.get(COOKIE_NAME))


def principal(request: Request) -> Principal:
    """FastAPI dependency: the signed-in account, or 401."""
    who = current_principal(request)
    if who is None:
        raise HTTPException(401, "Not signed in")
    return who


def require_admin(request: Request) -> Principal:
    """FastAPI dependency for administrator-only routes (the middleware already blocks clients)."""
    who = principal(request)
    if not who.is_admin:
        raise HTTPException(403, "Only the administrator can do that.")
    return who


class AuthMiddleware:
    """Plain ASGI middleware (not BaseHTTPMiddleware), so it never wraps the response stream:
    a browser call runs as a background task of its /offer request for the whole call."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "http":
            path = scope["path"]
            if path.startswith("/api/") and path not in PUBLIC_API_PATHS and not path.startswith(PUBLIC_API_PREFIXES) and scope["method"] != "OPTIONS":
                who = principal_from_token(Request(scope).cookies.get(COOKIE_NAME))
                if who is None:
                    await JSONResponse({"detail": "Not signed in"}, status_code=401)(scope, receive, send)
                    return
                if not who.is_admin and not client_may(scope["method"], path):
                    await JSONResponse({"detail": "Your account doesn't have access to this. Ask your administrator."}, status_code=403)(
                        scope, receive, send
                    )
                    return
                scope.setdefault("state", {})["principal"] = who
        await self.app(scope, receive, send)
