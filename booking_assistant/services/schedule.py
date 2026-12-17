"""Turns the coach's set hours into concrete slots for the coming days."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from ..config import Settings


def build_slots(settings: Settings, start: date) -> list[tuple[datetime, int]]:
    slots = []
    for offset in range(settings.days_ahead):
        day = start + timedelta(days=offset)
        slots += [(datetime.combine(day, time(h)), 1) for h in settings.private_hours]
        slots += [(datetime.combine(day, time(h)), settings.group_capacity) for h in settings.group_hours]
    return sorted(slots)
