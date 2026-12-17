"""After-call analysis: one AI-model request per answered call turns the transcript into a summary,
an outcome, a callback time and the agent's capture fields. The result is saved on the call
(call.analysis), copied to its lead and campaign entry, later written back to the CRM, and posted to
the client's Slack if connected, and to the client's outgoing webhooks.

A call a voicemail or a network message took (outcome "voicemail") counts as not answered instead:
see leads.count_as_voicemail."""

import asyncio
import json

from loguru import logger
from sqlmodel import Session, select

from app.agents.models import AgentConfig
from app.core.db import Agent, CallSession, CampaignEntry, Lead, engine
from app.outreach.leads import OUTCOMES, VOICEMAIL, count_as_voicemail, now
from app.providers import catalog
from app.providers.llm import complete, parse_json_reply, record_llm_charge, reply_text

OUTCOME_HELP = {
    "interested": "wants the product or service, or agreed to a next step (visit, demo, meeting, purchase)",
    "not_interested": "clearly declined",
    "callback": "asked to be called again later",
    "do_not_call": "the person clearly asked not to be called again",
    "wrong_number": "is not the person or business the call was meant for",
    "no_decision": "none of the above, or unclear",
    VOICEMAIL: "no person spoke: a voicemail greeting, an answering machine, a phone menu, a network message "
    "(\"the number you are calling is switched off\") or a call-screening assistant took the call",
}
CALL_OUTCOMES = (*OUTCOMES, VOICEMAIL)
# Summary for a call the analysis found a machine on (the agent itself didn't notice).
VOICEMAIL_FOUND = "A voicemail or an automated message answered, not a person, so the call counts as not answered."

_tasks: set[asyncio.Task] = set()  # keeps background analyses alive until they finish


def schedule_analysis(call_id: str) -> None:
    """Analyse the call in the background (it never delays or breaks the call itself)."""
    task = asyncio.create_task(analyze_call(call_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def _transcript_text(call: CallSession) -> str:
    lines = []
    for turn in call.transcript or []:
        role = turn.get("role")
        if role in ("user", "agent") and (text := str(turn.get("text", "")).strip()):
            lines.append(f"{'Caller' if role == 'user' else 'Agent'}: {text}")
    return "\n".join(lines)


def _messages(cfg: AgentConfig, transcript: str) -> list[dict]:
    fields = {f.name: f.description or f.name.replace("_", " ") for f in cfg.capture_fields}
    keys = {
        "summary": "two or three short sentences in English: who they are, what they said and want, and any next step",
        "outcome": " | ".join(CALL_OUTCOMES),
        "callback_time": "when they asked to be called back, in their words, or \"\"",
        "fields": {name: f"{desc} (\"\" if not mentioned)" for name, desc in fields.items()},
    }
    system = (
        "You review a phone call between an AI voice agent and a person (or a machine that answered for "
        "them), and report what happened. "
        "Reply with only a JSON object with exactly these keys:\n"
        f"{json.dumps(keys, ensure_ascii=False, indent=1)}\n"
        "Outcome meanings: " + "; ".join(f"{k} = {v}" for k, v in OUTCOME_HELP.items()) + ".\n"
        "Base everything on what the person actually said. Words from a recording or an automated system "
        "(\"leave a message after the tone\", \"you may hang up\", \"press 1\") are not the person's: never "
        "choose do_not_call, not_interested or callback from them. Write field values in English, keeping names "
        "and numbers as said.\n\nThe agent's brief, for context:\n" + cfg.instructions[:1500]
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": f"Transcript:\n{transcript[:12000]}"}]


async def analyze_call(call_id: str) -> None:
    with Session(engine) as db:
        call = db.get(CallSession, call_id)
        agent = db.get(Agent, call.agent_id) if call else None
        if call is None or agent is None:
            return
        if (call.analysis or {}).get("outcome") == VOICEMAIL:
            return  # the agent heard a voicemail and hung up: nothing to analyse
        transcript = _transcript_text(call)
        if "Caller:" not in transcript:
            if call.status == "completed":  # picked up, but nobody spoke
                from app.integrations import slack, webhooks, whatsapp

                slack.notify_missed(db, call, final=not call.campaign_id)
                webhooks.notify_missed(db, call, final=not call.campaign_id)
                # The campaign counts it as answered and won't call again: final for WhatsApp.
                whatsapp.queue_for_call(db, call, "not_answered", final=True)
                db.commit()
            return  # nothing to analyse
        cfg = AgentConfig.model_validate(agent.config)
        # The agent's own AI model first; if it refuses (e.g. a key without model access), the next one.
        providers = [p for p in dict.fromkeys([cfg.llm_provider, *catalog.providers_for("llm")]) if catalog.configured(p)]
        raw: dict | None = None
        for provider in providers:
            try:
                data = await complete(provider, _messages(cfg, transcript), temperature=0.1, max_tokens=500)
                record_llm_charge(db, provider, data.get("usage") or {}, "analysis", agent.id)
                raw = parse_json_reply(reply_text(data))
                break
            except Exception as e:  # never let analysis break anything else
                logger.warning(f"[{call_id}] After-call analysis with {provider} failed: {e}")
        if raw is None:
            if providers:
                call.analysis = {"error": "The summary could not be generated.", "at": now().isoformat()}
                db.add(call)
            from app.integrations import slack, webhooks
            from app.outreach import callbacks

            slack.notify_call(db, call)  # posted without a summary
            webhooks.notify_call(db, call)
            callbacks.after_conversation(db, call)  # someone spoke: most likely the person
            db.commit()
            return

        outcome = str(raw.get("outcome", "")).strip().lower()
        if outcome == VOICEMAIL:  # a machine took the call: not answered after all
            count_as_voicemail(db, call, VOICEMAIL_FOUND)
            db.commit()
            logger.info(f"[{call_id}] analysed: voicemail, counted as not answered")
            return
        fields_in = raw.get("fields") if isinstance(raw.get("fields"), dict) else {}
        captured = {f.name: str(fields_in.get(f.name, "")).strip() for f in cfg.capture_fields}
        analysis = {
            "summary": str(raw.get("summary", "")).strip()[:1200],
            "outcome": outcome if outcome in OUTCOMES else "no_decision",
            "callback_time": str(raw.get("callback_time", "")).strip()[:200],
            "fields": {k: v[:500] for k, v in captured.items() if v},
            "at": now().isoformat(),
        }
        call.analysis = analysis
        db.add(call)

        lead = db.get(Lead, call.lead_id) if call.lead_id else None
        if lead is not None and lead.last_call_id == call.id:
            lead.outcome = analysis["outcome"]
            lead.summary = analysis["summary"]
            lead.callback_time = analysis["callback_time"]
            lead.fields = {**(lead.fields or {}), **analysis["fields"]}
            if analysis["outcome"] == "do_not_call":
                lead.do_not_call = True
            lead.updated_at = now()
            db.add(lead)
        entry = db.exec(select(CampaignEntry).where(CampaignEntry.last_call_id == call.id)).first()
        if entry is not None:
            entry.outcome = analysis["outcome"]
            db.add(entry)
        if lead is not None:
            from app.integrations.sync import enqueue_write_back  # avoids an import cycle at load

            enqueue_write_back(db, lead, call.id, "call_result")
        from app.integrations import slack, webhooks, whatsapp  # avoids an import cycle at load
        from app.outreach import callbacks

        slack.notify_call(db, call)
        webhooks.notify_call(db, call)
        whatsapp.queue_for_call(db, call, analysis["outcome"])
        callbacks.after_conversation(db, call, analysis["outcome"])
        db.commit()
        logger.info(f"[{call_id}] analysed: {analysis['outcome']}")
