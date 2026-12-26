"""Storage on SQLite (default, a local file) or PostgreSQL (set DATABASE_URL).

Implements every repository Protocol in ports.py.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from sqlalchemy import create_engine, delete, func, inspect, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from ..coach_settings import GROUP, PRIVATE, CoachSettings, LessonType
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
from .orm import Base, BookingRow, ClientRow, CoachSettingsRow, MessageRow, SlotRow, SwapRow, WaitlistRow

CONFIRMED = BookingStatus.CONFIRMED.value
SETTINGS_ID = 1


def normalize_url(url: str) -> str:
    """Point postgres:// and postgresql:// URLs at the psycopg 3 driver."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def _slot(row: SlotRow) -> Slot:
    group = row.capacity > 1
    return Slot(
        row.id,
        row.starts_at,
        row.capacity,
        row.cancelled,
        row.type_id or (GROUP if group else PRIVATE),
        row.type_name or ("Group lesson" if group else "Private lesson"),
        bool(row.off_schedule),
    )


def _booking(row: BookingRow) -> Booking:
    return Booking(row.id, row.slot_id, row.phone, row.party_size, BookingStatus(row.status))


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
    def __init__(self, database_url: str, clock: Callable[[], datetime] = datetime.now):
        self._clock = clock
        url = normalize_url(database_url)
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        self._engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
        self._sessions = sessionmaker(bind=self._engine, expire_on_commit=False)
        Base.metadata.create_all(self._engine)
        self._add_missing_columns()
        self._convert_payment_statuses()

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

    def _convert_payment_statuses(self) -> None:
        """Demo-only upgrade from the version with payment holds: a held spot is now simply booked."""
        with self._session() as s:
            for old, new in (("held", BookingStatus.CONFIRMED), ("expired", BookingStatus.CANCELLED)):
                s.execute(update(BookingRow).where(BookingRow.status == old).values(status=new.value))

    @contextmanager
    def _session(self) -> Iterator[Session]:
        with self._sessions.begin() as session:
            yield session

    def reset(self) -> None:
        """Delete every row in one step, so the dashboard can keep reading meanwhile."""
        with self._session() as s:
            for table in reversed(Base.metadata.sorted_tables):
                s.execute(delete(table))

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

    # ---- the coach's settings --------------------------------------------

    def load_coach_settings(self) -> CoachSettings | None:
        with self._session() as s:
            row = s.get(CoachSettingsRow, SETTINGS_ID)
            return CoachSettings.model_validate_json(row.data) if row else None

    def save_coach_settings(self, settings: CoachSettings) -> None:
        with self._session() as s:
            s.merge(CoachSettingsRow(id=SETTINGS_ID, data=settings.model_dump_json()))

    # ---- slots ----------------------------------------------------------

    def sync_slots(
        self, now: datetime, planned: dict[datetime, LessonType], revise: Callable[[Slot, int], Slot]
    ) -> None:
        with self._session() as s:
            rows = s.scalars(select(SlotRow).where(SlotRow.starts_at > now).order_by(SlotRow.id)).all()
            taken = self._seats_by_slot(s, now)
            for row in rows:
                slot = _slot(row)
                if revise(slot, taken.get(slot.id, 0)) != slot:
                    self._revise(s, slot, revise)
            existing = {row.starts_at for row in rows}
            s.add_all(
                SlotRow(starts_at=at, capacity=t.capacity, cancelled=False, type_id=t.id, type_name=t.name)
                for at, t in planned.items()
                if at > now and at not in existing
            )

    def _revise(self, s: Session, slot: Slot, revise: Callable[[Slot, int], Slot]) -> None:
        """Count the seats again under the lock, in case someone just booked."""
        if not self._lock_slot(s, slot.id):
            return
        new = revise(slot, self._seats_taken(s, slot.id))
        s.execute(
            update(SlotRow)
            .where(SlotRow.id == slot.id)
            .values(capacity=new.capacity, type_id=new.type_id, type_name=new.type_name, off_schedule=new.off_schedule)
        )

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

    def add_booking(self, slot_id: int, phone: str, party_size: int) -> Booking | None:
        with self._session() as s:
            if not self._lock_with_room(s, slot_id, party_size):
                return None
            row = BookingRow(slot_id=slot_id, phone=phone, party_size=party_size, status=CONFIRMED)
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

    def move_booking(self, booking_id: int, slot_id: int) -> bool:
        with self._session() as s:
            booking = s.get_one(BookingRow, booking_id)
            return self._lock_with_room(s, slot_id, booking.party_size) and self._move_if_unchanged(
                s, booking_id, booking.slot_id, slot_id
            )

    def seats_taken(self, slot_id: int) -> int:
        with self._session() as s:
            return self._seats_taken(s, slot_id)

    def active_bookings_for_slot(self, slot_id: int) -> list[Booking]:
        with self._session() as s:
            rows = s.scalars(
                select(BookingRow)
                .where(BookingRow.slot_id == slot_id, BookingRow.status == CONFIRMED)
                .order_by(BookingRow.id)
            )
            return [_booking(r) for r in rows]

    def active_bookings_by_slot(self, slot_ids: list[int]) -> dict[int, list[Booking]]:
        with self._session() as s:
            rows = s.scalars(
                select(BookingRow)
                .where(BookingRow.slot_id.in_(slot_ids), BookingRow.status == CONFIRMED)
                .order_by(BookingRow.id)
            )
            by_slot: dict[int, list[Booking]] = {}
            for row in rows:
                by_slot.setdefault(row.slot_id, []).append(_booking(row))
            return by_slot

    def cancelled_counts(self, slot_ids: list[int]) -> dict[int, int]:
        with self._session() as s:
            rows = s.execute(
                select(BookingRow.slot_id, func.count())
                .where(BookingRow.slot_id.in_(slot_ids), BookingRow.status == BookingStatus.CANCELLED.value)
                .group_by(BookingRow.slot_id)
            )
            return {slot_id: count for slot_id, count in rows}

    def upcoming_bookings_for(self, phone: str, now: datetime) -> list[Booking]:
        with self._session() as s:
            rows = s.scalars(
                select(BookingRow)
                .join(SlotRow, SlotRow.id == BookingRow.slot_id)
                .where(BookingRow.phone == phone, BookingRow.status == CONFIRMED, SlotRow.starts_at > now)
                .order_by(SlotRow.starts_at)
            )
            return [_booking(r) for r in rows]

    @staticmethod
    def _seats_taken(s: Session, slot_id: int) -> int:
        return s.scalar(
            select(func.coalesce(func.sum(BookingRow.party_size), 0)).where(
                BookingRow.slot_id == slot_id, BookingRow.status == CONFIRMED
            )
        )

    @staticmethod
    def _seats_by_slot(s: Session, after: datetime) -> dict[int, int]:
        rows = s.execute(
            select(BookingRow.slot_id, func.sum(BookingRow.party_size))
            .join(SlotRow, SlotRow.id == BookingRow.slot_id)
            .where(BookingRow.status == CONFIRMED, SlotRow.starts_at > after)
            .group_by(BookingRow.slot_id)
        )
        return {slot_id: seats for slot_id, seats in rows}

    @staticmethod
    def _lock_slot(s: Session, slot_id: int) -> bool:
        """Lock the slot until the transaction ends, so two clients can't both take the last seat.

        A no-change UPDATE, because SQLite has no SELECT ... FOR UPDATE. False if the slot is cancelled.
        """
        slot = (SlotRow.id == slot_id, ~SlotRow.cancelled)
        return s.execute(update(SlotRow).where(*slot).values(capacity=SlotRow.capacity)).rowcount == 1

    def _lock_with_room(self, s: Session, slot_id: int, party_size: int) -> bool:
        """Lock the slot and check that a new booking fits. A slot taken out of the schedule has no room."""
        if not self._lock_slot(s, slot_id):
            return False
        slot = s.get_one(SlotRow, slot_id, populate_existing=True)
        return not slot.off_schedule and self._seats_taken(s, slot_id) + party_size <= slot.capacity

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

    def waiting_entries_by_slot(self, slot_ids: list[int]) -> dict[int, list[WaitlistEntry]]:
        with self._session() as s:
            rows = s.scalars(
                select(WaitlistRow)
                .where(WaitlistRow.slot_id.in_(slot_ids), WaitlistRow.status == WaitlistStatus.WAITING.value)
                .order_by(WaitlistRow.id)
            )
            by_slot: dict[int, list[WaitlistEntry]] = {}
            for row in rows:
                by_slot.setdefault(row.slot_id, []).append(_entry(row))
            return by_slot

    def waiting_counts(self, slot_ids: list[int]) -> dict[int, int]:
        with self._session() as s:
            rows = s.execute(
                select(WaitlistRow.slot_id, func.count())
                .where(WaitlistRow.slot_id.in_(slot_ids), WaitlistRow.status == WaitlistStatus.WAITING.value)
                .group_by(WaitlistRow.slot_id)
            )
            return {slot_id: count for slot_id, count in rows}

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
            slot_ids = (swap.offered_slot_id, swap.wanted_slot_id)
            exchanged = (
                all(self._lock_slot(s, slot_id) for slot_id in sorted(slot_ids))
                and self._close_pending(s, swap.id, SwapStatus.ACCEPTED)
                and self._move_if_unchanged(s, swap.offered_booking_id, swap.offered_slot_id, swap.wanted_slot_id)
                and self._move_if_unchanged(s, swap.wanted_booking_id, swap.wanted_slot_id, swap.offered_slot_id)
                and all(self._seats_taken(s, i) <= s.get_one(SlotRow, i).capacity for i in slot_ids)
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
        unchanged = (BookingRow.id == booking_id, BookingRow.slot_id == from_slot_id, BookingRow.status == CONFIRMED)
        return s.execute(update(BookingRow).where(*unchanged).values(slot_id=to_slot_id)).rowcount == 1

    # ---- messages -------------------------------------------------------

    def log_message(
        self, phone: str, direction: str, body: str, author: str | None = None, tools_used: str | None = None
    ) -> None:
        with self._session() as s:
            s.add(
                MessageRow(
                    phone=phone,
                    direction=direction,
                    body=body,
                    created_at=self._clock(),
                    author=author,
                    tools_used=tools_used,
                )
            )

    def conversation(self, phone: str) -> list[Message]:
        with self._session() as s:
            rows = s.scalars(select(MessageRow).where(MessageRow.phone == phone).order_by(MessageRow.id))
            return [Message(r.id, r.phone, r.direction, r.body, r.created_at, r.author, r.tools_used) for r in rows]
