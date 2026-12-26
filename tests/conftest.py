import os
from datetime import datetime

import pytest

from booking_assistant.adapters.sql_repository import SqlRepository
from booking_assistant.config import Settings
from booking_assistant.services.booking import BookingService
from booking_assistant.services.schedule import ScheduleService
from booking_assistant.services.swaps import SwapService
from booking_assistant.services.waitlist import WaitlistService
from tests.fakes import FakeSms

NOW = datetime(2026, 12, 17, 7, 0)  # Thursday morning
COACH, ALICE, BOB, CARA = "+15550000000", "+1001", "+1002", "+1003"


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


@pytest.fixture
def settings():
    return Settings(coach_phone=COACH, demo_clients=(("Alice", ALICE), ("Bob", BOB), ("Cara", CARA)))


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def repo(tmp_path):
    """A temporary SQLite file, or TEST_DATABASE_URL (for example PostgreSQL) wiped clean."""
    url = os.getenv("TEST_DATABASE_URL", "").strip()
    repo = SqlRepository(url or f"sqlite:///{tmp_path / 'test.db'}")
    if url:
        repo.reset()
    ScheduleService(repo, repo, lambda: NOW).sync()
    return repo


@pytest.fixture
def schedule(repo, clock):
    return ScheduleService(repo, repo, clock)


@pytest.fixture
def booking(repo, schedule, clock):
    sms = FakeSms(repo)
    waitlist = WaitlistService(repo, repo, sms, schedule.settings)
    swaps = SwapService(repo, waitlist, sms, COACH, schedule.settings, clock)
    return BookingService(repo, waitlist, swaps, sms, COACH, schedule.settings, clock)
