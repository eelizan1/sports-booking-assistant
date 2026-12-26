"""A small manual tool-use loop on the Claude Messages API (same approach as Juniper).

Each agent supplies a system prompt and its tools. Claude reads the conversation, calls tools to
look things up or act, and writes the reply. Tools run plain Python: a RuleError becomes an error
result Claude can explain, and any other failure ends the turn (the router sends a fallback text).
"""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from time import perf_counter
from typing import Any

import anthropic

from ..errors import RuleError
from ..models import Message
from ..ports import MessageLog

log = logging.getLogger("booking_assistant.agents")

MAX_TOOL_ROUNDS = 8
HISTORY_LIMIT = 20  # texts of this conversation the agent sees
FALLBACK_BETA = "server-side-fallback-2026-07-01"
LEADING_NOTES = re.compile(r"^(\s*\[[^\]]*\])+")


class AgentUnavailable(RuntimeError):
    """The agent could not produce a reply (API error, refusal, runaway loop)."""


@dataclass
class Tool:
    name: str
    description: str
    handler: Callable[..., Any]
    properties: dict[str, Any] = field(default_factory=dict)
    required: list[str] = field(default_factory=list)

    def definition(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": {
                "type": "object",
                "properties": self.properties,
                "required": self.required,
                "additionalProperties": False,
            },
        }


@dataclass
class NoReplyNeeded:
    """What a tool returns when code already texted the person all they need, so the agent shouldn't text them too."""

    result: dict


@dataclass
class FollowUp:
    """What a tool returns when code should text the person something word for word, right after the agent's reply."""

    result: dict
    text: str
    reply_needed: bool = True  # False when the follow-up is all they need


DAY = {"type": "string", "description": "Date as YYYY-MM-DD"}
TIME = {"type": "string", "description": "Start time as 24h HH:MM"}


def parse_day(value: str) -> date:
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        raise RuleError(f"{value!r} is not a date in YYYY-MM-DD form.") from None


def parse_start(day: str, time: str) -> datetime:
    try:
        return datetime.fromisoformat(f"{parse_day(day).isoformat()}T{str(time).strip()}")
    except ValueError:
        raise RuleError(f"{time!r} is not a time in HH:MM form.") from None


def date_context(now: datetime, days: int) -> str:
    """The coming dates by week (Monday to Sunday), so 'this Friday' and 'next week' map to real dates."""
    weeks: dict[date, list[str]] = {}
    for n in range(days):
        day = now.date() + timedelta(days=n)
        weeks.setdefault(day - timedelta(days=day.weekday()), []).append(f"{day:%Y-%m-%d %A}")
    lines = [f"Now: {now:%A %Y-%m-%d %H:%M}. Upcoming dates, by week:"]
    for n, (monday, dates) in enumerate(weeks.items()):
        label = ("This week", "Next week")[n] if n < 2 else f"Week of {monday:%Y-%m-%d}"
        lines.append(f"- {label}: {', '.join(dates)}")
    return "\n".join(lines)


def without_notes(reply: str) -> str:
    """A reply without any bracketed notes at its start, in case the model copies them from the history."""
    return LEADING_NOTES.sub("", reply).strip()


def history_to_messages(history: list[Message]) -> list[dict]:
    """Stored texts as alternating user / assistant turns, starting with the person.

    Notes in brackets give the times, the tools used for each reply and which texts were sent by code, so the
    model knows what it checked before and that things happened in between. They only go in user turns: an
    assistant turn is exactly what the agent texted, because the model writes its next reply in the same form.
    """
    turns: list[dict] = []

    def add(role: str, text: str) -> None:
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += "\n\n" + text
        else:
            turns.append({"role": role, "content": text})

    for msg in history:
        time = f"[{msg.created_at:%a %b %d %H:%M}]"
        if msg.direction == "in":
            add("user", f"{time} {msg.body}")
        elif msg.author == "system":
            add("user", f"{time} [Automatic text sent by the system] {msg.body}")
        else:
            add("assistant", without_notes(msg.body))
            if msg.tools_used:
                add("user", f"[Looked up before that reply: {msg.tools_used}]")
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    return turns


HISTORY_NOTE = """About the conversation history:
- Notes in square brackets were added by the system: the time of a text, the tools you used for your reply \
before it, and which texts were sent automatically. The person never wrote or saw those notes. Never write such \
notes in your replies.
- Each earlier reply was right for the moment it was sent. Bookings, changes and cancellations happen \
between texts, so data can change after you answered. That is not a mistake: don't point it out, apologize \
for it, or correct earlier replies. Answer only the latest message, unless the person asks about an earlier one.
- Facts about lessons, times and bookings always come from a tool call made for the current message, never \
from earlier replies.
- Never comment on how you got an answer (memory, lookups, checks). Just give the answer."""


@dataclass
class AgentReply:
    text: str
    tools_used: list[str] = field(default_factory=list)
    claude_calls: int = 0
    claude_seconds: float = 0.0
    already_answered: bool = False  # code sent the person's answer, so the empty text is on purpose
    follow_ups: list[str] = field(default_factory=list)  # texts for code to send after this one


def describe_call(name: str, args: dict | None) -> str:
    return f"{name}(" + ", ".join(f"{k}={v!r}" for k, v in (args or {}).items()) + ")"


class ToolAgent(ABC):
    def __init__(self, client: anthropic.Anthropic, model: str, effort: str, log_: MessageLog):
        self._client = client
        self._model = model
        self._effort = effort
        self._log = log_

    @abstractmethod
    def system_prompt(self, phone: str, now: datetime) -> str: ...

    @abstractmethod
    def tools(self, phone: str, now: datetime) -> list[Tool]: ...

    def reply(self, phone: str, now: datetime) -> AgentReply:
        """Answer the latest text from this phone (already stored in the message log)."""
        messages = history_to_messages(self._log.conversation(phone)[-HISTORY_LIMIT:])
        return self._run(self.system_prompt(phone, now), messages, self.tools(phone, now))

    def _run(self, system: str, messages: list[dict], tools: list[Tool]) -> AgentReply:
        by_name = {t.name: t for t in tools}
        used: list[str] = []
        follow_ups: list[str] = []
        definitions = [t.definition() for t in tools]
        claude_seconds = 0.0
        for call in range(1, MAX_TOOL_ROUNDS + 1):
            started = perf_counter()
            try:
                response = self._client.beta.messages.create(
                    model=self._model,
                    max_tokens=8000,
                    system=system,
                    messages=messages,
                    tools=definitions,
                    output_config={"effort": self._effort},
                    # If a safety classifier declines, retry on a fallback model in the same call.
                    betas=[FALLBACK_BETA],
                    fallbacks="default",
                )
            except anthropic.APIError as exc:
                log.exception("Claude API error")
                raise AgentUnavailable(f"Claude API error: {exc}") from exc
            claude_seconds += perf_counter() - started
            if response.stop_reason == "refusal":
                raise AgentUnavailable("The model declined to answer.")

            messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "pause_turn":
                continue
            if response.stop_reason != "tool_use":
                reply = "\n".join(b.text for b in response.content if b.type == "text")
                return AgentReply(without_notes(reply), used, call, claude_seconds, follow_ups=follow_ups)

            results, silent = [], []
            for block in (b for b in response.content if b.type == "tool_use"):
                result, output = self._call(by_name, block)
                results.append(result)
                silent.append(
                    isinstance(output, NoReplyNeeded) or isinstance(output, FollowUp) and not output.reply_needed
                )
                if isinstance(output, FollowUp) and output.text not in follow_ups:
                    follow_ups.append(output.text)
                used.append(describe_call(block.name, block.input) + (" failed" if results[-1].get("is_error") else ""))
            if all(silent):
                return AgentReply("", used, call, claude_seconds, already_answered=True, follow_ups=follow_ups)
            messages.append({"role": "user", "content": results})
        raise AgentUnavailable("The agent used too many steps without answering.")

    @staticmethod
    def _call(by_name: dict[str, Tool], block) -> tuple[dict, dict | NoReplyNeeded | FollowUp | None]:
        """The tool's result for Claude, and what the tool returned (None if it failed)."""
        output = None
        result = {"type": "tool_result", "tool_use_id": block.id}
        try:
            tool = by_name.get(block.name)
            if tool is None:
                raise RuleError(f"Unknown tool {block.name}.")
            output = tool.handler(**(block.input or {}))
            data = output.result if isinstance(output, (NoReplyNeeded, FollowUp)) else output
            result["content"] = json.dumps(data, default=str)
        except (RuleError, TypeError) as exc:  # a rule said no, or the model sent bad arguments
            result |= {"content": str(exc), "is_error": True}
        log.info("tool %s(%s) -> %s", block.name, block.input, result["content"][:300])
        return result, output
