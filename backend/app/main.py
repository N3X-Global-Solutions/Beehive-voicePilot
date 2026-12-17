"""Voice Agent Studio API: FastAPI app wiring. Routes live in app/api/, one module per area."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from loguru import logger
from pydantic import ValidationError

import asyncio

from app.api import auth, calls, campaigns, events, client_logins, clients, custom_integrations, integrations, knowledge, leads, live, meta, phone_lines, testing, usage, whatsapp
from app.core.accounts import seed_client_logins
from app.core import config
from app.core import events as live_events
from app.core.db import init_db
from app.core.security import AuthMiddleware
from app.integrations.custom_tools import migrate_agent_tools
from app.integrations.sync import run_forever as run_integrations
from app.integrations.webhooks import run_forever as run_webhooks
from app.integrations.whatsapp import run_forever as run_whatsapp
from app.outreach.campaigns import run_forever as run_campaigns

FRONTEND_DIST = config.BACKEND_DIR.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    live_events.bind(asyncio.get_running_loop())  # live page updates are delivered on this loop
    live_events.end_streams_on_exit()
    seed_client_logins()  # once: a portal login for every client created before logins existed
    migrate_agent_tools()  # once: tools from agents' configs move to Integrations → Custom tools
    from app.providers import catalog

    ready = [info["name"] for p, info in catalog.providers().items() if catalog.configured(p)]
    if ready:
        logger.info(f"Voice AI providers with keys: {', '.join(ready)}")
    else:
        logger.warning("No voice AI provider key is set (SARVAM_API_KEY / NAVANA_API_KEY / GNANI_API_KEY): calls will fail")
    runners = [
        asyncio.create_task(run_campaigns()),  # campaigns + marking unanswered dials
        asyncio.create_task(run_integrations()),  # CRM / sheet imports + write-backs
        asyncio.create_task(run_webhooks()),  # outgoing webhook events, with retries
        asyncio.create_task(run_whatsapp()),  # WhatsApp follow-ups after campaign calls
    ]
    yield
    for runner in runners:
        runner.cancel()
    await live.webrtc_handler.close()


app = FastAPI(title="Voice Agent Studio", lifespan=lifespan)
app.add_middleware(AuthMiddleware)  # every /api route needs a session unless listed as public
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for module in (auth, meta, clients, client_logins, phone_lines, testing, live, calls, events, usage, leads, campaigns, knowledge, integrations, custom_integrations, whatsapp):
    app.include_router(module.router)


@app.exception_handler(ValidationError)
async def validation_error(_: Request, exc: ValidationError):
    return Response(status_code=422, content=exc.json(), media_type="application/json")


# ---------------------------------------------------------------- frontend (production build)

if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        file = FRONTEND_DIST / path
        if path and file.is_file() and Path(file).resolve().is_relative_to(FRONTEND_DIST.resolve()):
            return FileResponse(file)
        return FileResponse(FRONTEND_DIST / "index.html")
