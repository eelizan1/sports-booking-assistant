"""What the API accepts and returns. Times are the coach's local time, without an offset."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from ..phone import normalize_phone

MAX_TEXT_LENGTH = 1600


def _phone(value: str) -> str:
    phone = normalize_phone(value)
    if not 8 <= len(phone) - 1 <= 15:  # E.164 allows up to 15 digits
        raise ValueError("not a phone number")
    return phone


Phone = Annotated[str, Field(max_length=40), AfterValidator(_phone)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TEXT_LENGTH)]


class LoginBody(BaseModel):
    password: str = Field(max_length=500)


class TextBody(BaseModel):
    phone: Phone
    text: Text


class ResetBody(BaseModel):
    confirm: Literal["delete everything"]  # spelled out, so that no other request can do it by accident


class SessionOut(BaseModel):
    signed_in: bool
    test_tools: bool = False


class PersonOut(BaseModel):
    phone: str
    name: str | None


class SlotClientOut(PersonOut):
    players: int


class SlotOut(BaseModel):
    id: int
    starts_at: datetime
    lesson_type: str
    group: bool
    capacity: int
    seats_taken: int
    state: Literal["open", "booked", "full", "cancelled"]
    clients: list[SlotClientOut]
    waiting: int
    cancellations: int
    off_schedule: bool  # booked, but outside the coach's current hours


class SwapOut(BaseModel):
    id: int
    requester: PersonOut
    holder: PersonOut
    offered_at: datetime
    wanted_at: datetime
    lesson_type: str
    status: Literal["pending", "accepted", "declined", "expired"]
    expires_at: datetime


class DashboardOut(BaseModel):
    now: datetime
    days_ahead: int
    coach_phone: str
    clients: list[PersonOut]
    slots: list[SlotOut]
    swaps: list[SwapOut]  # newest first


class MessageOut(BaseModel):
    id: int
    direction: Literal["in", "out"]
    automatic: bool  # sent by code (an alert or an offer), not written by an agent
    body: str
    sent_at: datetime
