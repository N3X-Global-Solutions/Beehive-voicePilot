"""Cheap text-only testing: chat with an agent, translate its fixed phrases, and a demo tool."""

import asyncio
import json
import time
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.agents.models import LANGUAGES, AgentConfig
from app.agents.tools import openai_tools
from app.api.deps import agent_or_404
from app.core.db import get_session
from app.core.security import Principal, principal
from app.core.errors import NO_LLM_KEY, public_error
from app.providers import catalog
from app.providers.factory import chat_request
from app.providers.llm import LLMError, record_llm_charge, translate_phrases
from app.outreach.runtime import prepare_call
from app.voice.language import LanguageTracker, agent_reply_note, with_note
from app.voice.reply_filter import clean_reply, opened_with_ack

router = APIRouter(tags=["testing"])


class ChatIn(BaseModel):
    messages: list[dict] = Field(default_factory=list)  # [{role, content}] excluding system


class TranslateIn(BaseModel):
    language: str
    texts: dict[str, str] = Field(max_length=10)
    style: Literal["everyday", "pure"] = "everyday"  # the agent's language_style


@router.post("/api/agents/{agent_id}/chat")
async def chat(agent_id: str, body: ChatIn, who: Principal = Depends(principal), db: Session = Depends(get_session)):
    """Test the agent in text: same prompt and tools as a call, no audio (~Rs 0.01-0.05 per turn)."""
    agent = agent_or_404(db, agent_id, who)
    cfg = AgentConfig.model_validate(agent.config)
    provider = cfg.llm_provider
    if not catalog.configured(provider):
        if not who.is_admin:
            raise HTTPException(400, "This agent's AI service isn't available right now. Contact your administrator.")
        raise HTTPException(400, f"This agent's AI model needs {catalog.providers()[provider]['key_env']} in the server's .env.")
    history = _history(body.messages)
    # Same prompt as a call: {{variables}} use their fallbacks (no lead), plus the knowledge base.
    setup = prepare_call(db, agent, cfg)
    cfg = setup.cfg
    messages: list[dict] = [
        {"role": "system", "content": setup.system_prompt},
        {"role": "assistant", "content": cfg.greeting},
        *history,
    ]
    tools = openai_tools(cfg)
    builtins = {t.name: t for t in setup.tools}  # knowledge-base search, calendar booking, custom tools
    tools += [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": {"type": "object", "properties": t.parameters, "required": t.required}}}
        for t in setup.tools
    ]
    first_new = len(messages)  # what this turn adds is returned, so the next turn keeps tool results
    # Following the caller's language works as on a call: the caller's turns so far decide the
    # language, and the request carries the note (the returned messages don't).
    spoken = cfg.spoken_languages()
    tracker = LanguageTracker(cfg.language, spoken, follow=cfg.follow_caller, style=cfg.language_style) if len(spoken) > 1 else None
    if tracker:
        for m in history:
            if m["role"] == "user" and m["content"].strip():
                tracker.observe(m["content"])
    note = agent_reply_note(cfg, tracker, messages, setup.caller_known)
    tool_log: list[dict] = []
    cost = 0.0
    ended = False
    reply = ""
    started = time.perf_counter()

    async with httpx.AsyncClient(timeout=30) as client:
        for _ in range(4):  # at most 3 tool rounds, then a final answer
            data = await _chat(client, provider, with_note(messages, note), cfg.temperature, tools, db, source="chat", agent_id=agent.id)
            cost += data["_cost_inr"]
            message = data["choices"][0]["message"]
            calls = message.get("tool_calls") or []
            if not calls:
                reply = message.get("content") or ""
                fillers = cfg.speaking_style == "professional"
                honorifics = cfg.address_caller == "name" or not setup.caller_known  # no lead here: no name
                if fillers or honorifics:
                    # As on a call (app.voice.reply_filter): what the voice would never say is taken out.
                    reply = clean_reply(reply, opened_with_ack(_last_reply(history)), fillers=fillers, honorifics=honorifics)
                break
            messages.append({"role": "assistant", "content": message.get("content"), "tool_calls": calls})
            for call in calls:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                if name == "end_call":
                    ended = True
                    result = {"status": "ending call"}
                elif name in builtins:
                    result = await builtins[name].run(args)
                else:
                    result = {"error": f"Unknown tool {name}"}
                tool_log.append({"name": name, "arguments": args, "result": result})
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, ensure_ascii=False)})
            if ended:
                reply = cfg.goodbye_message
                break

    return {
        "reply": reply,
        "messages": [*messages[first_new:], {"role": "assistant", "content": reply}],
        "tool_calls": tool_log,
        "ended": ended,
        "language": tracker.current if tracker else cfg.language,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "cost_inr": round(cost, 4) if who.is_admin else None,  # provider cost is admin-only
    }


def _last_reply(history: list[dict]) -> str:
    """The agent's last spoken reply in the conversation so far ("" if none)."""
    for m in reversed(history):
        if m["role"] == "assistant" and isinstance(m.get("content"), str) and m["content"].strip():
            return m["content"]
    return ""


def _history(raw: list[dict]) -> list[dict]:
    """The conversation so far, including tool calls and results (as a real call keeps them), so the
    model can use e.g. the exact slot times check_availability returned in an earlier turn."""
    out: list[dict] = []
    for m in raw[-40:]:
        role = m.get("role")
        if role == "user" or (role == "assistant" and not m.get("tool_calls")):
            out.append({"role": role, "content": str(m.get("content") or "")})
        elif role == "assistant":
            out.append({"role": "assistant", "content": m.get("content"), "tool_calls": m["tool_calls"]})
        elif role == "tool" and m.get("tool_call_id"):
            out.append({"role": "tool", "tool_call_id": str(m["tool_call_id"]), "content": str(m.get("content") or "")})
    while out and out[0]["role"] == "tool":  # cut mid-exchange by the 40-message window
        out.pop(0)
    return out


async def _chat(
    client: httpx.AsyncClient,
    provider: str,
    messages: list[dict],
    temperature: float,
    tools: list[dict],
    db: Session,
    source: str,
    agent_id: str = "",
) -> dict:
    """One chat completion. Its cost is recorded against the provider (Usage page) and
    returned as data["_cost_inr"]."""
    url, headers, extra = chat_request(provider)
    payload = {
        "messages": messages,
        "temperature": temperature,
        "max_tokens": 300,
        **extra,
    }
    if tools:
        payload["tools"] = tools
    for attempt in range(2):  # one retry for transient overload / rate limit
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code in (429, 503) and attempt == 0:
            await asyncio.sleep(1.0)
            continue
        break
    if resp.status_code == 402:
        raise HTTPException(402, public_error("insufficient credits"))
    if resp.status_code >= 300:
        raise HTTPException(502, public_error(f"AI provider error {resp.status_code}: {resp.text[:300]}"))
    data = resp.json()
    data["_cost_inr"] = _record_charge(db, provider, data.get("usage") or {}, source, agent_id)
    return data


def _record_charge(db: Session, provider: str, usage: dict, source: str, agent_id: str) -> float:
    return record_llm_charge(db, provider, usage, source, agent_id)


@router.post("/api/translate")
async def translate(body: TranslateIn, db: Session = Depends(get_session)):
    """Translate an agent's fixed phrases (greeting, goodbye...) into its language (~Rs 0.01)."""
    if body.language not in LANGUAGES:
        raise HTTPException(422, f"Unsupported language {body.language}")
    provider = catalog.default_llm_provider()
    if provider is None:
        raise HTTPException(400, NO_LLM_KEY)
    texts = {k: v for k, v in body.texts.items() if v.strip()}
    if not texts or body.language == "en-IN":
        return {"texts": body.texts}
    try:
        translated = await translate_phrases(provider, body.language, texts, style=body.style)
    except LLMError as e:
        raise HTTPException(502, public_error(str(e)))
    return {"texts": {**body.texts, **translated}}


# ---------------------------------------------------------------- demo tool (for trying tools in the UI)


@router.post("/api/demo/order-status")
async def demo_order_status(body: dict):
    """Fake order lookup. Use http://localhost:7860/api/demo/order-status as a tool URL."""
    order_id = str(body.get("order_id", "")).strip()
    if not order_id:
        return {"error": "order_id is required"}
    statuses = ["processing", "packed", "out for delivery", "delivered"]
    status = statuses[sum(map(ord, order_id)) % len(statuses)]
    eta = "already delivered" if status == "delivered" else "today by 6 PM"
    return {"order_id": order_id, "status": status, "eta": eta}
