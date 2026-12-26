"""Texts that code sends on its own (coach alerts, waitlist offers, swaps, rain cancels, how to pay). The agents write the rest."""

from __future__ import annotations

from datetime import datetime

from .models import Slot


def when(value: datetime) -> str:
    return value.strftime("%a %b %d, %I:%M %p").replace(" 0", " ")


def kind(slot: Slot) -> str:
    """The lesson type inside a sentence: "Private lesson" loses its capital, "Cardio Tennis" and "VIP" keep theirs."""
    name = slot.type_name
    return name if any(c.isupper() for c in name[1:]) else name.lower()


HELP = "Text to book, reschedule or cancel a lesson, for example 'anything open this Friday?'"
ADMIN_HELP = "Ask about upcoming bookings, or call off a day for rain, for example 'rain cancel Saturday'."
AGENT_DOWN = "Sorry, I can't answer right now. The coach will text you back soon."


def no_slot(starts_at: datetime, open_slots: list[Slot]) -> str:
    if not open_slots:
        return f"Sorry, there's nothing open on {starts_at:%a %b %d}. Try another day?"
    times = ", ".join(f"{s.starts_at:%I:%M %p}".lstrip("0") for s in open_slots)
    return f"Sorry, {when(starts_at)} isn't available. Open that day: {times}."


def how_to_pay(venmo: str, zelle: str) -> str:
    """Empty when the coach has set neither."""
    ways = [f"{service} {handle}" for service, handle in (("Venmo", venmo), ("Zelle", zelle)) if handle]
    return f"To pay for your lesson, {' or '.join(ways)}" if ways else ""


def spot_open(slot: Slot) -> str:
    return f"A spot opened up for {when(slot.starts_at)}! Reply YES to grab it."


def rain_cancelled(slot: Slot) -> str:
    return f"Rain cancel: your lesson on {when(slot.starts_at)} is off. Text me to rebook."


def coach_new_booking(client: str, slot: Slot, players: int) -> str:
    who = f"{client} ({players} players)" if players > 1 else client
    return f"New booking: {who}, {kind(slot)} on {when(slot.starts_at)}."


def coach_cancelled(client: str, slot: Slot) -> str:
    return f"Cancelled: {client} cancelled the {kind(slot)} on {when(slot.starts_at)}."


def coach_rescheduled(client: str, old: Slot, new: Slot) -> str:
    return f"Rescheduled: {client} moved the {kind(old)} on {when(old.starts_at)} to the {kind(new)} on {when(new.starts_at)}."


def swap_requested(offered: Slot, wanted: Slot, expires_at: datetime) -> str:
    return (
        f"Swap request: another client would like to trade their {kind(offered)} on {when(offered.starts_at)} "
        f"for yours on {when(wanted.starts_at)}. Reply YES to swap or NO to keep your lesson. "
        f"This request expires {when(expires_at)}."
    )


def swap_declined(offered: Slot, wanted: Slot) -> str:
    return (
        f"Your swap request for {when(wanted.starts_at)} was declined. "
        f"You still have your {kind(offered)} on {when(offered.starts_at)}."
    )


def swap_confirmed(old: Slot, new: Slot) -> str:
    return f"Swap confirmed: your {kind(new)} is now on {when(new.starts_at)} instead of {when(old.starts_at)}."


def swap_expired(own: Slot, other: Slot) -> str:
    return (
        f"The swap request between your lesson on {when(own.starts_at)} and the one on {when(other.starts_at)} "
        "has expired. No swap was made."
    )


def coach_swapped(requester: str, offered: Slot, holder: str, wanted: Slot) -> str:
    return (
        f"Swap: {requester} and {holder} traded {kind(wanted)}s. {requester} is now on {when(wanted.starts_at)} "
        f"and {holder} is now on {when(offered.starts_at)}."
    )
