"""Database tables (SQLAlchemy). Written for PostgreSQL; runs on SQLite for local demos."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ClientRow(Base):
    """Anyone who has texted in. A new number becomes a client on its first text; the name comes later."""

    __tablename__ = "clients"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class CoachSettingsRow(Base):
    """One row: the coach's settings as JSON, always read and written whole."""

    __tablename__ = "coach_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[str] = mapped_column(Text)


class SlotRow(Base):
    """A lesson time. capacity 1 = private lesson, more = group. The type is null in databases from older versions."""

    __tablename__ = "slots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, unique=True)
    capacity: Mapped[int] = mapped_column(Integer)
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    type_id: Mapped[str | None] = mapped_column(String(40))
    type_name: Mapped[str | None] = mapped_column(String(40))
    off_schedule: Mapped[bool | None] = mapped_column(Boolean)


class BookingRow(Base):
    """status: confirmed -> cancelled"""

    __tablename__ = "bookings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("slots.id"))
    phone: Mapped[str] = mapped_column(String(20))
    party_size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))


class WaitlistRow(Base):
    """status: waiting -> offered -> closed"""

    __tablename__ = "waitlist"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("slots.id"))
    phone: Mapped[str] = mapped_column(String(20))
    party_size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))


class SwapRow(Base):
    """status: pending -> accepted | declined | expired"""

    __tablename__ = "swap_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offered_booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"))
    wanted_booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"))
    offered_slot_id: Mapped[int] = mapped_column(ForeignKey("slots.id"))
    wanted_slot_id: Mapped[int] = mapped_column(ForeignKey("slots.id"))
    status: Mapped[str] = mapped_column(String(20))
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class MessageRow(Base):
    """Every text in and out, so the demo can show each phone's conversation."""

    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone: Mapped[str] = mapped_column(String(20))
    direction: Mapped[str] = mapped_column(String(3))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)  # the coach's local time, like the rest of the app
    author: Mapped[str | None] = mapped_column(String(10))  # outgoing only: "agent" or "system"
    tools_used: Mapped[str | None] = mapped_column(Text)  # what the agent looked up before replying
