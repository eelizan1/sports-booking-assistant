"""The calendar: every slot with who booked it, how many wait for it, and its state."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ..models import Booking, Slot
from ..ports import Repository


@dataclass
class SlotView:
    slot: Slot
    bookings: list[Booking]
    waiting: int
    cancellations: int = 0  # bookings that were cancelled, by the client or for rain

    @property
    def seats_taken(self) -> int:
        return sum(b.party_size for b in self.bookings)

    @property
    def state(self) -> str:
        if self.slot.cancelled:
            return "cancelled"
        if not self.bookings:
            return "open"
        if self.seats_taken >= self.slot.capacity:
            return "full"
        return "booked"


class CalendarService:
    def __init__(self, repo: Repository):
        self._repo = repo

    def views(self, start: date, end: date) -> list[SlotView]:
        """Every slot from start to end (inclusive), except empty ones the coach took out of the schedule.

        Uses a fixed number of queries however many slots there are.
        """
        first = datetime.combine(start, datetime.min.time())
        slots = self._repo.list_slots(first, first + timedelta(days=(end - start).days + 1))
        ids = [s.id for s in slots]
        bookings = self._repo.active_bookings_by_slot(ids)
        waiting = self._repo.waiting_counts(ids)
        cancelled = self._repo.cancelled_counts(ids)
        views = [SlotView(s, bookings.get(s.id, []), waiting.get(s.id, 0), cancelled.get(s.id, 0)) for s in slots]
        return [v for v in views if v.bookings or not v.slot.off_schedule]


def week_of(day: date) -> list[date]:
    monday = day - timedelta(days=day.weekday())
    return [monday + timedelta(days=n) for n in range(7)]
