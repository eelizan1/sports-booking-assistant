"""Settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
LOCAL_PASSWORD = "booking"  # only accepted on your own computer
MIN_HOSTED_PASSWORD_LENGTH = 10


def _env(name: str, default: str):
    """A blank variable counts as not set."""
    return field(default_factory=lambda: os.getenv(name, "").strip() or default)


@dataclass(frozen=True)
class Settings:
    # A local SQLite file unless DATABASE_URL points at PostgreSQL.
    database_url: str = _env("DATABASE_URL", f"sqlite:///{ROOT / 'booking.db'}")
    model: str = _env("BOOKING_MODEL", "claude-opus-5-5")
    effort: str = _env("BOOKING_EFFORT", "medium")
    coach_phone: str = _env("COACH_PHONE", "+15550000000")
    timezone: str = _env("TIMEZONE", "America/New_York")  # the coach's; hosting servers run on UTC

    # The dashboard's sign-in, and its text simulator and demo controls ("true" or "false").
    app_password: str = _env("APP_PASSWORD", LOCAL_PASSWORD)
    enable_test_tools: str = _env("ENABLE_TEST_TOOLS", "")  # not set: on locally, off when hosted
    railway_environment: str = _env("RAILWAY_ENVIRONMENT_NAME", "")  # set by Railway

    # Clients loaded into a fresh demo database. New numbers that text in become clients too.
    demo_clients: tuple[tuple[str, str], ...] = (
        ("Alice", "+15550000001"),
        ("Bob", "+15550000002"),
        ("Cara", "+15550000003"),
        ("Dan", "+15550000004"),
    )

    waitlist_max: int = 3
    swap_expiry_hours: int = 24  # how long the other client has to answer a swap request
    booking_threshold_hours: int = 24  # swaps close this long before either lesson starts
    days_ahead: int = 28  # how far ahead clients can book, counting today
    private_hours: tuple[int, ...] = (8, 9, 10, 17)  # 1-on-1 lessons
    group_hours: tuple[int, ...] = (18,)  # groups of up to group_capacity
    group_capacity: int = 4

    def now(self) -> datetime:
        """The coach's local time, without an offset, like every time the app stores."""
        return datetime.now(ZoneInfo(self.timezone)).replace(tzinfo=None)

    @property
    def hosted(self) -> bool:
        """On Railway or a shared database, so it can be reached from outside, not a run on your own computer."""
        return bool(self.railway_environment) or not self.database_url.startswith("sqlite")

    @property
    def app_password_safe(self) -> bool:
        """A hosted app needs its own password. Nobody can sign in without one."""
        return not self.hosted or len(self.app_password) >= MIN_HOSTED_PASSWORD_LENGTH

    @property
    def test_tools(self) -> bool:
        if not self.enable_test_tools:
            return not self.hosted
        return self.enable_test_tools.lower() in ("true", "1", "yes", "on")
