"""Booking rules: holds, payment, cancel, reschedule, rain cancel, hold expiry. Swap rules are in swaps.py.

The agents call these through tools. Code decides every slot, seat, hold and payment;
a RuleError explains why something isn't allowed, and the agent relays it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .. import templates
from ..config import Settings
from ..errors import RuleError
from ..models import Booking, BookingStatus, Slot, WaitlistStatus
from ..ports import PaymentProvider, Repository, SmsSender
from .clients import client_name
from .swaps import SwapDetails, SwapService
from .waitlist import WaitlistService


@dataclass
class BookResult:
    status: str  # "held" (pay to confirm) or "waitlisted"
    slot: Slot
    payment_link: str | None = None
    hold_minutes: int | None = None


@dataclass
class SlotSummary:
    slot: Slot
    bookings: list[Booking]
    waiting: int


class BookingService:
    def __init__(
        self,
        repo: Repository,
        waitlist: WaitlistService,
        swaps: SwapService,
        sms: SmsSender,
        payments: PaymentProvider,
        settings: Settings,
        clock: Callable[[], datetime] = datetime.now,
    ):
        self._repo = repo
        self._waitlist = waitlist
        self._swaps = swaps
        self._sms = sms
        self._payments = payments
        self._settings = settings
        self._clock = clock

    # ---- lookups ----------------------------------------------------------

    def open_slots(self, start: date, end: date, party_size: int = 1) -> list[Slot]:
        """Future, not cancelled, and with room for the party."""
        return [
            s
            for s in self._slots_between(start, end)
            if not s.cancelled and s.starts_at > self._clock() and self._has_room(s, party_size)
        ]

    def upcoming(self, phone: str) -> list[tuple[Booking, Slot]]:
        bookings = self._repo.upcoming_bookings_for(phone, self._clock())
        return [(b, self._repo.get_slot(b.slot_id)) for b in bookings]

    def schedule(self, start: date, end: date) -> list[SlotSummary]:
        """Every slot in the range that has bookings, a waitlist, or was cancelled."""
        summaries = []
        for slot in self._slots_between(start, end):
            summary = SlotSummary(
                slot, self._repo.active_bookings_for_slot(slot.id), len(self._repo.waiting_entries(slot.id))
            )
            if slot.cancelled or summary.bookings or summary.waiting:
                summaries.append(summary)
        return summaries

    # ---- client actions ---------------------------------------------------

    def book(self, phone: str, starts_at: datetime, party_size: int) -> BookResult:
        slot = self._bookable_slot(starts_at)
        if party_size > slot.capacity:
            raise RuleError(f"{templates.when(slot.starts_at)} is a {templates.kind(slot)} for up to {slot.capacity}.")
        if any(b.slot_id == slot.id for b, _ in self.upcoming(phone)):
            raise RuleError(f"This client already has {templates.when(slot.starts_at)} booked or held.")
        if self._has_room(slot, party_size):
            return self._hold(slot, phone, party_size)
        if self._waitlist.join(slot, phone, party_size):
            return BookResult("waitlisted", slot)
        raise RuleError(f"{templates.when(slot.starts_at)} and its waitlist are full.")

    def reschedule(
        self, phone: str, new_starts_at: datetime, current_starts_at: datetime | None = None
    ) -> tuple[Slot, Slot]:
        booking = self._find_booking(phone, current_starts_at)
        new_slot = self._bookable_slot(new_starts_at)
        if booking.party_size > new_slot.capacity:
            raise RuleError(
                f"{templates.when(new_slot.starts_at)} is a {templates.kind(new_slot)} for up to {new_slot.capacity}."
            )
        if not self._has_room(new_slot, booking.party_size):
            raise RuleError(f"{templates.when(new_slot.starts_at)} is full.")
        old_slot = self._repo.get_slot(booking.slot_id)
        self._repo.move_booking(booking.id, new_slot.id)
        self._notify_coach(templates.coach_rescheduled(self._client_name(phone), old_slot, new_slot))
        self._waitlist.offer_freed_seats(old_slot)
        self.expire_swaps()  # an open swap request for the moved lesson can't happen anymore
        return old_slot, new_slot

    def cancel(self, phone: str, starts_at: datetime | None = None) -> Slot:
        booking = self._find_booking(phone, starts_at)
        self._repo.set_booking_status(booking.id, BookingStatus.CANCELLED)
        slot = self._repo.get_slot(booking.slot_id)
        self._notify_coach(templates.coach_cancelled(self._client_name(phone), slot))
        self._waitlist.offer_freed_seats(slot)
        self.expire_swaps()
        return slot

    def accept_offer(self, phone: str) -> BookResult:
        entry = self._repo.offered_entry_for(phone)
        if entry is None:
            raise RuleError("There is no open waitlist spot offered to this client right now.")
        self._repo.set_entry_status(entry.id, WaitlistStatus.CLOSED)
        slot = self._repo.get_slot(entry.slot_id)
        if slot.cancelled or not self._has_room(slot, entry.party_size):
            raise RuleError(f"The spot for {templates.when(slot.starts_at)} was already taken.")
        return self._hold(slot, phone, entry.party_size)

    # ---- swaps ------------------------------------------------------------

    def request_swap(
        self, phone: str, wanted_starts_at: datetime, offered_starts_at: datetime | None = None
    ) -> SwapDetails:
        self.expire_swaps()
        offered = self._find_booking(phone, offered_starts_at)
        return self._swaps.request(offered, self._bookable_slot(wanted_starts_at))

    def respond_to_swap(self, phone: str, accept: bool, starts_at: datetime | None = None) -> SwapDetails:
        return self._swaps.respond(phone, accept, starts_at)

    def expire_swaps(self, as_of: datetime | None = None) -> None:
        self._swaps.expire(as_of)

    def pending_swaps(self, phone: str) -> list[SwapDetails]:
        return self._swaps.pending_for(phone)

    def swap_history(self) -> list[SwapDetails]:
        return self._swaps.history()

    # ---- coach actions ----------------------------------------------------

    def rain_cancel(self, start: date, end: date) -> int:
        """Cancel every lesson in the range and text each client. Returns how many clients were texted."""
        texted = 0
        for day in _days(start, end):
            for slot in self._repo.cancel_slots_on(day):
                for booking in self._repo.active_bookings_for_slot(slot.id):
                    self._repo.set_booking_status(booking.id, BookingStatus.CANCELLED)
                    self._sms.send(booking.phone, templates.rain_cancelled(slot))
                    texted += 1
                self._waitlist.close_all(slot)
        self.expire_swaps()
        return texted

    # ---- system events ----------------------------------------------------

    def confirm_payment(self, booking_id: int) -> str:
        """Called when the client pays through the link (a webhook in production)."""
        self.expire_holds()
        booking = self._repo.get_booking(booking_id)
        if booking is None or booking.status == BookingStatus.EXPIRED:
            return templates.HOLD_EXPIRED if booking else templates.PAYMENT_NOT_FOUND
        if booking.status != BookingStatus.HELD:
            return templates.PAYMENT_NOT_FOUND
        self._repo.set_booking_status(booking.id, BookingStatus.CONFIRMED)
        slot = self._repo.get_slot(booking.slot_id)
        self._sms.send(booking.phone, templates.confirmed(slot))
        self._notify_coach(templates.coach_paid(self._client_name(booking.phone), slot))
        return templates.PAYMENT_RECEIVED

    def expire_holds(self, as_of: datetime | None = None) -> None:
        """Release unpaid holds. Runs before every message, so no background job is needed."""
        for booking in self._repo.expired_holds(as_of or self._clock()):
            self._repo.set_booking_status(booking.id, BookingStatus.EXPIRED)
            slot = self._repo.get_slot(booking.slot_id)
            self._sms.send(booking.phone, templates.hold_expired(slot))
            self._notify_coach(templates.coach_hold_expired(self._client_name(booking.phone), slot))
            self._waitlist.offer_freed_seats(slot)

    # ---- helpers ----------------------------------------------------------

    def _slots_between(self, start: date, end: date) -> list[Slot]:
        first = datetime.combine(start, datetime.min.time())
        return self._repo.list_slots(first, first + timedelta(days=(end - start).days + 1))

    def _bookable_slot(self, starts_at: datetime) -> Slot:
        slot = self._repo.slot_at(starts_at)
        if slot is None or slot.cancelled or starts_at <= self._clock():
            open_times = self.open_slots(starts_at.date(), starts_at.date())
            raise RuleError(templates.no_slot(starts_at, open_times))
        return slot

    def _has_room(self, slot: Slot, party_size: int) -> bool:
        return self._repo.seats_taken(slot.id) + party_size <= slot.capacity

    def _hold(self, slot: Slot, phone: str, party_size: int) -> BookResult:
        minutes = self._settings.hold_minutes
        booking = self._repo.add_booking(slot.id, phone, party_size, self._clock() + timedelta(minutes=minutes))
        self._notify_coach(templates.coach_new_hold(self._client_name(phone), slot, party_size, minutes))
        return BookResult("held", slot, self._payments.create_link(booking), minutes)

    def _notify_coach(self, text: str) -> None:
        self._sms.send(self._settings.coach_phone, text)

    def _client_name(self, phone: str) -> str:
        return client_name(self._repo, phone)

    def _find_booking(self, phone: str, starts_at: datetime | None) -> Booking:
        upcoming = self.upcoming(phone)
        if not upcoming:
            raise RuleError("This client has no upcoming lessons.")
        if starts_at is None:
            if len(upcoming) > 1:
                times = ", ".join(templates.when(s.starts_at) for _, s in upcoming)
                raise RuleError(f"This client has more than one upcoming lesson ({times}). Ask which one.")
            return upcoming[0][0]
        for booking, slot in upcoming:
            if slot.starts_at == starts_at:
                return booking
        raise RuleError(f"This client has no lesson at {templates.when(starts_at)}.")


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]
