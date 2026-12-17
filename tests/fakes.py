"""Test doubles: a scripted Claude client, SMS and payments, so tests make no API calls."""

from __future__ import annotations

from types import SimpleNamespace


def text(t: str):
    return SimpleNamespace(type="text", text=t)


def tool(tool_name: str, **inp):
    return SimpleNamespace(type="tool_use", id=f"tu_{tool_name}", name=tool_name, input=inp)


class FakeClaude:
    """Replays scripted responses (lists of content blocks) and records what it was sent."""

    def __init__(self, *script):
        self.script = list(script)
        self.calls: list[dict] = []
        self.tool_results: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})  # snapshot: the loop appends later
        last = kwargs["messages"][-1]
        if isinstance(last["content"], list):
            self.tool_results.extend(last["content"])
        content = self.script.pop(0)
        stop = "tool_use" if any(b.type == "tool_use" for b in content) else "end_turn"
        return SimpleNamespace(content=content, stop_reason=stop)


class FakeSms:
    def __init__(self, log):
        self._log = log

    def send(self, to, body, author="system", tools_used=None):
        self._log.log_message(to, "out", body, author, tools_used)


class FakePayments:
    def create_link(self, booking):
        return f"https://pay.test/{booking.id}"
