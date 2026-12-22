"""Composition root: the only place that picks concrete classes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import anthropic

from .adapters.fake_payments import FakePayments
from .adapters.outbox_sms import OutboxSms
from .adapters.sql_repository import SqlRepository
from .agents.admin_agent import AdminAgent
from .agents.booking_agent import BookingAgent
from .config import Settings
from .router import MessageRouter
from .services.booking import BookingService
from .services.schedule import build_slots
from .services.swaps import SwapService
from .services.waitlist import WaitlistService


@dataclass
class App:
    settings: Settings
    repo: SqlRepository
    booking: BookingService
    router: MessageRouter

    def seed(self) -> None:
        self.repo.ensure_slots(build_slots(self.settings, date.today()))
        known = {c.phone for c in self.repo.list_clients()}
        for name, phone in self.settings.demo_clients:
            if phone not in known:
                self.repo.set_client_name(phone, name)

    def reset(self) -> None:
        self.repo.reset()
        self.seed()


def build_app(settings: Settings) -> App:
    repo = SqlRepository(settings.database_url)
    sms = OutboxSms(repo)
    waitlist = WaitlistService(repo, repo, sms, settings)
    swaps = SwapService(repo, waitlist, sms, settings)
    booking = BookingService(repo, waitlist, swaps, sms, FakePayments(settings.app_url), settings)
    claude = anthropic.Anthropic()
    router = MessageRouter(
        BookingAgent(claude, settings.model, settings.effort, repo, booking, settings),
        AdminAgent(claude, settings.model, settings.effort, repo, booking),
        booking,
        sms,
        repo,
        repo,
        settings.coach_phone,
    )
    app = App(settings, repo, booking, router)
    app.seed()
    return app
