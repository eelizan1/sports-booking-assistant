"""Booking rules: book, cancel, reschedule, rain cancel. Swap rules are in swaps.py.

The agents call these through tools. Code decides every slot, seat and waitlist spot;
a RuleError explains why something isn't allowed, and the agent relays it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .. import templates
from ..coach_settings import CoachSettings
from ..errors import RuleError
from ..models import Booking, BookingStatus, Slot, WaitlistStatus
from ..ports import Repository, SmsSender
from .clients import client_name
from .swaps import SwapDetails, SwapService
from .waitlist import WaitlistChoice, WaitlistService


@dataclass
class BookResult:
    status: str  # "confirmed" or "waitlisted"
    slot: Slot


@dataclass
class TakenSlot:
    slot: Slot
    swap_for: list[Slot]  # the client's own lessons they could ask to trade for it
    waitlist: WaitlistChoice


@dataclass
class Availability:
    open: list[Slot]
    taken: list[TakenSlot]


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
        coach_phone: str,
        coach_settings: Callable[[], CoachSettings],
        clock: Callable[[], datetime] = datetime.now,
    ):
        self._repo = repo
        self._waitlist = waitlist
        self._swaps = swaps
        self._sms = sms
        self._coach_phone = coach_phone
        self.coach_settings = coach_settings
        self._clock = clock

    # ---- lookups ----------------------------------------------------------

    def open_slots(self, start: date, end: date, party_size: int = 1) -> list[Slot]:
        """Future, on offer, and with room for the party."""
        return self._split_by_room(start, end, party_size)[0]

    def availability(self, phone: str, start: date, end: date, party_size: int = 1) -> Availability:
        """The open slots, and the taken ones with what this client can do about each. Leaves out their own lessons."""
        open_slots, full = self._split_by_room(start, end, party_size)
        if not full:
            return Availability(open_slots, [])
        own = self.upcoming(phone)
        own_ids = {slot.id for _, slot in own}
        taken = [s for s in full if s.id not in own_ids]
        trades = self._swaps.tradable(own, taken)
        waitlists = self._waitlist.choices(taken, phone)
        return Availability(open_slots, [TakenSlot(s, trades.get(s.id, []), waitlists[s.id]) for s in taken])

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
            raise RuleError(f"This client already has {templates.when(slot.starts_at)} booked.")
        if self._confirm(slot, phone, party_size):
            return BookResult("confirmed", slot)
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
        old_slot = self._repo.get_slot(booking.slot_id)
        if not self._repo.move_booking(booking.id, new_slot.id):
            raise RuleError(f"{templates.when(new_slot.starts_at)} is full.")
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
        if not self._confirm(slot, phone, entry.party_size):
            raise RuleError(f"The spot for {templates.when(slot.starts_at)} was already taken.")
        return BookResult("confirmed", slot)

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

    # ---- helpers ----------------------------------------------------------

    def _slots_between(self, start: date, end: date) -> list[Slot]:
        first = datetime.combine(start, datetime.min.time())
        return self._repo.list_slots(first, first + timedelta(days=(end - start).days + 1))

    def _bookable_slot(self, starts_at: datetime) -> Slot:
        slot = self._repo.slot_at(starts_at)
        if slot is None or not slot.on_offer or starts_at <= self._clock():
            open_times = self.open_slots(starts_at.date(), starts_at.date())
            raise RuleError(templates.no_slot(starts_at, open_times))
        return slot

    def _split_by_room(self, start: date, end: date, party_size: int) -> tuple[list[Slot], list[Slot]]:
        """The future slots on offer that suit the party's size: those with room for it now, and those without."""
        now = self._clock()
        slots = [
            s for s in self._slots_between(start, end) if s.on_offer and s.starts_at > now and party_size <= s.capacity
        ]
        bookings = self._repo.active_bookings_by_slot([s.id for s in slots])
        with_room, full = [], []
        for slot in slots:
            seats_taken = sum(b.party_size for b in bookings.get(slot.id, []))
            (with_room if seats_taken + party_size <= slot.capacity else full).append(slot)
        return with_room, full

    def _confirm(self, slot: Slot, phone: str, party_size: int) -> bool:
        """Book the seats and text the coach. False if the seats are gone."""
        if self._repo.add_booking(slot.id, phone, party_size) is None:
            return False
        self._notify_coach(templates.coach_new_booking(self._client_name(phone), slot, party_size))
        return True

    def _notify_coach(self, text: str) -> None:
        self._sms.send(self._coach_phone, text)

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
