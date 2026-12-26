"""Composition root: the only place that picks concrete classes."""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock

import anthropic

from .adapters.outbox_sms import OutboxSms
from .adapters.sql_repository import SqlRepository
from .agents.admin_agent import AdminAgent
from .agents.booking_agent import BookingAgent
from .coach_settings import CoachSettings
from .config import Settings
from .router import MessageRouter
from .services.booking import BookingService
from .services.calendar import CalendarService
from .services.schedule import ScheduleService
from .services.swaps import SwapService
from .services.waitlist import WaitlistService


@dataclass
class App:
    settings: Settings
    repo: SqlRepository
    booking: BookingService
    calendar: CalendarService
    schedule: ScheduleService
    router: MessageRouter
    _lock: Lock = field(default_factory=Lock)

    def refresh(self) -> None:
        """There are no background jobs: each request brings the slots up to date, such as for a new day,
        and closes old swap requests."""
        with self._lock:
            self.schedule.sync()
        self.booking.expire_swaps()

    def change_coach_settings(self, coach_settings: CoachSettings) -> None:
        with self._lock:
            self.schedule.change(coach_settings)

    def seed(self) -> None:
        self.schedule.sync()
        if not self.settings.test_tools:
            return  # real clients only
        known = {c.phone for c in self.repo.list_clients()}
        for name, phone in self.settings.demo_clients:
            if phone not in known:
                self.repo.set_client_name(phone, name)

    def reset(self) -> None:
        with self._lock:
            self.repo.reset()
            self.seed()


def build_app(settings: Settings, claude: anthropic.Anthropic | None = None) -> App:
    repo = SqlRepository(settings.database_url, settings.now)
    sms = OutboxSms(repo)
    schedule = ScheduleService(repo, repo, settings.now)
    waitlist = WaitlistService(repo, repo, sms, schedule.settings)
    swaps = SwapService(repo, waitlist, sms, settings.coach_phone, schedule.settings, settings.now)
    booking = BookingService(repo, waitlist, swaps, sms, settings.coach_phone, schedule.settings, settings.now)
    claude = claude or anthropic.Anthropic()
    router = MessageRouter(
        BookingAgent(claude, settings.model, settings.effort, repo, booking),
        AdminAgent(claude, settings.model, settings.effort, repo, booking),
        booking,
        sms,
        repo,
        repo,
        settings.coach_phone,
        settings.now,
    )
    app = App(settings, repo, booking, CalendarService(repo), schedule, router)
    app.seed()
    return app
