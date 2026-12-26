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

    # ---- actions ----------------------------------------------------------

    def request(self, offered: Booking, wanted_slot: Slot) -> SwapDetails:
        """Ask the client who holds wanted_slot to trade it for the offered booking's slot."""
        offered_slot = self._repo.get_slot(offered.slot_id)
        if offered_slot.type_id != wanted_slot.type_id:
            raise RuleError(
                f"Only lessons of the same type can be swapped, and these are a {templates.kind(offered_slot)} "
                f"and a {templates.kind(wanted_slot)}."
            )
        expires_at = self._expiry(offered_slot, wanted_slot)
        if expires_at <= self._clock():
            hours = self._coach_settings().swap_cutoff_hours
            raise RuleError(f"Swaps close {hours} hours before a lesson, and one of these lessons is too soon.")
        if self._has_pending(offered):
            raise RuleError(f"The lesson on {templates.when(offered_slot.starts_at)} already has an open swap request.")
        if self._repo.seats_taken(wanted_slot.id) + offered.party_size <= wanted_slot.capacity:
            raise RuleError(f"{templates.when(wanted_slot.starts_at)} has room, so reschedule instead of swapping.")

        wanted = self._choose_holder(offered, wanted_slot)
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

    def _expiry(self, *slots: Slot) -> datetime:
        settings = self._coach_settings()
        cutoff = timedelta(hours=settings.swap_cutoff_hours)
        answer_by = self._clock() + timedelta(hours=settings.swap_expiry_hours)
        return min(answer_by, *(s.starts_at - cutoff for s in slots))

    def _choose_holder(self, offered: Booking, wanted_slot: Slot) -> Booking:
        """The first booking in the slot that can swap. A group has several, so one no doesn't end it."""
        problem = "Nobody holds that time."
        for wanted in self._repo.active_bookings_for_slot(wanted_slot.id):
            if self._has_pending(wanted):
                problem = "That lesson already has an open swap request."
            elif self._was_declined(offered, wanted):
                problem = "The client with that lesson already declined this swap."
            elif not self._fits(offered, wanted):
                problem = "The swap doesn't fit: too many players, or a client would be booked twice at one time."
            else:
                return wanted
        raise RuleError(problem)

    def _has_pending(self, booking: Booking) -> bool:
        return any(
            booking.id in (s.offered_booking_id, s.wanted_booking_id) for s in self._repo.list_swaps(SwapStatus.PENDING)
        )

    def _was_declined(self, offered: Booking, wanted: Booking) -> bool:
        this_swap = (offered.id, wanted.id, offered.slot_id, wanted.slot_id)
        return any(
            this_swap == (s.offered_booking_id, s.wanted_booking_id, s.offered_slot_id, s.wanted_slot_id)
            for s in self._repo.list_swaps(SwapStatus.DECLINED)
        )

    def _still_possible(self, swap: SwapRequest) -> bool:
        offered = self._repo.get_booking(swap.offered_booking_id)
        wanted = self._repo.get_booking(swap.wanted_booking_id)
        return (
            offered.status == wanted.status == BookingStatus.CONFIRMED
            and (offered.slot_id, wanted.slot_id) == (swap.offered_slot_id, swap.wanted_slot_id)
            and self._fits(offered, wanted)
        )

    def _fits(self, offered: Booking, wanted: Booking) -> bool:
        return self._can_replace(offered, wanted) and self._can_replace(wanted, offered)

    def _can_replace(self, incoming: Booking, outgoing: Booking) -> bool:
        """Whether incoming's party can take outgoing's place in its slot."""
        others = [b for b in self._repo.active_bookings_for_slot(outgoing.slot_id) if b.id != outgoing.id]
        seats = sum(b.party_size for b in others) + incoming.party_size
        already_there = incoming.phone in {b.phone for b in others} | {outgoing.phone}
        return seats <= self._repo.get_slot(outgoing.slot_id).capacity and not already_there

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
