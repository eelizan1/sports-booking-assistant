"""Interfaces the services depend on. Adapters implement them (dependency inversion)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Protocol

from .coach_settings import CoachSettings, LessonType
from .models import (
    Booking,
    BookingStatus,
    Client,
    Message,
    Slot,
    SwapRequest,
    SwapStatus,
    WaitlistEntry,
    WaitlistStatus,
)


class ClientRepository(Protocol):
    def get_or_create_client(self, phone: str) -> Client: ...
    def set_client_name(self, phone: str, name: str) -> Client: ...
    def list_clients(self) -> list[Client]: ...


class CoachSettingsRepository(Protocol):
    def load_coach_settings(self) -> CoachSettings | None:
        """None until the coach saves for the first time."""

    def save_coach_settings(self, settings: CoachSettings) -> None: ...


class SlotRepository(Protocol):
    def sync_slots(
        self, now: datetime, planned: dict[datetime, LessonType], revise: Callable[[Slot, int], Slot]
    ) -> None:
        """Add the planned slots that don't exist yet, and store what revise(slot, seats taken) makes of the others."""

    def get_slot(self, slot_id: int) -> Slot: ...
    def slot_at(self, starts_at: datetime) -> Slot | None: ...
    def list_slots(self, start: datetime, end: datetime) -> list[Slot]: ...
    def cancel_slots_on(self, day: date) -> list[Slot]: ...


class BookingRepository(Protocol):
    def add_booking(self, slot_id: int, phone: str, party_size: int) -> Booking | None:
        """Book the seats if they are still free, checked and saved in one step. None if they are not."""

    def get_booking(self, booking_id: int) -> Booking | None: ...
    def set_booking_status(self, booking_id: int, status: BookingStatus) -> None: ...
    def move_booking(self, booking_id: int, slot_id: int) -> bool:
        """Move a booking if the new slot still has room, checked and saved in one step. False if not."""

    def seats_taken(self, slot_id: int) -> int: ...
    def active_bookings_for_slot(self, slot_id: int) -> list[Booking]: ...
    def active_bookings_by_slot(self, slot_ids: list[int]) -> dict[int, list[Booking]]: ...
    def cancelled_counts(self, slot_ids: list[int]) -> dict[int, int]:
        """How many bookings of each slot were cancelled. Slots without any are left out."""

    def upcoming_bookings_for(self, phone: str, now: datetime) -> list[Booking]: ...


class WaitlistRepository(Protocol):
    def add_entry(self, slot_id: int, phone: str, party_size: int) -> WaitlistEntry: ...
    def waiting_entries(self, slot_id: int) -> list[WaitlistEntry]: ...
    def waiting_entries_by_slot(self, slot_ids: list[int]) -> dict[int, list[WaitlistEntry]]: ...
    def waiting_counts(self, slot_ids: list[int]) -> dict[int, int]:
        """How many clients wait for each slot. Slots nobody waits for are left out."""

    def offered_entry_for(self, phone: str) -> WaitlistEntry | None: ...
    def set_entry_status(self, entry_id: int, status: WaitlistStatus) -> None: ...


class SwapRepository(Protocol):
    def add_swap(self, offered: Booking, wanted: Booking, expires_at: datetime) -> SwapRequest: ...
    def list_swaps(self, status: SwapStatus | None = None) -> list[SwapRequest]: ...
    def close_swap(self, swap_id: int, status: SwapStatus) -> bool:
        """Close a pending request. False if it was already closed."""

    def accept_swap(self, swap: SwapRequest) -> bool:
        """Accept a pending request and exchange the two slots, all or nothing. False if anything changed."""


class MessageLog(Protocol):
    def log_message(
        self, phone: str, direction: str, body: str, author: str | None = None, tools_used: str | None = None
    ) -> None: ...
    def conversation(self, phone: str) -> list[Message]: ...


class Repository(
    ClientRepository,
    CoachSettingsRepository,
    SlotRepository,
    BookingRepository,
    WaitlistRepository,
    SwapRepository,
    MessageLog,
    Protocol,
):
    """Everything the app stores. One Postgres class implements it."""


class SmsSender(Protocol):
    def send(self, to: str, body: str, author: str = "system", tools_used: str | None = None) -> None:
        """Text someone. author/tools_used are kept with the message for the agents' history."""
