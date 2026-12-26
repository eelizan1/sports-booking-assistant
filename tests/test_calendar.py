from datetime import date, datetime

from booking_assistant.models import Booking, BookingStatus, Slot
from booking_assistant.services.calendar import CalendarService, SlotView, week_of
from tests.conftest import ALICE, BOB, CARA

SLOT = Slot(1, datetime(2026, 12, 19, 9), 1)
GROUP = Slot(2, datetime(2026, 12, 19, 18), 4)


def booking(size=1, slot_id=1):
    return Booking(1, slot_id, "+1001", size, BookingStatus.CONFIRMED)


def test_slot_states():
    assert SlotView(SLOT, [], 0).state == "open"
    assert SlotView(SLOT, [booking()], 1).state == "full"
    assert SlotView(GROUP, [booking(2, 2)], 0).state == "booked"
    assert SlotView(Slot(3, SLOT.starts_at, 1, cancelled=True), [], 0).state == "cancelled"


def test_week_starts_monday():
    days = week_of(date(2026, 12, 17))
    assert days[0] == date(2026, 12, 14) and days[-1] == date(2026, 12, 20)


def test_views_carry_bookings_and_waitlists(repo):
    private, group = repo.slot_at(SLOT.starts_at), repo.slot_at(GROUP.starts_at)
    repo.add_booking(private.id, ALICE, 1)
    repo.add_entry(private.id, BOB, 1)
    cancelled = repo.add_booking(group.id, BOB, 2)
    repo.set_booking_status(cancelled.id, BookingStatus.CANCELLED)
    repo.add_booking(group.id, CARA, 3)

    views = {v.slot.starts_at: v for v in CalendarService(repo).views(date(2026, 12, 19), date(2026, 12, 19))}
    assert len(views) == 5  # that day only
    assert [b.phone for b in views[SLOT.starts_at].bookings] == [ALICE] and views[SLOT.starts_at].waiting == 1
    assert [b.phone for b in views[GROUP.starts_at].bookings] == [CARA] and views[GROUP.starts_at].seats_taken == 3
    assert views[GROUP.starts_at].cancellations == 1 and views[SLOT.starts_at].cancellations == 0
