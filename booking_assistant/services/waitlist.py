"""Waitlist rules: who can join, and who gets offered a freed spot."""

from __future__ import annotations

from collections.abc import Callable

from .. import templates
from ..coach_settings import CoachSettings
from ..models import Slot, WaitlistStatus
from ..ports import BookingRepository, SmsSender, WaitlistRepository


class WaitlistService:
    def __init__(
        self,
        waitlist: WaitlistRepository,
        bookings: BookingRepository,
        sms: SmsSender,
        coach_settings: Callable[[], CoachSettings],
    ):
        self._waitlist = waitlist
        self._bookings = bookings
        self._sms = sms
        self._coach_settings = coach_settings

    def join(self, slot: Slot, phone: str, party_size: int) -> bool:
        if len(self._waitlist.waiting_entries(slot.id)) >= self._coach_settings().waitlist_max:
            return False
        self._waitlist.add_entry(slot.id, phone, party_size)
        return True

    def leave(self, slot: Slot, phone: str) -> None:
        for entry in self._waitlist.waiting_entries(slot.id):
            if entry.phone == phone:
                self._waitlist.set_entry_status(entry.id, WaitlistStatus.CLOSED)

    def offer_freed_seats(self, slot: Slot) -> None:
        """Text waiting clients, first come first served, while their party still fits."""
        if not slot.on_offer:
            return
        free = slot.capacity - self._bookings.seats_taken(slot.id)
        for entry in self._waitlist.waiting_entries(slot.id):
            if free <= 0:
                break
            if entry.party_size <= free:
                self._waitlist.set_entry_status(entry.id, WaitlistStatus.OFFERED)
                self._sms.send(entry.phone, templates.spot_open(slot))
                free -= entry.party_size

    def close_all(self, slot: Slot) -> None:
        for entry in self._waitlist.waiting_entries(slot.id):
            self._waitlist.set_entry_status(entry.id, WaitlistStatus.CLOSED)
