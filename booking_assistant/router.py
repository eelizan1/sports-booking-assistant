"""Front door for every inbound text: the coach's number goes to the admin agent, everyone else to the booking agent."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from time import perf_counter

from . import templates
from .agents.base import AgentUnavailable, ToolAgent
from .phone import normalize_phone
from .ports import ClientRepository, MessageLog, SmsSender
from .services.booking import BookingService

timing_log = logging.getLogger("booking_assistant.timing")


class MessageRouter:
    def __init__(
        self,
        booking_agent: ToolAgent,
        admin_agent: ToolAgent,
        booking: BookingService,
        sms: SmsSender,
        log: MessageLog,
        clients: ClientRepository,
        coach_phone: str,
        clock: Callable[[], datetime] = datetime.now,
    ):
        self._booking_agent = booking_agent
        self._admin_agent = admin_agent
        self._booking = booking
        self._sms = sms
        self._log = log
        self._clients = clients
        self._coach_phone = coach_phone
        self._clock = clock

    def handle(self, phone: str, text: str) -> str:
        """Answer one text. Returns the reply, or "" when an automatic text already answered it."""
        started = perf_counter()
        phone = normalize_phone(phone)
        if phone != self._coach_phone:
            self._clients.get_or_create_client(phone)  # a new number becomes a new client on its first text
        self._log.log_message(phone, "in", text)
        self._booking.expire_swaps()  # no background job: old requests are closed on the next message
        agent = self._admin_agent if phone == self._coach_phone else self._booking_agent
        try:
            result = agent.reply(phone, self._clock())
        except AgentUnavailable:
            result = None
        if result is None or not (result.text or result.already_answered):
            self._sms.send(phone, templates.AGENT_DOWN)
            return templates.AGENT_DOWN
        if result.text:
            self._sms.send(phone, result.text, author="agent", tools_used="; ".join(result.tools_used) or None)
        for follow_up in result.follow_ups:
            self._sms.send(phone, follow_up)
        total = perf_counter() - started
        timing_log.info(
            "Answered in %.1fs: %.1fs in %d Claude calls, %.1fs in the database and app",
            total,
            result.claude_seconds,
            result.claude_calls,
            total - result.claude_seconds,
        )
        return result.text
