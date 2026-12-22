"""Domain objects."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Literal


class BookingStatus(str, Enum):
    HELD = "held"
    CONFIRMED = "confirmed"
    EXPIRED = "expired"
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
    hold_expires_at: datetime | None = None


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
    phone: str
    direction: Literal["in", "out"]
    body: str
    created_at: datetime
    author: str | None = None  # outgoing only: "agent" (an agent's reply) or "system" (sent by code)
    tools_used: str | None = None  # the tools the agent called before this reply, e.g. "list_bookings(...)"
