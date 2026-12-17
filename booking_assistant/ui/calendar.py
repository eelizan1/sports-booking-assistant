"""Week calendar: what state each slot is in, and the HTML grid that shows it (no Streamlit here, so it's testable)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from html import escape

from ..models import Booking, BookingStatus, Slot

# state -> (legend label, CSS class). Colors live in theme.py.
STATES = {
    "open": "Open",
    "held": "Awaiting payment",
    "booked": "Booked",
    "full": "Full",
    "cancelled": "Cancelled",
}


@dataclass
class SlotView:
    slot: Slot
    bookings: list[Booking]
    waiting: int

    @property
    def seats_taken(self) -> int:
        return sum(b.party_size for b in self.bookings)

    @property
    def state(self) -> str:
        if self.slot.cancelled:
            return "cancelled"
        if not self.bookings:
            return "open"
        if any(b.status == BookingStatus.HELD for b in self.bookings):
            return "held"
        if self.seats_taken >= self.slot.capacity:
            return "full"
        return "booked"


def week_of(day: date) -> list[date]:
    monday = day - timedelta(days=day.weekday())
    return [monday + timedelta(days=n) for n in range(7)]


def legend_html() -> str:
    chips = "".join(f'<span class="chip {state}">{label}</span>' for state, label in STATES.items())
    return f'<div class="legend">{chips}</div>'


def week_html(days: list[date], views: list[SlotView], names: dict[str, str], today: date) -> str:
    columns = []
    for day in days:
        cards = "".join(_card(v, names) for v in views if v.slot.starts_at.date() == day)
        cards = cards or '<div class="empty">No lessons</div>'
        today_class = " today" if day == today else ""
        columns.append(
            f'<div class="day{today_class}"><div class="day-head"><span>{day:%a}</span>'
            f"<strong>{day.day}</strong></div>{cards}</div>"
        )
    return f'<div class="week">{"".join(columns)}</div>'


def _card(view: SlotView, names: dict[str, str]) -> str:
    slot = view.slot
    start = f"{slot.starts_at:%I:%M %p}".lstrip("0")
    kind = "Group" if slot.is_group else "Private"
    who = ", ".join(escape(names.get(b.phone, b.phone)) for b in view.bookings) or "Available"
    waiting = f'<div class="meta">+{view.waiting} waiting</div>' if view.waiting else ""
    return (
        f'<div class="card {view.state}"><div class="time">{start}</div>'
        f'<div class="meta">{kind} · {view.seats_taken}/{slot.capacity}</div>'
        f'<div class="who">{who}</div>{waiting}</div>'
    )
