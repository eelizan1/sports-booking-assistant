"""Storage on SQLite (default, a local file) or PostgreSQL (set DATABASE_URL).

Implements every repository Protocol in ports.py.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from sqlalchemy import create_engine, func, inspect, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from ..models import (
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
from .orm import Base, BookingRow, ClientRow, MessageRow, SlotRow, SwapRow, WaitlistRow

ACTIVE = (BookingStatus.HELD.value, BookingStatus.CONFIRMED.value)


def normalize_url(url: str) -> str:
    """Point postgres:// and postgresql:// URLs at the psycopg 3 driver."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def _slot(row: SlotRow) -> Slot:
    return Slot(row.id, row.starts_at, row.capacity, row.cancelled)


def _booking(row: BookingRow) -> Booking:
    return Booking(row.id, row.slot_id, row.phone, row.party_size, BookingStatus(row.status), row.hold_expires_at)


def _entry(row: WaitlistRow) -> WaitlistEntry:
    return WaitlistEntry(row.id, row.slot_id, row.phone, row.party_size, WaitlistStatus(row.status))


def _swap(row: SwapRow) -> SwapRequest:
    return SwapRequest(
        row.id,
        row.offered_booking_id,
        row.wanted_booking_id,
        row.offered_slot_id,
        row.wanted_slot_id,
        SwapStatus(row.status),
        row.expires_at,
    )


class SqlRepository:
    def __init__(self, database_url: str):
        url = normalize_url(database_url)
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        self._engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
        self._sessions = sessionmaker(bind=self._engine, expire_on_commit=False)
        Base.metadata.create_all(self._engine)
        self._add_missing_columns()

    def _add_missing_columns(self) -> None:
        """Demo-only upgrade for a database made by an older version (as in Juniper). Use Alembic in production."""
        inspector = inspect(self._engine)
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name not in existing and column.nullable:
                    col_type = column.type.compile(dialect=self._engine.dialect)
                    with self._engine.begin() as conn:
                        conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {column.name} {col_type}"))

    @contextmanager
    def _session(self) -> Iterator[Session]:
        with self._sessions.begin() as session:
            yield session

    def reset(self) -> None:
        Base.metadata.drop_all(self._engine)
        Base.metadata.create_all(self._engine)

    # ---- clients --------------------------------------------------------

    def get_or_create_client(self, phone: str) -> Client:
        with self._session() as s:
            row = s.scalar(select(ClientRow).where(ClientRow.phone == phone))
            if row is None:
                row = ClientRow(phone=phone)
                s.add(row)
            return Client(row.phone, row.name)

    def set_client_name(self, phone: str, name: str) -> Client:
        self.get_or_create_client(phone)
        with self._session() as s:
            s.execute(update(ClientRow).where(ClientRow.phone == phone).values(name=name))
        return Client(phone, name)

    def list_clients(self) -> list[Client]:
        with self._session() as s:
            return [Client(r.phone, r.name) for r in s.scalars(select(ClientRow).order_by(ClientRow.id))]

    # ---- slots ----------------------------------------------------------

    def ensure_slots(self, slots: list[tuple[datetime, int]]) -> None:
        with self._session() as s:
            existing = set(s.scalars(select(SlotRow.starts_at)))
            s.add_all(SlotRow(starts_at=at, capacity=cap) for at, cap in slots if at not in existing)

    def get_slot(self, slot_id: int) -> Slot:
        with self._session() as s:
            return _slot(s.get_one(SlotRow, slot_id))

    def slot_at(self, starts_at: datetime) -> Slot | None:
        with self._session() as s:
            row = s.scalar(select(SlotRow).where(SlotRow.starts_at == starts_at))
            return _slot(row) if row else None

    def list_slots(self, start: datetime, end: datetime) -> list[Slot]:
        with self._session() as s:
            rows = s.scalars(
                select(SlotRow).where(SlotRow.starts_at >= start, SlotRow.starts_at < end).order_by(SlotRow.starts_at)
            )
            return [_slot(r) for r in rows]

    def cancel_slots_on(self, day: date) -> list[Slot]:
        start = datetime.combine(day, datetime.min.time())
        with self._session() as s:
            rows = s.scalars(
                select(SlotRow).where(
                    SlotRow.starts_at >= start, SlotRow.starts_at < start + timedelta(days=1), ~SlotRow.cancelled
                )
            ).all()
            for row in rows:
                row.cancelled = True
            return [_slot(r) for r in rows]

    # ---- bookings -------------------------------------------------------

    def add_booking(self, slot_id: int, phone: str, party_size: int, hold_expires_at: datetime) -> Booking:
        with self._session() as s:
            row = BookingRow(
                slot_id=slot_id,
                phone=phone,
                party_size=party_size,
                status=BookingStatus.HELD.value,
                hold_expires_at=hold_expires_at,
            )
            s.add(row)
            s.flush()
            return _booking(row)

    def get_booking(self, booking_id: int) -> Booking | None:
        with self._session() as s:
            row = s.get(BookingRow, booking_id)
            return _booking(row) if row else None

    def set_booking_status(self, booking_id: int, status: BookingStatus) -> None:
        with self._session() as s:
            s.execute(update(BookingRow).where(BookingRow.id == booking_id).values(status=status.value))

    def move_booking(self, booking_id: int, slot_id: int) -> None:
        with self._session() as s:
            s.execute(update(BookingRow).where(BookingRow.id == booking_id).values(slot_id=slot_id))

    def seats_taken(self, slot_id: int) -> int:
        with self._session() as s:
            return s.scalar(
                select(func.coalesce(func.sum(BookingRow.party_size), 0)).where(
                    BookingRow.slot_id == slot_id, BookingRow.status.in_(ACTIVE)
                )
            )

    def active_bookings_for_slot(self, slot_id: int) -> list[Booking]:
        with self._session() as s:
            rows = s.scalars(
                select(BookingRow)
                .where(BookingRow.slot_id == slot_id, BookingRow.status.in_(ACTIVE))
                .order_by(BookingRow.id)
            )
            return [_booking(r) for r in rows]

    def upcoming_bookings_for(self, phone: str, now: datetime) -> list[Booking]:
        with self._session() as s:
            rows = s.scalars(
                select(BookingRow)
                .join(SlotRow, SlotRow.id == BookingRow.slot_id)
                .where(BookingRow.phone == phone, BookingRow.status.in_(ACTIVE), SlotRow.starts_at > now)
                .order_by(SlotRow.starts_at)
            )
            return [_booking(r) for r in rows]

    def expired_holds(self, now: datetime) -> list[Booking]:
        with self._session() as s:
            rows = s.scalars(
                select(BookingRow).where(
                    BookingRow.status == BookingStatus.HELD.value, BookingRow.hold_expires_at <= now
                )
            )
            return [_booking(r) for r in rows]

    # ---- waitlist -------------------------------------------------------

    def add_entry(self, slot_id: int, phone: str, party_size: int) -> WaitlistEntry:
        with self._session() as s:
            row = WaitlistRow(slot_id=slot_id, phone=phone, party_size=party_size, status=WaitlistStatus.WAITING.value)
            s.add(row)
            s.flush()
            return _entry(row)

    def waiting_entries(self, slot_id: int) -> list[WaitlistEntry]:
        with self._session() as s:
            rows = s.scalars(
                select(WaitlistRow)
                .where(WaitlistRow.slot_id == slot_id, WaitlistRow.status == WaitlistStatus.WAITING.value)
                .order_by(WaitlistRow.id)
            )
            return [_entry(r) for r in rows]

    def offered_entry_for(self, phone: str) -> WaitlistEntry | None:
        with self._session() as s:
            row = s.scalar(
                select(WaitlistRow)
                .where(WaitlistRow.phone == phone, WaitlistRow.status == WaitlistStatus.OFFERED.value)
                .order_by(WaitlistRow.id.desc())
                .limit(1)
            )
            return _entry(row) if row else None

    def set_entry_status(self, entry_id: int, status: WaitlistStatus) -> None:
        with self._session() as s:
            s.execute(update(WaitlistRow).where(WaitlistRow.id == entry_id).values(status=status.value))

    # ---- swap requests --------------------------------------------------

    def add_swap(self, offered: Booking, wanted: Booking, expires_at: datetime) -> SwapRequest:
        with self._session() as s:
            row = SwapRow(
                offered_booking_id=offered.id,
                wanted_booking_id=wanted.id,
                offered_slot_id=offered.slot_id,
                wanted_slot_id=wanted.slot_id,
                status=SwapStatus.PENDING.value,
                expires_at=expires_at,
            )
            s.add(row)
            s.flush()
            return _swap(row)

    def list_swaps(self, status: SwapStatus | None = None) -> list[SwapRequest]:
        query = select(SwapRow).order_by(SwapRow.id)
        if status:
            query = query.where(SwapRow.status == status.value)
        with self._session() as s:
            return [_swap(r) for r in s.scalars(query)]

    def close_swap(self, swap_id: int, status: SwapStatus) -> bool:
        with self._session() as s:
            return self._close_pending(s, swap_id, status)

    def accept_swap(self, swap: SwapRequest) -> bool:
        with self._sessions() as s:  # leaving without a commit rolls everything back
            exchanged = (
                self._close_pending(s, swap.id, SwapStatus.ACCEPTED)
                and self._move_if_unchanged(s, swap.offered_booking_id, swap.offered_slot_id, swap.wanted_slot_id)
                and self._move_if_unchanged(s, swap.wanted_booking_id, swap.wanted_slot_id, swap.offered_slot_id)
            )
            if exchanged:
                s.commit()
            return exchanged

    @staticmethod
    def _close_pending(s: Session, swap_id: int, status: SwapStatus) -> bool:
        pending = (SwapRow.id == swap_id, SwapRow.status == SwapStatus.PENDING.value)
        return s.execute(update(SwapRow).where(*pending).values(status=status.value)).rowcount == 1

    @staticmethod
    def _move_if_unchanged(s: Session, booking_id: int, from_slot_id: int, to_slot_id: int) -> bool:
        unchanged = (BookingRow.id == booking_id, BookingRow.slot_id == from_slot_id, BookingRow.status.in_(ACTIVE))
        return s.execute(update(BookingRow).where(*unchanged).values(slot_id=to_slot_id)).rowcount == 1

    # ---- messages -------------------------------------------------------

    def log_message(
        self, phone: str, direction: str, body: str, author: str | None = None, tools_used: str | None = None
    ) -> None:
        with self._session() as s:
            s.add(MessageRow(phone=phone, direction=direction, body=body, author=author, tools_used=tools_used))

    def conversation(self, phone: str) -> list[Message]:
        with self._session() as s:
            rows = s.scalars(select(MessageRow).where(MessageRow.phone == phone).order_by(MessageRow.id))
            return [Message(r.phone, r.direction, r.body, r.created_at, r.author, r.tools_used) for r in rows]
