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
class Message:
    phone: str
    direction: Literal["in", "out"]
    body: str
    created_at: datetime
    author: str | None = None  # outgoing only: "agent" (an agent's reply) or "system" (sent by code)
    tools_used: str | None = None  # the tools the agent called before this reply, e.g. "list_bookings(...)"
