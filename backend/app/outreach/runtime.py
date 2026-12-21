"""What an agent knows on a particular call: its config with the lead's {{variables}} filled in, a
note about who it's talking to, its knowledge base, its built-in tools (knowledge search, calendar)
and the client's custom tools it may use (Integrations → Custom tools). Used by voice calls and the
chat test."""

from dataclasses import dataclass

from sqlmodel import Session

from app.agents.models import DEFAULT_GOODBYE, OUTBOUND_GOODBYE, AgentConfig
from app.core.db import Agent, Lead
from app.integrations.custom_tools import call_tools
from app.outreach.builtin_tools import BuiltinTool, builtin_tools
from app.outreach.callbacks import call_context
from app.outreach.knowledge import knowledge_for, docs_for_agent
from app.outreach.leads import lead_variables, render

_RENDERED = ("greeting", "instructions", "goodbye_message", "nudge_message", "repeat_message")


@dataclass
class CallSetup:
    cfg: AgentConfig  # with {{variables}} filled in
    system_prompt: str
    tools: list[BuiltinTool]  # knowledge-base search, calendar booking, the client's custom tools
    caller_known: bool = False  # a name or gender in the records shows whether to say sir or madam


# Lead columns that say whether the caller is a man or a woman.
_GENDER_FIELDS = {"gender", "sex", "salutation"}


def caller_known(lead: Lead | None) -> bool:
    """Whether anything in the records can show if the caller is a man or a woman: their name, or a
    gender or salutation column. Without it the agent doesn't say sir or madam (an unknown inbound
    caller, one saved with only a phone number, the chat test)."""
    if lead is None:
        return False
    if (lead.first_name or "").strip() or (lead.last_name or "").strip():
        return True
    return any(
        str(key).strip().lower().replace(" ", "_") in _GENDER_FIELDS and str(value).strip()
        for key, value in (lead.fields or {}).items()
        if value is not None
    )


def _about(lead: Lead, direction: str) -> str:
    values = lead_variables(lead)
    lines = [f"- {label}: {values[key]}" for key, label in (("name", "Name"), ("phone", "Phone"), ("email", "Email")) if values.get(key)]
    lines += [f"- {k.replace('_', ' ')}: {v}" for k, v in (lead.fields or {}).items() if v not in (None, "")]
    if lead.summary:
        lines.append(f"- Last conversation: {lead.summary}")
    if lead.callback_time:
        lines.append(f"- They asked to be called back: {lead.callback_time}")
    if not lines:
        return ""
    who = "You are calling this person." if direction == "outbound" else "This person is calling you."
    return (
        f"About the person on this call (from the business's records). {who} Use their name naturally. "
        "Don't read these details out unless they help.\n" + "\n".join(lines)
    )


def prepare_call(db: Session, agent: Agent, cfg: AgentConfig, lead: Lead | None = None, direction: str = "inbound", call_id: str = "") -> CallSetup:
    values = lead_variables(lead)
    # A call back the lead asked for on WhatsApp: the campaign's own opening line, and why.
    callback = call_context(db, call_id, lead) if direction == "outbound" and call_id else None
    if callback is not None and callback.greeting:
        cfg = cfg.model_copy(update={"greeting": callback.greeting})
    if direction == "outbound" and cfg.goodbye_message == DEFAULT_GOODBYE:
        # "Thank you for calling" is wrong on a call the agent placed.
        cfg = cfg.model_copy(update={"goodbye_message": OUTBOUND_GOODBYE})
    cfg = cfg.model_copy(update={k: render(getattr(cfg, k), values) for k in _RENDERED})
    sections = [cfg.system_prompt()]
    if lead is not None and (about := _about(lead, direction)):
        sections.append(about)
    if callback is not None:
        sections.append(callback.prompt)
    elif direction == "outbound":
        # Without this, a call to a number with no lead record left the model guessing, and it told
        # a caller "you contacted us" on a call the agent had placed.
        sections.append("You are calling this person (an outbound call): they did not call you.")
    knowledge = knowledge_for(docs_for_agent(db, agent))
    if knowledge.prompt:
        sections.append(knowledge.prompt)
    tools, tool_prompts = builtin_tools(db, agent, lead, knowledge.search_docs, call_id)
    # Custom tool names can't be the built-in ones (checked when a tool is saved).
    tools += call_tools(db, agent, lead, call_id)
    sections += tool_prompts
    return CallSetup(cfg=cfg, system_prompt="\n\n".join(sections), tools=tools, caller_known=caller_known(lead))
