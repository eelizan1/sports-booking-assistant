"""Demo SMS sender: writes outgoing texts to the messages table for the dashboard to show.

Swap for a Twilio adapter with the same send() method to text real phones.
"""

from __future__ import annotations

from ..ports import MessageLog


class OutboxSms:
    def __init__(self, log: MessageLog):
        self._log = log

    def send(self, to: str, body: str, author: str = "system", tools_used: str | None = None) -> None:
        self._log.log_message(to, "out", body, author, tools_used)
