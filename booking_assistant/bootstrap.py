"""Composition root: the only place that picks concrete classes."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from threading import Lock

import anthropic

from .adapters.outbox_sms import OutboxSms
from .adapters.sql_repository import SqlRepository
from .agents.admin_agent import AdminAgent
from .agents.booking_agent import BookingAgent
from .config import Settings
from .router import MessageRouter
from .services.booking import BookingService
from .services.calendar import CalendarService
from .services.schedule import build_slots
from .services.swaps import SwapService
from .services.waitlist import WaitlistService


@dataclass
class App:
    settings: Settings
    repo: SqlRepository
    booking: BookingService
    calendar: CalendarService
    router: MessageRouter
    _slots_from: date | None = None  # the day the open slots were last extended
    _lock: Lock = field(default_factory=Lock)

    def refresh(self) -> None:
        """There are no background jobs: each request closes old swap requests and, on a new day, adds its slots."""
        with self._lock:
            self._extend_slots()
        self.booking.expire_swaps()

    def _extend_slots(self) -> None:
        today = self.settings.now().date()
        if self._slots_from != today:
            self.repo.ensure_slots(build_slots(self.settings, today))
            self._slots_from = today

    def seed(self) -> None:
        self._extend_slots()
        if not self.settings.test_tools:
            return  # real clients only
        known = {c.phone for c in self.repo.list_clients()}
        for name, phone in self.settings.demo_clients:
            if phone not in known:
                self.repo.set_client_name(phone, name)

    def reset(self) -> None:
        with self._lock:
            self.repo.reset()
            self._slots_from = None
            self.seed()


def build_app(settings: Settings, claude: anthropic.Anthropic | None = None) -> App:
    repo = SqlRepository(settings.database_url, settings.now)
    sms = OutboxSms(repo)
    waitlist = WaitlistService(repo, repo, sms, settings)
    swaps = SwapService(repo, waitlist, sms, settings, settings.now)
    booking = BookingService(repo, waitlist, swaps, sms, settings, settings.now)
    claude = claude or anthropic.Anthropic()
    router = MessageRouter(
        BookingAgent(claude, settings.model, settings.effort, repo, booking, settings),
        AdminAgent(claude, settings.model, settings.effort, repo, booking, settings),
        booking,
        sms,
        repo,
        repo,
        settings.coach_phone,
        settings.now,
    )
    app = App(settings, repo, booking, CalendarService(repo), router)
    app.seed()
    return app
