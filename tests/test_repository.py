"""Storage guarantees: seats are never oversold, and databases from the payment-hold version still open."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from sqlalchemy import create_engine, text

from booking_assistant.adapters.sql_repository import SqlRepository
from booking_assistant.coach_settings import LessonType
from booking_assistant.models import BookingStatus, SwapStatus
from tests.conftest import ALICE, BOB, CARA, NOW

SAT_9 = datetime(2026, 12, 19, 9)
SAT_6PM = datetime(2026, 12, 19, 18)
SUN_6PM = datetime(2026, 12, 20, 18)


def at_once(action, items):
    with ThreadPoolExecutor(len(items)) as pool:
        return list(pool.map(action, items))


def test_simultaneous_bookings_cannot_oversell_a_slot(repo):
    slot = repo.slot_at(SAT_6PM)
    results = at_once(lambda n: repo.add_booking(slot.id, f"+2{n}", 1), range(12))
    assert sum(b is not None for b in results) == slot.capacity == repo.seats_taken(slot.id)


def test_simultaneous_reschedules_cannot_oversell_a_slot(repo):
    slot = repo.slot_at(SAT_9)
    bookings = [repo.add_booking(repo.slot_at(SUN_6PM).id, f"+2{n}", 1) for n in range(4)]
    assert at_once(lambda b: repo.move_booking(b.id, slot.id), bookings).count(True) == 1
    assert repo.seats_taken(slot.id) == 1


def test_cancelled_slot_cannot_be_booked(repo):
    slot = repo.slot_at(SAT_9)
    repo.cancel_slots_on(SAT_9.date())
    assert repo.add_booking(slot.id, ALICE, 1) is None


def test_swap_is_refused_if_a_new_booking_took_the_seats_it_needs(repo):
    """Alice's 3 could replace Bob's 1, until Cara books 2 of the free seats at the last moment."""
    offered = repo.add_booking(repo.slot_at(SAT_6PM).id, ALICE, 3)
    wanted = repo.add_booking(repo.slot_at(SUN_6PM).id, BOB, 1)
    swap = repo.add_swap(offered, wanted, NOW + timedelta(hours=24))
    repo.add_booking(wanted.slot_id, CARA, 2)
    assert repo.accept_swap(swap) is False
    assert repo.get_booking(offered.id).slot_id == offered.slot_id
    assert repo.list_swaps()[0].status == SwapStatus.PENDING


def test_database_with_payment_holds_still_opens(tmp_path):
    """A held spot becomes a booking and an expired hold a cancelled one."""
    url = f"sqlite:///{tmp_path / 'old.db'}"
    SqlRepository(url).sync_slots(
        NOW, {SAT_6PM: LessonType(id="group", name="Group lesson", capacity=4)}, lambda slot, _: slot
    )
    with create_engine(url).begin() as conn:
        conn.execute(text("ALTER TABLE bookings ADD COLUMN hold_expires_at DATETIME"))
        for n, status in enumerate(["held", "expired", "confirmed", "cancelled"], start=1):
            conn.execute(
                text("INSERT INTO bookings VALUES (:n, 1, :phone, 1, :status, '2026-12-17 07:15:00')"),
                {"n": n, "phone": f"+2{n}", "status": status},
            )

    repo = SqlRepository(url)
    booked, cancelled = BookingStatus.CONFIRMED, BookingStatus.CANCELLED
    assert [repo.get_booking(n).status for n in (1, 2, 3, 4)] == [booked, cancelled, booked, cancelled]
    assert repo.seats_taken(1) == 2
    assert repo.add_booking(1, ALICE, 1) is not None
