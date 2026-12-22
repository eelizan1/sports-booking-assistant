"""Settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _env(name: str, default: str):
    return field(default_factory=lambda: os.getenv(name, default))


@dataclass(frozen=True)
class Settings:
    # A local SQLite file unless DATABASE_URL points at PostgreSQL.
    database_url: str = _env("DATABASE_URL", f"sqlite:///{ROOT / 'booking.db'}")
    model: str = _env("BOOKING_MODEL", "claude-opus-5-5")
    effort: str = _env("BOOKING_EFFORT", "medium")
    app_url: str = _env("APP_URL", "http://localhost:8501")
    coach_phone: str = _env("COACH_PHONE", "+15550000000")

    # Clients loaded into a fresh demo database. New numbers that text in become clients too.
    demo_clients: tuple[tuple[str, str], ...] = (
        ("Alice", "+15550000001"),
        ("Bob", "+15550000002"),
        ("Cara", "+15550000003"),
        ("Dan", "+15550000004"),
    )

    hold_minutes: int = 15
    waitlist_max: int = 3
    swap_expiry_hours: int = 24  # how long the other client has to answer a swap request
    booking_threshold_hours: int = 24  # swaps close this long before either lesson starts
    days_ahead: int = 7
    private_hours: tuple[int, ...] = (8, 9, 10, 17)  # 1-on-1 lessons
    group_hours: tuple[int, ...] = (18,)  # groups of up to group_capacity
    group_capacity: int = 4
