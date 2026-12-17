"""Texts that code sends on its own (payment, waitlist offers, expiry, rain cancels). The agents write the rest."""

from __future__ import annotations

from datetime import datetime

from .models import Slot


def when(value: datetime) -> str:
    return value.strftime("%a %b %d, %I:%M %p").replace(" 0", " ")


def kind(slot: Slot) -> str:
    return "group lesson" if slot.is_group else "private lesson"


HELP = "Text to book, reschedule or cancel a lesson, for example 'anything open this Friday?'"
ADMIN_HELP = "Ask about upcoming bookings, or call off a day for rain, for example 'rain cancel Saturday'."
AGENT_DOWN = "Sorry, I can't answer right now. The coach will text you back soon."
PAYMENT_NOT_FOUND = "That payment link isn't valid anymore."
HOLD_EXPIRED = "That hold expired before payment, so the spot was released."
PAYMENT_RECEIVED = "Payment received. Thank you!"


def no_slot(starts_at: datetime, open_slots: list[Slot]) -> str:
    if not open_slots:
        return f"Sorry, there's nothing open on {starts_at:%a %b %d}. Try another day?"
    times = ", ".join(f"{s.starts_at:%I:%M %p}".lstrip("0") for s in open_slots)
    return f"Sorry, {when(starts_at)} isn't available. Open that day: {times}."


def confirmed(slot: Slot) -> str:
    return f"You're booked: {kind(slot)} on {when(slot.starts_at)}. See you on the court!"


def spot_open(slot: Slot) -> str:
    return f"A spot opened up for {when(slot.starts_at)}! Reply YES to grab it."


def hold_expired(slot: Slot) -> str:
    return f"Your hold for {when(slot.starts_at)} expired, so the spot was released."


def rain_cancelled(slot: Slot) -> str:
    return f"Rain cancel: your lesson on {when(slot.starts_at)} is off. Text me to rebook."


def coach_new_hold(client: str, slot: Slot, players: int, minutes: int) -> str:
    who = f"{client} ({players} players)" if players > 1 else client
    return f"New booking: {who}, {kind(slot)} on {when(slot.starts_at)}. Waiting for payment ({minutes} min hold)."


def coach_paid(client: str, slot: Slot) -> str:
    return f"Paid: {client} is confirmed for the {kind(slot)} on {when(slot.starts_at)}."


def coach_cancelled(client: str, slot: Slot) -> str:
    return f"Cancelled: {client} cancelled the {kind(slot)} on {when(slot.starts_at)}."


def coach_rescheduled(client: str, old: Slot, new: Slot) -> str:
    return f"Rescheduled: {client} moved the {kind(old)} on {when(old.starts_at)} to the {kind(new)} on {when(new.starts_at)}."


def coach_hold_expired(client: str, slot: Slot) -> str:
    return f"Unpaid: {client}'s hold on the {kind(slot)} on {when(slot.starts_at)} expired, so the spot is open again."
