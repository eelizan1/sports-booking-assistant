"""Domain objects."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Literal


class BookingStatus(str, Enum):
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


class WaitlistStatus(str, Enum):
    WAITING = "waiting"
    OFFERED = "offered"
    CLOSED = "closed"


class SwapStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"


@dataclass
class Client:
    phone: str
    name: str | None = None


@dataclass
class Slot:
    id: int
    starts_at: datetime
    capacity: int
    cancelled: bool = False
    type_id: str = "private"
    type_name: str = "Private lesson"
    off_schedule: bool = False  # no longer in the coach's hours: takes no new bookings, but keeps those it has

    @property
    def on_offer(self) -> bool:
        return not self.cancelled and not self.off_schedule

    @property
    def is_group(self) -> bool:
        return self.capacity > 1


@dataclass
class Booking:
    id: int
    slot_id: int
    phone: str
    party_size: int
    status: BookingStatus


@dataclass
class WaitlistEntry:
    id: int
    slot_id: int
    phone: str
    party_size: int
    status: WaitlistStatus


@dataclass
class SwapRequest:
    """One client offers their booked slot for a slot another client holds."""

    id: int
    offered_booking_id: int  # the requester's booking
    wanted_booking_id: int  # the other client's booking
    offered_slot_id: int  # the slots as they were when the swap was requested
    wanted_slot_id: int
    status: SwapStatus
    expires_at: datetime


@dataclass
class Message:
    id: int
    phone: str
    direction: Literal["in", "out"]
    body: str
    created_at: datetime
    author: str | None = None  # outgoing only: "agent" (an agent's reply) or "system" (sent by code)
    tools_used: str | None = None  # the tools the agent called before this reply, e.g. "list_bookings(...)"
