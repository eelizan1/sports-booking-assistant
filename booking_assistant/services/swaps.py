"""Swap rules: a client offers their booked slot for one another client holds, and that client says yes or no.

No coach approval: a yes exchanges the two slots at once. A request expires after swap_expiry_hours, when either
lesson gets within swap_cutoff_hours, or when a change to either lesson makes the swap impossible.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .. import templates
from ..coach_settings import CoachSettings
from ..errors import RuleError
from ..models import Booking, BookingStatus, Slot, SwapRequest, SwapStatus
from ..ports import Repository, SmsSender
from .clients import client_name
from .waitlist import WaitlistService


@dataclass
class SwapDetails:
    request: SwapRequest
    requester: str  # phone of the client who asked
    holder: str  # phone of the client who was asked
    offered: Slot  # the requester's slot
    wanted: Slot  # the holder's slot


@dataclass
class _Snapshot:
    """What the swap rules look at, read once so that checking many swaps takes no more queries than checking one."""

    settings: CoachSettings
    bookings: dict[int, list[Booking]]  # active bookings by slot id
    swaps: list[SwapRequest]


class SwapService:
    def __init__(
        self,
        repo: Repository,
        waitlist: WaitlistService,
        sms: SmsSender,
        coach_phone: str,
        coach_settings: Callable[[], CoachSettings],
        clock: Callable[[], datetime] = datetime.now,
    ):
        self._repo = repo
        self._waitlist = waitlist
        self._sms = sms
        self._coach_phone = coach_phone
        self._coach_settings = coach_settings
        self._clock = clock

    # ---- lookups ----------------------------------------------------------

    def history(self) -> list[SwapDetails]:
        return [self._details(s) for s in self._repo.list_swaps()]

    def pending_for(self, phone: str) -> list[SwapDetails]:
        """Requests waiting for an answer that this client sent or received."""
        pending = [self._details(s) for s in self._repo.list_swaps(SwapStatus.PENDING)]
        return [d for d in pending if phone in (d.requester, d.holder)]

    def tradable(self, own: list[tuple[Booking, Slot]], wanted_slots: list[Slot]) -> dict[int, list[Slot]]:
        """For each wanted slot id, which of the client's own lessons they could ask to trade for it now."""
        if not own or not wanted_slots:
            return {}
        snapshot = self._snapshot([slot for _, slot in own] + wanted_slots)

        def allowed(booking: Booking, slot: Slot, wanted: Slot) -> bool:
            try:
                self._find_holder(booking, slot, wanted, snapshot)
            except RuleError:
                return False
            return True

        return {w.id: [slot for booking, slot in own if allowed(booking, slot, w)] for w in wanted_slots}

    # ---- actions ----------------------------------------------------------

    def request(self, offered: Booking, wanted_slot: Slot) -> SwapDetails:
        """Ask the client who holds wanted_slot to trade it for the offered booking's slot."""
        offered_slot = self._repo.get_slot(offered.slot_id)
        snapshot = self._snapshot([offered_slot, wanted_slot])
        wanted = self._find_holder(offered, offered_slot, wanted_slot, snapshot)
        expires_at = self._expiry(snapshot.settings, offered_slot, wanted_slot)
        details = self._details(self._repo.add_swap(offered, wanted, expires_at))
        self._sms.send(details.holder, templates.swap_requested(offered_slot, wanted_slot, expires_at))
        return details

    def respond(self, phone: str, accept: bool, starts_at: datetime | None = None) -> SwapDetails:
        """The asked client's answer. starts_at is their own lesson, needed only if they have several requests."""
        self.expire()
        details = self._received(phone, starts_at)
        if accept:
            self._accept(details)
        elif self._repo.close_swap(details.request.id, SwapStatus.DECLINED):
            self._sms.send(details.requester, templates.swap_declined(details.offered, details.wanted))
        return details

    def expire(self, as_of: datetime | None = None) -> None:
        """Close requests that ran out of time or can no longer happen. Runs on every inbound text."""
        now = as_of or self._clock()
        for swap in self._repo.list_swaps(SwapStatus.PENDING):
            if swap.expires_at > now and self._still_possible(swap):
                continue
            if self._repo.close_swap(swap.id, SwapStatus.EXPIRED):
                details = self._details(swap)
                self._sms.send(details.requester, templates.swap_expired(details.offered, details.wanted))
                self._sms.send(details.holder, templates.swap_expired(details.wanted, details.offered))

    # ---- helpers ----------------------------------------------------------

    def _accept(self, details: SwapDetails) -> None:
        if not self._repo.accept_swap(details.request):
            raise RuleError("One of the lessons just changed, so the swap could not be made.")
        offered, wanted = details.offered, details.wanted
        self._sms.send(details.requester, templates.swap_confirmed(offered, wanted))
        self._sms.send(details.holder, templates.swap_confirmed(wanted, offered))
        requester, holder = (client_name(self._repo, p) for p in (details.requester, details.holder))
        self._sms.send(self._coach_phone, templates.coach_swapped(requester, offered, holder, wanted))
        self._waitlist.leave(wanted, details.requester)
        self._waitlist.leave(offered, details.holder)
        for slot in (offered, wanted):  # groups: a smaller party may have left seats free
            self._waitlist.offer_freed_seats(slot)

    def _snapshot(self, slots: list[Slot]) -> _Snapshot:
        return _Snapshot(
            self._coach_settings(),
            self._repo.active_bookings_by_slot([s.id for s in slots]),
            self._repo.list_swaps(),
        )

    def _expiry(self, settings: CoachSettings, *slots: Slot) -> datetime:
        cutoff = timedelta(hours=settings.swap_cutoff_hours)
        answer_by = self._clock() + timedelta(hours=settings.swap_expiry_hours)
        return min(answer_by, *(s.starts_at - cutoff for s in slots))

    def _find_holder(self, offered: Booking, offered_slot: Slot, wanted_slot: Slot, snapshot: _Snapshot) -> Booking:
        """The booking to ask: the first in the wanted slot that can swap. A RuleError says why there is none.

        A group has several bookings, so one no doesn't end it.
        """
        if offered_slot.type_id != wanted_slot.type_id:
            raise RuleError(
                f"Only lessons of the same type can be swapped, and these are a {templates.kind(offered_slot)} "
                f"and a {templates.kind(wanted_slot)}."
            )
        if self._expiry(snapshot.settings, offered_slot, wanted_slot) <= self._clock():
            hours = snapshot.settings.swap_cutoff_hours
            raise RuleError(f"Swaps close {hours} hours before a lesson, and one of these lessons is too soon.")
        if _has_pending(offered, snapshot):
            raise RuleError(f"The lesson on {templates.when(offered_slot.starts_at)} already has an open swap request.")
        holders = snapshot.bookings.get(wanted_slot.id, [])
        if sum(b.party_size for b in holders) + offered.party_size <= wanted_slot.capacity:
            raise RuleError(f"{templates.when(wanted_slot.starts_at)} has room, so reschedule instead of swapping.")

        problem = "Nobody holds that time."
        for wanted in holders:
            if _has_pending(wanted, snapshot):
                problem = "That lesson already has an open swap request."
            elif _was_declined(offered, wanted, snapshot):
                problem = "The client with that lesson already declined this swap."
            elif not _fits(offered, offered_slot, wanted, wanted_slot, snapshot.bookings):
                problem = "The swap doesn't fit: too many players, or a client would be booked twice at one time."
            else:
                return wanted
        raise RuleError(problem)

    def _still_possible(self, swap: SwapRequest) -> bool:
        offered = self._repo.get_booking(swap.offered_booking_id)
        wanted = self._repo.get_booking(swap.wanted_booking_id)
        if not offered.status == wanted.status == BookingStatus.CONFIRMED:
            return False
        if (offered.slot_id, wanted.slot_id) != (swap.offered_slot_id, swap.wanted_slot_id):
            return False
        offered_slot, wanted_slot = self._repo.get_slot(offered.slot_id), self._repo.get_slot(wanted.slot_id)
        bookings = self._repo.active_bookings_by_slot([offered_slot.id, wanted_slot.id])
        return _fits(offered, offered_slot, wanted, wanted_slot, bookings)

    def _received(self, phone: str, starts_at: datetime | None) -> SwapDetails:
        received = [d for d in self.pending_for(phone) if d.holder == phone]
        if starts_at is not None:
            received = [d for d in received if d.wanted.starts_at == starts_at]
        if not received:
            raise RuleError("There is no open swap request for this client to answer.")
        if len(received) > 1:
            times = ", ".join(templates.when(d.wanted.starts_at) for d in received)
            raise RuleError(f"This client has swap requests for more than one lesson ({times}). Ask which one.")
        return received[0]

    def _details(self, swap: SwapRequest) -> SwapDetails:
        return SwapDetails(
            swap,
            self._repo.get_booking(swap.offered_booking_id).phone,
            self._repo.get_booking(swap.wanted_booking_id).phone,
            self._repo.get_slot(swap.offered_slot_id),
            self._repo.get_slot(swap.wanted_slot_id),
        )


def _has_pending(booking: Booking, snapshot: _Snapshot) -> bool:
    return any(
        s.status == SwapStatus.PENDING and booking.id in (s.offered_booking_id, s.wanted_booking_id)
        for s in snapshot.swaps
    )


def _was_declined(offered: Booking, wanted: Booking, snapshot: _Snapshot) -> bool:
    this_swap = (offered.id, wanted.id, offered.slot_id, wanted.slot_id)
    return any(
        s.status == SwapStatus.DECLINED
        and this_swap == (s.offered_booking_id, s.wanted_booking_id, s.offered_slot_id, s.wanted_slot_id)
        for s in snapshot.swaps
    )


def _fits(
    offered: Booking, offered_slot: Slot, wanted: Booking, wanted_slot: Slot, bookings: dict[int, list[Booking]]
) -> bool:
    def can_replace(incoming: Booking, outgoing: Booking, slot: Slot) -> bool:
        """Whether incoming's party can take outgoing's place in its slot."""
        others = [b for b in bookings.get(slot.id, []) if b.id != outgoing.id]
        seats = sum(b.party_size for b in others) + incoming.party_size
        already_there = incoming.phone in {b.phone for b in others} | {outgoing.phone}
        return seats <= slot.capacity and not already_there

    return can_replace(offered, wanted, wanted_slot) and can_replace(wanted, offered, offered_slot)
