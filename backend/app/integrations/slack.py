"""Slack: a client adds VoicePilot to its Slack workspace, and its team follows calls there.

What gets posted (each one optional, in the Slack settings):
- a summary of every answered phone call: who, outcome, summary, captured details, call-back time,
  with buttons to call back, mark do not call, or open the call in VoicePilot; the transcript can
  follow in the thread. Calls can be filtered by outcome, direction and agent, and each outcome can
  go to its own channel (e.g. interested leads to #hot-leads).
- hot leads (outcomes the client picks): @mentions of people, user groups, @here or @channel, and a
  direct message to chosen people;
- calls that weren't answered: never, only when a campaign gives up on a lead, or every try;
- campaign updates (started, paused with the reason, finished with the numbers);
- alerts when another integration stops working (a CRM needs reconnecting, write-backs failing);
- a daily summary at a time the client picks (India time).

From Slack:
- the buttons on a call summary (POST /api/integrations/slack/interactive);
- /voicepilot help | stats [today|week|month] | lead <phone or name> | campaigns | call <phone> [name]
  (POST /api/integrations/slack/commands). Starting calls from Slack is off until the client turns it
  on and picks the agent and number;
- app removed from the workspace / token revoked (POST /api/integrations/slack/events).
All three are signed by Slack with the app's signing secret (valid_signature).

Posts are queued as SyncJobs (kinds call, missed, campaign, alert, digest) and sent by the
integrations job within about 20 seconds, retried when Slack is busy. A job's progress remembers what
was already posted, so a retry never posts the summary twice. Browser and chat tests never post.
"""

import asyncio
import hashlib
import hmac
import re
import time
from datetime import UTC, datetime, timedelta

import httpx
from loguru import logger
from sqlalchemy import func
from sqlmodel import Session, select

from app.agents.models import AgentConfig
from app.core import config
from app.core.db import (
    Agent,
    CallbackRequest,
    CallSession,
    Campaign,
    CampaignEntry,
    Integration,
    Lead,
    PhoneLine,
    SyncJob,
    engine,
)
from app.integrations.google import IST
from app.integrations.oauth import SLACK_API, ReconnectNeeded, access_token
from app.outreach.leads import (
    OUTCOMES,
    aware,
    display_name,
    find_lead,
    mark_calling,
    normalize_phone,
    now,
)

PHONE_CHANNELS = ("twilio", "exotel", "plivo")  # browser and chat tests are never posted
UNANSWERED = ("never", "final", "every")
DIRECTIONS = ("inbound", "outbound")
SPECIAL_MENTIONS = ("here", "channel")
USER_ID = re.compile(r"^[UW][A-Z0-9]{1,20}$")
GROUP_ID = re.compile(r"^S[A-Z0-9]{1,20}$")
TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
ALERT_QUIET_HOURS = 6  # one alert per broken integration per this many hours
MAX_TRANSCRIPT_PARTS = 8
PART_CHARS = 3500

OUTCOME_LABEL = {
    "interested": "Interested",
    "callback": "Call back",
    "not_interested": "Not interested",
    "no_decision": "No decision",
    "wrong_number": "Wrong number",
    "do_not_call": "Do not call",
    "voicemail": "Voicemail",
}
OUTCOME_EMOJI = {
    "interested": ":fire:",
    "callback": ":calendar:",
    "not_interested": ":wave:",
    "no_decision": ":speech_balloon:",
    "wrong_number": ":grey_question:",
    "do_not_call": ":no_entry_sign:",
}

DEFAULTS: dict = {
    "channel": "",  # where everything goes unless routed elsewhere
    "channel_name": "",
    "post_answered": True,
    "outcomes": list(OUTCOMES),  # answered calls with these outcomes are posted
    "post_unanswered": "final",  # never | final (campaign gave up, or a manual call) | every
    "directions": list(DIRECTIONS),
    "agent_ids": [],  # [] = every agent
    "routes": {},  # outcome (or "missed") -> channel id, instead of the main channel
    "hot_outcomes": ["interested", "callback"],
    "mentions": [],  # user ids, user group ids, "here", "channel": mentioned on hot leads
    "dm_users": [],  # people messaged directly about hot leads
    "show_fields": True,
    "transcript": False,  # the transcript in the summary's thread
    "buttons": True,
    "mask_phone": False,
    "campaign_updates": True,
    "alerts": True,
    "alerts_channel": "",  # "" = the main channel
    "digest": False,
    "digest_time": "19:00",  # India time
    "digest_channel": "",  # "" = the main channel
    "slash_calls": False,  # /voicepilot call and "Call back" from a lead lookup
    "call_agent_id": "",
    "call_line_id": "",
}

# Slack errors that retrying won't fix, with what to tell the client.
REFUSED = {
    "channel_not_found": "The Slack channel wasn't found. If it's private, invite VoicePilot to it (type /invite @VoicePilot in the channel), or choose another channel in Settings.",
    "not_in_channel": "VoicePilot isn't in that Slack channel. Type /invite @VoicePilot in the channel, or choose another one in Settings.",
    "is_archived": "That Slack channel is archived. Choose another channel in Settings.",
    "restricted_action": "Your Slack workspace doesn't let apps post in that channel. Choose another channel, or ask your Slack admin.",
    "missing_scope": "Slack didn't give VoicePilot a permission it needs. Connect Slack again and allow everything it asks for.",
    "user_not_found": "A person chosen in the Slack settings is no longer in the workspace. Check the people in Settings.",
    "cannot_dm_bot": "VoicePilot can't message a bot. Check the people in Settings.",
    "msg_too_long": "The message was too long for Slack.",
    "invalid_blocks": "Slack refused the message's layout.",
    "no_text": "Slack refused an empty message.",
}
CHANNEL_PROBLEMS = ("channel_not_found", "not_in_channel", "is_archived", "restricted_action")
GONE = ("invalid_auth", "not_authed", "account_inactive", "token_revoked", "no_permission", "team_access_not_granted", "app_uninstalled")


class SlackError(Exception):
    """Slack refused or is unreachable; worth retrying."""


class SlackRefused(LookupError):
    """Slack refused for a reason retrying won't fix (LookupError: the job fails at once)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- the Slack API


async def api(db: Session, integration: Integration, method: str, payload: dict | None = None, *, read: bool = False) -> dict:
    """One Slack Web API call with the workspace's bot token. read=True sends a GET with query
    parameters (list methods); otherwise a JSON POST."""
    for attempt in range(2):
        token = await access_token(db, integration, force=attempt == 1)
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(timeout=20) as http:
            if read:
                resp = await http.get(f"{SLACK_API}/{method}", params=payload or {}, headers=headers)
            else:
                resp = await http.post(f"{SLACK_API}/{method}", json=payload or {}, headers={**headers, "Content-Type": "application/json; charset=utf-8"})
        if resp.status_code == 429:
            raise SlackError(f"Slack asked VoicePilot to slow down; trying again in {resp.headers.get('Retry-After', 'a few')} seconds.")
        if resp.status_code >= 500:
            raise SlackError(f"Slack is having trouble ({resp.status_code}). Trying again shortly.")
        data = resp.json() if resp.content else {}
        if data.get("ok"):
            return data
        code = str(data.get("error") or resp.status_code)
        if code == "token_expired" and attempt == 0:
            continue  # rotated token: refresh it and try once more
        if code in GONE or code == "token_expired":
            raise ReconnectNeeded("VoicePilot was removed from your Slack workspace, or its access was revoked. Connect Slack again.")
        if code == "ratelimited":
            raise SlackError("Slack asked VoicePilot to slow down; trying again shortly.")
        if code in REFUSED:
            needed = data.get("needed")
            raise SlackRefused(code, REFUSED[code] + (f" (needs {needed})" if code == "missing_scope" and needed else ""))
        raise SlackError(f"Slack refused ({code}).")
    raise SlackError("Slack refused the request.")


async def _pages(db: Session, integration: Integration, method: str, key: str, params: dict, max_pages: int) -> list[dict]:
    items: list[dict] = []
    cursor = ""
    for _ in range(max_pages):
        data = await api(db, integration, method, {**params, **({"cursor": cursor} if cursor else {})}, read=True)
        items.extend(data.get(key) or [])
        cursor = (data.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    return items


async def channels(db: Session, integration: Integration) -> list[dict]:
    """Public channels, and the private ones VoicePilot was invited to."""
    raw = await _pages(db, integration, "conversations.list", "channels", {"types": "public_channel,private_channel", "exclude_archived": "true", "limit": 1000}, 10)
    out = [{"id": c["id"], "name": c.get("name") or c["id"], "private": bool(c.get("is_private")), "member": bool(c.get("is_member"))} for c in raw if not c.get("is_archived")]
    return sorted(out, key=lambda c: c["name"])


async def people(db: Session, integration: Integration) -> list[dict]:
    raw = await _pages(db, integration, "users.list", "members", {"limit": 200}, 15)
    out = []
    for u in raw:
        if u.get("deleted") or u.get("is_bot") or u.get("id") == "USLACKBOT" or u.get("is_app_user"):
            continue
        profile = u.get("profile") or {}
        name = profile.get("real_name") or profile.get("display_name") or u.get("real_name") or u.get("name") or u["id"]
        out.append({"id": u["id"], "name": name, "handle": profile.get("display_name") or u.get("name") or ""})
    return sorted(out, key=lambda p: p["name"].lower())


async def user_groups(db: Session, integration: Integration) -> list[dict]:
    data = await api(db, integration, "usergroups.list", {"include_disabled": "false"}, read=True)
    return sorted(({"id": g["id"], "name": g.get("name") or g["id"], "handle": g.get("handle") or ""} for g in data.get("usergroups") or []), key=lambda g: g["name"].lower())


async def options(db: Session, integration: Integration) -> dict:
    """What the Slack settings screen offers. Lookups Slack refuses (e.g. user groups on a free
    workspace) are listed in `problems` instead of failing the whole screen."""
    problems: list[str] = []
    found = {"channels": await channels(db, integration), "people": [], "groups": []}
    for key, fn, what in (("people", people, "people"), ("groups", user_groups, "user groups")):
        try:
            found[key] = await fn(db, integration)
        except (SlackError, SlackRefused) as e:
            logger.info(f"Slack {what} lookup failed: {e}")
            problems.append(what)
    return {**found, "problems": problems, "team_url": (integration.settings or {}).get("team_url", "")}


async def join(db: Session, integration: Integration, channel: str) -> None:
    """Join a public channel, so VoicePilot shows as a member there (best effort)."""
    try:
        await api(db, integration, "conversations.join", {"channel": channel})
    except (SlackError, SlackRefused) as e:
        logger.info(f"Slack couldn't join {channel}: {e}")


async def post(db: Session, integration: Integration, channel: str, text: str, blocks: list | None = None, thread_ts: str = "") -> dict:
    payload: dict = {"channel": channel, "text": text[:3900], "unfurl_links": False, "unfurl_media": False}
    if blocks:
        payload["blocks"] = blocks[:50]
    if thread_ts:
        payload["thread_ts"] = thread_ts
    return await api(db, integration, "chat.postMessage", payload)


async def permalink(db: Session, integration: Integration, channel: str, ts: str) -> str:
    try:
        return (await api(db, integration, "chat.getPermalink", {"channel": channel, "message_ts": ts}, read=True)).get("permalink", "")
    except (SlackError, SlackRefused):
        return ""


# ---------------------------------------------------------------- formatting


def esc(text: object) -> str:
    """Text for Slack mrkdwn: & < > would otherwise be read as links and mentions."""
    return str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def show_phone(phone: str, mask: bool) -> str:
    if not phone or not mask or len(phone) < 8:
        return phone or "–"
    return phone[:-7] + "•" * 4 + phone[-3:]


def _duration(secs: float) -> str:
    secs = round(secs or 0)
    return f"{secs // 60}m {secs % 60:02d}s" if secs >= 60 else f"{secs}s"


def _when(stamp: datetime | None) -> str:
    stamp = aware(stamp) or now()
    return stamp.astimezone(IST).strftime("%d %b, %I:%M %p IST").lstrip("0")


def app_link(path: str) -> str:
    base = config.OAUTH_REDIRECT_BASE or config.PUBLIC_BASE_URL
    return f"{base}/#/{path}" if base.startswith(("https://", "http://")) else ""


def mention(item: str) -> str:
    if item in SPECIAL_MENTIONS:
        return f"<!{item}>"
    if GROUP_ID.match(item):
        return f"<!subteam^{item}>"
    return f"<@{item}>"


def _section(text: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": _cut(text, 2990)}}


def _fields(pairs: list[tuple[str, str]]) -> dict:
    return {"type": "section", "fields": [{"type": "mrkdwn", "text": _cut(f"*{k}*\n{v}", 1990)} for k, v in pairs[:10]]}


def _context(text: str) -> dict:
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": _cut(text, 2990)}]}


def _button(text: str, action_id: str, value: str = "", *, url: str = "", style: str = "", confirm: dict | None = None) -> dict:
    b: dict = {"type": "button", "text": {"type": "plain_text", "text": text, "emoji": True}, "action_id": action_id}
    if value:
        b["value"] = value
    if url:
        b["url"] = url
    if style:
        b["style"] = style
    if confirm:
        b["confirm"] = confirm
    return b


def _call_buttons(settings: dict, call: CallSession | None, lead: Lead | None) -> list[dict]:
    buttons: list[dict] = []
    if settings.get("buttons", True) and lead is not None and not lead.do_not_call:
        if call is not None and call.channel in PHONE_CHANNELS:
            buttons.append(_button(":telephone_receiver: Call back now", "vp_call_back", call.id, style="primary"))
        buttons.append(
            _button(
                ":no_entry_sign: Do not call",
                "vp_dnc",
                lead.id,
                confirm={
                    "title": {"type": "plain_text", "text": "Stop calling this person?"},
                    "text": {"type": "mrkdwn", "text": f"VoicePilot won't call *{esc(display_name(lead))}* again. You can undo this on the lead in VoicePilot."},
                    "confirm": {"type": "plain_text", "text": "Do not call"},
                    "deny": {"type": "plain_text", "text": "Cancel"},
                    "style": "danger",
                },
            )
        )
    link = app_link(f"calls/{call.id}") if call is not None else ""
    if link:
        buttons.append(_button("Open in VoicePilot", "vp_open", url=link))
    return buttons


def call_message(settings: dict, call: CallSession, lead: Lead | None, agent_name: str, campaign_name: str, mentions: list[str]) -> tuple[str, list[dict]]:
    """The summary of an answered call: (notification text, blocks)."""
    analysis = call.analysis or {}
    outcome = analysis.get("outcome") or ""
    who = display_name(lead) if lead else (call.phone_number or "Unknown caller")
    label = OUTCOME_LABEL.get(outcome, "Call answered")
    emoji = OUTCOME_EMOJI.get(outcome, ":telephone_receiver:")
    direction = "Inbound call from" if call.direction == "inbound" else "Outbound call to"
    tags = " ".join(mention(m) for m in mentions)
    head = f"{emoji} *{label}* · {direction} *{esc(who)}*"
    blocks: list[dict] = [_section(f"{tags}\n{head}" if tags else head)]
    pairs = [("Phone", esc(show_phone(call.phone_number, settings.get("mask_phone", False)))), ("Agent", esc(agent_name or "–")), ("Duration", _duration(call.duration_secs))]
    if campaign_name:
        pairs.append(("Campaign", esc(campaign_name)))
    if analysis.get("callback_time"):
        pairs.append(("Call back", esc(analysis["callback_time"])))
    if lead is not None and lead.email:
        pairs.append(("Email", esc(lead.email)))
    blocks.append(_fields(pairs))
    if analysis.get("summary"):
        blocks.append(_section(f"*Summary*\n{esc(analysis['summary'])}"))
    elif analysis.get("error"):
        blocks.append(_context(":warning: The call summary couldn't be generated. The transcript is in VoicePilot."))
    captured = analysis.get("fields") or {}
    if settings.get("show_fields", True) and captured:
        lines = "\n".join(f"• *{esc(k.replace('_', ' '))}:* {esc(v)}" for k, v in list(captured.items())[:15])
        blocks.append(_section(f"*Captured*\n{lines}"))
    attempts = f" · Attempt {lead.attempts}" if lead is not None and lead.attempts > 1 else ""
    blocks.append(_context(f"VoicePilot · {_when(call.ended_at or call.started_at)}{attempts}"))
    if buttons := _call_buttons(settings, call, lead):
        blocks.append({"type": "actions", "block_id": f"vp_call_{call.id}", "elements": buttons})
    text = f"{tags + ' ' if tags else ''}{label}: {who} ({agent_name or 'VoicePilot'})"
    return text, blocks


def missed_message(settings: dict, call: CallSession, lead: Lead | None, agent_name: str, campaign_name: str, final: bool) -> tuple[str, list[dict]]:
    who = display_name(lead) if lead else (call.phone_number or "Unknown")
    reason = {"busy": "The line was busy", "failed": "The call couldn't be connected", "completed": "Answered, but nobody spoke"}.get(call.status, "Not answered")
    if final and campaign_name and lead is not None:
        title = f":mobile_phone_off: *Never answered* · {esc(who)} didn't pick up after {lead.attempts} tr{'y' if lead.attempts == 1 else 'ies'}"
    else:
        title = f":mobile_phone_off: *{reason}* · {esc(who)}"
    pairs = [("Phone", esc(show_phone(call.phone_number, settings.get("mask_phone", False)))), ("Agent", esc(agent_name or "–"))]
    if campaign_name:
        pairs.append(("Campaign", esc(campaign_name)))
    blocks = [_section(title), _fields(pairs), _context(f"VoicePilot · {_when(call.ended_at or call.started_at)}")]
    if buttons := _call_buttons(settings, call, lead):
        blocks.append({"type": "actions", "block_id": f"vp_missed_{call.id}", "elements": buttons})
    return f"Not answered: {who}", blocks


def transcript_parts(call: CallSession) -> list[str]:
    lines = []
    for turn in call.transcript or []:
        role = turn.get("role")
        text = str(turn.get("text", "")).strip()
        if role in ("user", "agent") and text:
            lines.append(f"*{'Caller' if role == 'user' else 'Agent'}:* {esc(text)}")
    parts: list[str] = []
    current = ""
    for line in lines:
        line = _cut(line, PART_CHARS)
        if current and len(current) + len(line) + 1 > PART_CHARS:
            parts.append(current)
            current = ""
        current = f"{current}\n{line}" if current else line
    if current:
        parts.append(current)
    if len(parts) > MAX_TRANSCRIPT_PARTS:
        parts = parts[:MAX_TRANSCRIPT_PARTS]
        parts[-1] += "\n_…the rest is in VoicePilot._"
    return parts


def campaign_message(db: Session, campaign: Campaign, event: str, reason: str) -> tuple[str, list[dict]]:
    rows = db.exec(select(CampaignEntry.status, func.count()).where(CampaignEntry.campaign_id == campaign.id).group_by(CampaignEntry.status)).all()
    by_status = {s: c for s, c in rows}
    outcomes = db.exec(select(CampaignEntry.outcome, func.count()).where(CampaignEntry.campaign_id == campaign.id, CampaignEntry.outcome != "").group_by(CampaignEntry.outcome)).all()
    name = esc(campaign.name)
    if event == "started":
        title = f":rocket: *Campaign started* · {name}"
        detail = f"{campaign.total} lead{'s' if campaign.total != 1 else ''} to call" + (" · always on: new leads are added as they arrive" if campaign.always_on else "")
    elif event == "paused":
        title = f":double_vertical_bar: *Campaign paused* · {name}"
        detail = esc(reason) or "Paused."
    else:
        title = f":checkered_flag: *Campaign finished* · {name}"
        detail = ""
    blocks = [_section(title)]
    if detail:
        blocks.append(_section(detail))
    if event != "started":
        answered = by_status.get("done", 0)
        pairs = [("Answered", str(answered)), ("Never answered", str(by_status.get("unreachable", 0))), ("Still to call", str(by_status.get("queued", 0) + by_status.get("retry", 0)))]
        pairs += [(OUTCOME_LABEL.get(o, o), str(c)) for o, c in sorted(outcomes, key=lambda x: -x[1])][:7]
        blocks.append(_fields(pairs))
    if link := app_link(f"campaigns/{campaign.id}"):
        blocks.append({"type": "actions", "elements": [_button("Open campaign", "vp_open", url=link)]})
    plain = {"started": "Campaign started", "paused": "Campaign paused", "completed": "Campaign finished"}.get(event, "Campaign")
    return f"{plain}: {campaign.name}", blocks


# ---------------------------------------------------------------- numbers


def _db_time(when: datetime) -> datetime:
    """Times are stored in UTC: compare in UTC, not in India time."""
    return when.astimezone(UTC)


def _ist_day_start(day: datetime) -> datetime:
    local = day.astimezone(IST)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def period(name: str) -> tuple[datetime, datetime, str]:
    stamp = now()
    today = _ist_day_start(stamp)
    if name == "week":
        return today - timedelta(days=6), stamp, "the last 7 days"
    if name == "month":
        return today - timedelta(days=29), stamp, "the last 30 days"
    if name == "yesterday":
        return today - timedelta(days=1), today, "yesterday"
    return today, stamp, "today"


def stats(db: Session, client_id: str, since: datetime, until: datetime) -> dict:
    agent_ids = [a.id for a in db.exec(select(Agent).where(Agent.client_id == client_id)).all()]
    if not agent_ids:
        return {"calls": 0, "answered": 0, "minutes": 0, "outcomes": {}, "hot": [], "inbound": 0, "outbound": 0}
    calls = db.exec(
        select(CallSession).where(
            CallSession.agent_id.in_(agent_ids),
            CallSession.channel.in_(PHONE_CHANNELS),
            CallSession.started_at >= _db_time(since),
            CallSession.started_at < _db_time(until),
            CallSession.status.notin_(("dialing", "active")),
        ).limit(5000)
    ).all()
    outcomes: dict[str, int] = {}
    hot: list[str] = []
    answered = 0
    secs = 0.0
    for c in calls:
        # A voicemail (no_answer) may have agent turns, but nobody was reached.
        if c.status != "no_answer" and (c.turns > 0 or (c.status == "completed" and c.duration_secs > 0 and (c.analysis or {}).get("outcome"))):
            answered += 1
            secs += c.duration_secs or 0
        outcome = (c.analysis or {}).get("outcome")
        if outcome:
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
            if outcome == "interested" and c.lead_id and c.lead_id not in hot:
                hot.append(c.lead_id)
    names = []
    for lead_id in hot[:5]:
        lead = db.get(Lead, lead_id)
        if lead is not None:
            names.append(display_name(lead))
    return {
        "calls": len(calls),
        "answered": answered,
        "minutes": round(secs / 60),
        "outcomes": outcomes,
        "hot": names,
        "hot_total": len(hot),
        "inbound": sum(1 for c in calls if c.direction == "inbound"),
        "outbound": sum(1 for c in calls if c.direction == "outbound"),
    }


def stats_blocks(s: dict, label: str, title: str) -> list[dict]:
    rate = f" ({round(100 * s['answered'] / s['calls'])}%)" if s["calls"] else ""
    blocks = [
        _section(f"*{title}*"),
        _fields(
            [
                ("Calls", f"{s['calls']} ({s['outbound']} out · {s['inbound']} in)"),
                ("Answered", f"{s['answered']}{rate}"),
                ("Talk time", f"{s['minutes']} min"),
                ("Interested", str(s["outcomes"].get("interested", 0))),
            ]
        ),
    ]
    if s["outcomes"]:
        line = " · ".join(f"{OUTCOME_LABEL.get(o, o)} {c}" for o, c in sorted(s["outcomes"].items(), key=lambda x: -x[1]))
        blocks.append(_context(f"Outcomes {label}: {line}"))
    if s["hot"]:
        more = s.get("hot_total", len(s["hot"])) - len(s["hot"])
        blocks.append(_section(":fire: *Interested:* " + ", ".join(esc(n) for n in s["hot"]) + (f" and {more} more" if more > 0 else "")))
    if not s["calls"]:
        blocks.append(_context(f"No phone calls {label}."))
    return blocks


# ---------------------------------------------------------------- queueing (called from calls, campaigns, sync)


def connection(db: Session, client_id: str) -> Integration | None:
    """The client's Slack connection, if it's working and has a channel to post to."""
    integration = db.exec(select(Integration).where(Integration.client_id == client_id, Integration.provider == "slack", Integration.status == "connected")).first()
    if integration is None or not (integration.settings or {}).get("channel"):
        return None
    return integration


def _queued(db: Session, integration: Integration, call_id: str, kind: str) -> bool:
    return db.exec(select(SyncJob.id).where(SyncJob.integration_id == integration.id, SyncJob.call_id == call_id, SyncJob.kind == kind)).first() is not None


def _client_of(db: Session, call: CallSession) -> tuple[str, Agent | None]:
    agent = db.get(Agent, call.agent_id)
    return (agent.client_id if agent else ""), agent


def _call_wanted(settings: dict, call: CallSession) -> bool:
    if call.channel not in PHONE_CHANNELS:
        return False
    if call.direction not in settings.get("directions", DIRECTIONS):
        return False
    agents = settings.get("agent_ids") or []
    return not agents or call.agent_id in agents


def notify_call(db: Session, call: CallSession) -> None:
    """An answered call was analysed (or its analysis failed): queue its summary. Caller commits."""
    try:
        client_id, _ = _client_of(db, call)
        integration = connection(db, client_id) if client_id else None
        if integration is None:
            return
        s = integration.settings
        outcome = (call.analysis or {}).get("outcome") or ""
        if not s.get("post_answered", True) or not _call_wanted(s, call) or (outcome and outcome not in s.get("outcomes", OUTCOMES)):
            return
        if not _queued(db, integration, call.id, "call"):
            db.add(SyncJob(client_id=client_id, integration_id=integration.id, lead_id=call.lead_id, call_id=call.id, kind="call"))
    except Exception as e:  # never let Slack break a call
        logger.warning(f"Couldn't queue the Slack summary for call {call.id}: {e}")


def notify_missed(db: Session, call: CallSession, final: bool) -> None:
    """A call wasn't answered. final: no more tries (the campaign gave up, or a manual call). Caller commits."""
    try:
        client_id, _ = _client_of(db, call)
        integration = connection(db, client_id) if client_id else None
        if integration is None:
            return
        s = integration.settings
        mode = s.get("post_unanswered", "final")
        if mode == "never" or (mode == "final" and not final) or not _call_wanted(s, call):
            return
        if not _queued(db, integration, call.id, "missed"):
            db.add(SyncJob(client_id=client_id, integration_id=integration.id, lead_id=call.lead_id, call_id=call.id, kind="missed", progress={"final": final}))
    except Exception as e:
        logger.warning(f"Couldn't queue the Slack missed-call note for call {call.id}: {e}")


def notify_callback(db: Session, request: CallbackRequest) -> None:
    """A lead tapped a call-me-back button on WhatsApp, but VoicePilot didn't call them (do not call,
    or a late tap): a person should decide. Caller commits."""
    try:
        integration = connection(db, request.client_id)
        if integration is None:
            return
        db.add(SyncJob(client_id=request.client_id, integration_id=integration.id, lead_id=request.lead_id, kind="callback", progress={"ref": request.id}))
    except Exception as e:
        logger.warning(f"Couldn't queue the Slack note for callback request {request.id}: {e}")


def callback_message(settings: dict, request: CallbackRequest, lead: Lead | None, campaign_name: str) -> tuple[str, list[dict]]:
    who = display_name(lead) if lead else "A lead"
    title = f":raising_hand: *{esc(who)} tapped “{esc(request.button)}” on WhatsApp* · not called back automatically"
    pairs = [("Phone", esc(show_phone(lead.phone if lead else "", settings.get("mask_phone", False)))), ("Tapped", _when(request.tapped_at))]
    if campaign_name:
        pairs.append(("Campaign", esc(campaign_name)))
    blocks = [_section(title), _fields(pairs), _section(esc(request.detail))]
    buttons = []
    if lead is not None and not lead.do_not_call and lead.status not in ("queued", "calling"):
        buttons.append(_button(":telephone_receiver: Call now", "vp_call_lead", lead.id, style="primary"))
    if link := app_link(f"campaigns/{request.campaign_id}"):
        buttons.append(_button("Open in VoicePilot", "vp_open", url=link))
    if buttons:
        blocks.append({"type": "actions", "elements": buttons})
    return f"{who} tapped “{request.button}” on WhatsApp: not called back automatically", blocks


def notify_campaign(db: Session, campaign: Campaign, event: str, reason: str = "") -> None:
    """A campaign started, paused or finished. Caller commits."""
    try:
        integration = connection(db, campaign.client_id)
        if integration is None or not integration.settings.get("campaign_updates", True):
            return
        db.add(SyncJob(client_id=campaign.client_id, integration_id=integration.id, kind="campaign", progress={"ref": campaign.id, "event": event, "reason": reason[:500]}))
    except Exception as e:
        logger.warning(f"Couldn't queue the Slack campaign update for {campaign.id}: {e}")


def notify_alert(db: Session, client_id: str, about: Integration, message: str) -> None:
    """Another integration stopped working (needs reconnecting, or write-backs keep failing). At most
    one alert per integration every ALERT_QUIET_HOURS. Caller commits."""
    try:
        if about.provider == "slack":
            return
        integration = connection(db, client_id)
        if integration is None or not integration.settings.get("alerts", True):
            return
        since = now() - timedelta(hours=ALERT_QUIET_HOURS)
        recent = db.exec(select(SyncJob).where(SyncJob.integration_id == integration.id, SyncJob.kind == "alert", SyncJob.created_at >= _db_time(since))).all()
        if any((j.progress or {}).get("ref") == about.id for j in recent):
            return
        db.add(SyncJob(client_id=client_id, integration_id=integration.id, kind="alert", progress={"ref": about.id, "provider": about.provider, "text": message[:500]}))
    except Exception as e:
        logger.warning(f"Couldn't queue a Slack alert: {e}")


def queue_digests(db: Session) -> None:
    """Queue today's summary for each workspace whose summary time has come (once a day)."""
    local = now().astimezone(IST)
    today = local.date().isoformat()
    hhmm = local.strftime("%H:%M")
    for integration in db.exec(select(Integration).where(Integration.provider == "slack", Integration.status == "connected")).all():
        s = integration.settings or {}
        if not s.get("digest") or not s.get("channel") or s.get("digest_last") == today or hhmm < s.get("digest_time", "19:00"):
            continue
        integration.settings = {**s, "digest_last": today}
        db.add(integration)
        db.add(SyncJob(client_id=integration.client_id, integration_id=integration.id, kind="digest", progress={"day": today}))
    db.commit()


# ---------------------------------------------------------------- sending (the integrations job)


def _route(settings: dict, key: str) -> str:
    return (settings.get("routes") or {}).get(key) or settings.get("channel", "")


def _names(db: Session, call: CallSession) -> tuple[str, str]:
    agent = db.get(Agent, call.agent_id)
    campaign = db.get(Campaign, call.campaign_id) if call.campaign_id else None
    return (agent.name if agent else ""), (campaign.name if campaign else "")


async def _channel_problem(db: Session, integration: Integration, e: SlackRefused) -> None:
    if e.code in CHANNEL_PROBLEMS:
        integration.last_error = str(e)[:500]
        db.add(integration)
        db.commit()


async def _send_call(db: Session, integration: Integration, job: SyncJob, progress: dict) -> str:
    s = integration.settings or {}
    call = db.get(CallSession, job.call_id)
    if call is None:
        raise LookupError("The call was deleted.")
    lead = db.get(Lead, call.lead_id) if call.lead_id else None
    agent_name, campaign_name = _names(db, call)
    outcome = (call.analysis or {}).get("outcome") or ""
    hot = outcome in s.get("hot_outcomes", [])
    channel = _route(s, outcome) if outcome else s.get("channel", "")
    if not progress.get("ts"):
        text, blocks = call_message(s, call, lead, agent_name, campaign_name, s.get("mentions", []) if hot else [])
        sent = await post(db, integration, channel, text, blocks)
        progress.update(ts=sent["ts"], channel=sent.get("channel", channel))
    done = [f"Posted to #{s.get('channel_name') or 'channel'}" if channel == s.get("channel") else "Posted"]
    if s.get("transcript") and not progress.get("transcript"):
        parts = transcript_parts(call)
        for i in range(progress.get("parts", 0), len(parts)):
            await post(db, integration, progress["channel"], parts[i][:200], [_section(parts[i])], thread_ts=progress["ts"])
            progress["parts"] = i + 1
        progress["transcript"] = True
    if s.get("transcript"):
        done.append("transcript in thread")
    if hot and s.get("dm_users"):
        link = await permalink(db, integration, progress["channel"], progress["ts"]) if not progress.get("link") else progress["link"]
        progress["link"] = link
        text, blocks = call_message(s, call, lead, agent_name, campaign_name, [])
        if link:
            blocks.insert(1, _context(f"<{link}|See it in the channel>"))
        sent_to = set(progress.get("dms", []))
        for user in s["dm_users"]:
            if user in sent_to:
                continue
            im = await api(db, integration, "conversations.open", {"users": user})
            await post(db, integration, im["channel"]["id"], text, blocks)
            sent_to.add(user)
            progress["dms"] = sorted(sent_to)
        done.append(f"{len(sent_to)} direct message{'s' if len(sent_to) != 1 else ''}")
    who = display_name(lead) if lead else call.phone_number
    return f"{OUTCOME_LABEL.get(outcome, 'Call')}: {who}. " + ", ".join(done) + "."


async def deliver(db: Session, integration: Integration, job: SyncJob, progress: dict) -> str:
    """Post one queued item to Slack. Returns what was done (shown in Activity)."""
    s = integration.settings or {}
    if not s.get("channel"):
        raise LookupError("Choose a Slack channel in Settings first.")
    try:
        if job.kind == "call":
            message = await _send_call(db, integration, job, progress)
        elif job.kind == "missed":
            call = db.get(CallSession, job.call_id)
            if call is None:
                raise LookupError("The call was deleted.")
            lead = db.get(Lead, call.lead_id) if call.lead_id else None
            agent_name, campaign_name = _names(db, call)
            text, blocks = missed_message(s, call, lead, agent_name, campaign_name, bool(progress.get("final")))
            if not progress.get("ts"):
                sent = await post(db, integration, _route(s, "missed"), text, blocks)
                progress.update(ts=sent["ts"])
            message = f"{text}. Posted."
        elif job.kind == "callback":
            request = db.get(CallbackRequest, progress.get("ref", ""))
            if request is None:
                raise LookupError("The callback request was deleted.")
            lead = db.get(Lead, request.lead_id)
            campaign = db.get(Campaign, request.campaign_id)
            text, blocks = callback_message(s, request, lead, campaign.name if campaign else "")
            if not progress.get("ts"):
                progress["ts"] = (await post(db, integration, _route(s, "missed"), text, blocks))["ts"]
            message = f"{text}. Posted."
        elif job.kind == "campaign":
            campaign = db.get(Campaign, progress.get("ref", ""))
            if campaign is None:
                raise LookupError("The campaign was deleted.")
            text, blocks = campaign_message(db, campaign, progress.get("event", ""), progress.get("reason", ""))
            if not progress.get("ts"):
                progress["ts"] = (await post(db, integration, s["channel"], text, blocks))["ts"]
            message = f"{text}. Posted."
        elif job.kind == "alert":
            from app.integrations.oauth import PROVIDERS

            name = PROVIDERS.get(progress.get("provider", ""), {}).get("name", "An integration")
            text = f":warning: *{name} needs attention*\n{esc(progress.get('text', ''))}"
            blocks = [_section(text)]
            if link := app_link("integrations"):
                blocks.append({"type": "actions", "elements": [_button("Open Integrations", "vp_open", url=link)]})
            if not progress.get("ts"):
                progress["ts"] = (await post(db, integration, s.get("alerts_channel") or s["channel"], f"{name} needs attention", blocks))["ts"]
            message = f"Alert: {name} needs attention. Posted."
        elif job.kind == "digest":
            since, until, _ = period("today")
            numbers = stats(db, integration.client_id, since, until)
            day = datetime.fromisoformat(progress.get("day") or now().astimezone(IST).date().isoformat()).strftime("%A %d %B").replace(" 0", " ")
            blocks = stats_blocks(numbers, "today", f":bar_chart: Today's calls · {day}")
            if link := app_link("calls"):
                blocks.append({"type": "actions", "elements": [_button("Open call logs", "vp_open", url=link)]})
            if not progress.get("ts"):
                progress["ts"] = (await post(db, integration, s.get("digest_channel") or s["channel"], f"Today's calls: {numbers['calls']}, {numbers['answered']} answered", blocks))["ts"]
            message = f"Daily summary: {numbers['calls']} calls, {numbers['answered']} answered. Posted."
        else:
            raise LookupError(f"Unknown Slack post ({job.kind}).")
    except SlackRefused as e:
        await _channel_problem(db, integration, e)
        raise
    if integration.last_error:
        integration.last_error = ""  # posting works again
        db.add(integration)
    return message


async def send_test(db: Session, integration: Integration) -> str:
    """Post a sample message now (Settings → Send a test message)."""
    s = integration.settings or {}
    if not s.get("channel"):
        raise LookupError("Choose a channel first, then save.")
    blocks = [
        _section(":wave: *VoicePilot is connected.* Call summaries, hot-lead alerts and the updates you chose will appear here."),
        _context("Sent from VoicePilot → Integrations → Slack. Type /voicepilot help to see what you can do from Slack."),
    ]
    try:
        await post(db, integration, s["channel"], "VoicePilot is connected.", blocks)
    except SlackRefused as e:
        await _channel_problem(db, integration, e)
        raise
    integration.last_error = ""
    db.add(integration)
    db.commit()
    return f"Test message sent to #{s.get('channel_name') or 'the channel'}."


# ---------------------------------------------------------------- requests from Slack


def valid_signature(body: bytes, timestamp: str, signature: str) -> bool:
    """Slack's request signing: v0=HMAC-SHA256(signing secret, "v0:<timestamp>:<body>"), at most 5
    minutes old."""
    secret = config.SLACK_SIGNING_SECRET
    if not secret or not timestamp or not signature:
        return False
    try:
        if abs(time.time() - int(timestamp)) > 300:
            return False
    except ValueError:
        return False
    expected = "v0=" + hmac.new(secret.encode(), f"v0:{timestamp}:".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def workspaces(db: Session, team_ids: set[str]) -> list[Integration]:
    """The VoicePilot connections to this Slack workspace (normally one)."""
    team_ids = {t for t in team_ids if t}
    rows = db.exec(select(Integration).where(Integration.provider == "slack")).all()
    return [i for i in rows if (i.settings or {}).get("team_id") in team_ids or ((i.settings or {}).get("enterprise_id") or None) in team_ids]


def removed_from_workspace(db: Session, team_ids: set[str]) -> int:
    rows = workspaces(db, team_ids)
    for integration in rows:
        integration.status = "error"
        integration.last_error = "VoicePilot was removed from your Slack workspace. Connect Slack again to keep getting call updates."
        integration.updated_at = now()
        db.add(integration)
    db.commit()
    return len(rows)


_tasks: set[asyncio.Task] = set()


def in_background(coro) -> None:
    """Slack wants an answer within 3 seconds: slow work (dialling) runs after we've answered."""
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def respond(response_url: str, text: str, blocks: list | None = None, *, in_channel: bool = False) -> None:
    """Reply through a slash command's or button's response_url (only Slack's hooks are accepted)."""
    if not response_url.startswith("https://hooks.slack.com/"):
        return
    payload: dict = {"response_type": "in_channel" if in_channel else "ephemeral", "replace_original": False, "text": text}
    if blocks:
        payload["blocks"] = blocks
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            await http.post(response_url, json=payload)
    except httpx.HTTPError as e:
        logger.warning(f"Slack response_url failed: {e}")


async def _start_call(db: Session, lead: Lead, agent: Agent, line: PhoneLine | None) -> str:
    """Call a lead now (from a Slack button or /voicepilot call). Returns what happened."""
    from fastapi import HTTPException

    from app.telephony.outbound import place_call

    db.refresh(lead)
    if lead.do_not_call:
        return f"{display_name(lead)} is marked do not call, so VoicePilot won't call them."
    if lead.status in ("queued", "calling"):
        return f"{display_name(lead)} is in a running campaign or already on a call."
    if _missing_keys(agent):
        return "Calls with this agent aren't available right now. Contact your administrator."
    try:
        call = await place_call(db, agent, lead.phone, line=line, lead_id=lead.id)
    except HTTPException as e:
        return f"The call couldn't be placed: {e.detail}"
    mark_calling(db, lead, call)
    return f"Calling {display_name(lead)} ({lead.phone}) with {agent.name}. The summary will be posted when the call ends."


def _missing_keys(agent: Agent) -> str:
    from app.providers.factory import missing_keys_message

    return missing_keys_message(AgentConfig.model_validate(agent.config)) or ""


async def call_back(integration_id: str, call_id: str, user: str, channel: str, thread_ts: str, response_url: str) -> None:
    """The "Call back now" button: call the same person with the same agent and number."""
    with Session(engine) as db:
        integration = db.get(Integration, integration_id)
        call = db.get(CallSession, call_id)
        if integration is None or call is None:
            return
        client_id, agent = _client_of(db, call)
        lead = db.get(Lead, call.lead_id) if call.lead_id else None
        if not (integration.settings or {}).get("buttons", True):
            result = "Buttons are turned off in VoicePilot's Slack settings."
        elif client_id != integration.client_id or agent is None or lead is None:
            result = "That call isn't available any more."
        else:
            line = db.get(PhoneLine, call.line_id) if call.line_id else None
            if line is not None and line.client_id != client_id:
                line = None
            result = await _start_call(db, lead, agent, line)
        await _reply(db, integration, channel, thread_ts, response_url, f"<@{user}>: {result}" if user else result)


async def mark_dnc(integration_id: str, lead_id: str, user: str, channel: str, thread_ts: str, response_url: str) -> None:
    with Session(engine) as db:
        integration = db.get(Integration, integration_id)
        lead = db.get(Lead, lead_id)
        if integration is None:
            return
        if lead is None or lead.client_id != integration.client_id:
            result = "That lead isn't available any more."
        elif not (integration.settings or {}).get("buttons", True):
            result = "Buttons are turned off in VoicePilot's Slack settings."
        else:
            lead.do_not_call = True
            lead.notes = (lead.notes + "\n" if lead.notes else "") + f"Marked do not call from Slack on {_when(now())}."
            lead.updated_at = now()
            db.add(lead)
            db.commit()
            result = f":no_entry_sign: {display_name(lead)} is marked do not call. VoicePilot won't call them again."
        await _reply(db, integration, channel, thread_ts, response_url, f"<@{user}>: {result}" if user else result)


async def _reply(db: Session, integration: Integration, channel: str, thread_ts: str, response_url: str, text: str) -> None:
    """Answer a button click in the message's thread (seen by everyone), else privately."""
    if channel and thread_ts:
        try:
            await post(db, integration, channel, text, thread_ts=thread_ts)
            return
        except (SlackError, SlackRefused, ReconnectNeeded) as e:
            logger.info(f"Slack thread reply failed, answering privately: {e}")
    await respond(response_url, text)


# ---------------------------------------------------------------- /voicepilot


HELP = (
    "*VoicePilot in Slack*\n"
    "• `/voicepilot stats` today's calls (`stats week`, `stats month`)\n"
    "• `/voicepilot lead <phone or name>` look up a lead: status, last outcome and summary\n"
    "• `/voicepilot campaigns` running and paused campaigns\n"
    "• `/voicepilot call <phone> [name]` call someone now with your Slack calling agent\n"
    "• `/voicepilot help` this list"
)


def _lead_blocks(settings: dict, lead: Lead, calling: bool) -> list[dict]:
    outcome = OUTCOME_LABEL.get(lead.outcome, "") if lead.outcome else ""
    status = {"new": "New", "existing": "Already in CRM", "queued": "In a campaign", "calling": "On a call", "answered": "Answered", "no_answer": "No answer", "unreachable": "Unreachable"}.get(lead.status, lead.status)
    pairs = [("Phone", esc(show_phone(lead.phone, settings.get("mask_phone", False)))), ("Status", status + (" · do not call" if lead.do_not_call else ""))]
    if outcome:
        pairs.append(("Last outcome", outcome))
    if lead.last_called_at:
        pairs.append(("Last called", _when(lead.last_called_at)))
    pairs.append(("Calls", str(lead.attempts)))
    if lead.callback_time:
        pairs.append(("Call back", esc(lead.callback_time)))
    blocks = [_section(f"*{esc(display_name(lead))}*" + (f" · {esc(lead.email)}" if lead.email else "")), _fields(pairs)]
    if lead.summary:
        blocks.append(_context(esc(_cut(lead.summary, 600))))
    buttons = []
    if calling and not lead.do_not_call and lead.status not in ("queued", "calling"):
        buttons.append(_button(":telephone_receiver: Call now", "vp_call_lead", lead.id, style="primary"))
    if lead.last_call_id and (link := app_link(f"calls/{lead.last_call_id}")):
        buttons.append(_button("Last call in VoicePilot", "vp_open", url=link))
    if buttons:
        blocks.append({"type": "actions", "elements": buttons})
    return blocks


def _calling_setup(db: Session, integration: Integration) -> tuple[Agent | None, PhoneLine | None, str]:
    s = integration.settings or {}
    if not s.get("slash_calls"):
        return None, None, "Calling from Slack is turned off. Turn it on in VoicePilot → Integrations → Slack → Settings."
    agent = db.get(Agent, s.get("call_agent_id", "")) if s.get("call_agent_id") else None
    line = db.get(PhoneLine, s.get("call_line_id", "")) if s.get("call_line_id") else None
    if agent is None or agent.client_id != integration.client_id or line is None or line.client_id != integration.client_id:
        return None, None, "Choose the agent and phone number for calls from Slack in VoicePilot → Integrations → Slack → Settings."
    return agent, line, ""


def find_leads(db: Session, client_id: str, query: str) -> list[Lead]:
    phone = normalize_phone(query)
    if phone:
        lead = find_lead(db, client_id, phone)
        return [lead] if lead else []
    words = query.strip().lower()
    if len(words) < 2:
        return []
    like = f"%{words}%"
    rows = db.exec(
        select(Lead)
        .where(Lead.client_id == client_id, (func.lower(Lead.first_name + " " + Lead.last_name).like(like)) | (func.lower(Lead.email).like(like)))
        .order_by(Lead.updated_at.desc())
        .limit(5)
    ).all()
    return list(rows)


async def command(db: Session, integration: Integration, text: str, user: str, response_url: str) -> dict:
    """Answer /voicepilot (within Slack's 3 seconds; calls are placed after answering)."""
    s = integration.settings or {}
    words = text.strip().split()
    verb = words[0].lower() if words else "help"
    rest = text.strip()[len(words[0]) :].strip() if words else ""

    if verb == "stats":
        since, until, label = period(words[1].lower() if len(words) > 1 else "today")
        numbers = stats(db, integration.client_id, since, until)
        return {"response_type": "ephemeral", "text": f"Calls {label}: {numbers['calls']}", "blocks": stats_blocks(numbers, label, f":bar_chart: Calls {label}")}

    if verb in ("lead", "find", "lookup"):
        if not rest:
            return {"response_type": "ephemeral", "text": "Add a phone number or a name, e.g. `/voicepilot lead +919876543210`."}
        leads = find_leads(db, integration.client_id, rest)
        if not leads:
            return {"response_type": "ephemeral", "text": f"No lead matches “{esc(rest)}”."}
        calling = bool(s.get("slash_calls"))
        blocks: list[dict] = []
        for lead in leads[:5]:
            if blocks:
                blocks.append({"type": "divider"})
            blocks.extend(_lead_blocks(s, lead, calling))
        return {"response_type": "ephemeral", "text": f"{len(leads)} lead(s) found", "blocks": blocks[:50]}

    if verb == "campaigns":
        rows = db.exec(select(Campaign).where(Campaign.client_id == integration.client_id, Campaign.status.in_(("running", "scheduled", "paused"))).order_by(Campaign.created_at.desc()).limit(10)).all()
        if not rows:
            return {"response_type": "ephemeral", "text": "No running, scheduled or paused campaigns."}
        lines = []
        for c in rows:
            done = db.exec(select(func.count()).select_from(CampaignEntry).where(CampaignEntry.campaign_id == c.id, CampaignEntry.status.in_(("done", "unreachable", "skipped")))).one()
            icon = {"running": ":large_green_circle:", "scheduled": ":clock3:", "paused": ":double_vertical_bar:"}[c.status]
            extra = f" · {esc(_cut(c.last_error, 120))}" if c.status == "paused" and c.last_error else ""
            lines.append(f"{icon} *{esc(c.name)}* · {c.status} · {done}/{c.total} done{' · always on' if c.always_on else ''}{extra}")
        return {"response_type": "ephemeral", "text": "Campaigns", "blocks": [_section("*Campaigns*\n" + "\n".join(lines))]}

    if verb == "call":
        agent, line, problem = _calling_setup(db, integration)
        if problem:
            return {"response_type": "ephemeral", "text": problem}
        phone = normalize_phone(words[1]) if len(words) > 1 else None
        if not phone:
            return {"response_type": "ephemeral", "text": "Add the phone number to call, e.g. `/voicepilot call +919876543210 Ravi Kumar`."}
        name = " ".join(words[2:])[:80]
        lead = find_lead(db, integration.client_id, phone)
        if lead is None:
            first, _, last = name.partition(" ")
            lead = Lead(client_id=integration.client_id, phone=phone, first_name=first, last_name=last, source="manual", notes=f"Added from Slack on {_when(now())}.")
            db.add(lead)
            db.commit()
            db.refresh(lead)
        in_background(_call_from_command(integration.id, lead.id, agent.id, line.id, user, response_url))
        return {"response_type": "ephemeral", "text": f":telephone_receiver: Placing a call to {esc(display_name(lead))} ({phone})…"}

    return {"response_type": "ephemeral", "text": HELP}


async def _call_from_command(integration_id: str, lead_id: str, agent_id: str, line_id: str, user: str, response_url: str) -> None:
    with Session(engine) as db:
        lead, agent, line = db.get(Lead, lead_id), db.get(Agent, agent_id), db.get(PhoneLine, line_id)
        if lead is None or agent is None:
            return
        result = await _start_call(db, lead, agent, line)
        await respond(response_url, result)


async def call_lead(integration_id: str, lead_id: str, user: str, response_url: str) -> None:
    """The "Call now" button on a /voicepilot lead result."""
    with Session(engine) as db:
        integration = db.get(Integration, integration_id)
        lead = db.get(Lead, lead_id)
        if integration is None:
            return
        agent, line, problem = _calling_setup(db, integration)
        if problem or lead is None or lead.client_id != integration.client_id:
            await respond(response_url, problem or "That lead isn't available any more.")
            return
        await respond(response_url, await _start_call(db, lead, agent, line))


def default_settings() -> dict:
    return {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
