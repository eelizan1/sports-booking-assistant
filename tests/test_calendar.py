from datetime import date, datetime

from booking_assistant.models import Booking, BookingStatus, Slot
from booking_assistant.ui.calendar import SlotView, week_html, week_of

SLOT = Slot(1, datetime(2026, 12, 19, 9), 1)
GROUP = Slot(2, datetime(2026, 12, 19, 18), 4)


def booking(status, size=1, slot_id=1):
    return Booking(1, slot_id, "+1001", size, status)


def test_slot_states():
    assert SlotView(SLOT, [], 0).state == "open"
    assert SlotView(SLOT, [booking(BookingStatus.HELD)], 0).state == "held"
    assert SlotView(SLOT, [booking(BookingStatus.CONFIRMED)], 1).state == "full"
    assert SlotView(GROUP, [booking(BookingStatus.CONFIRMED, 2, 2)], 0).state == "booked"
    assert SlotView(Slot(3, SLOT.starts_at, 1, cancelled=True), [], 0).state == "cancelled"


def test_week_starts_monday():
    days = week_of(date(2026, 12, 17))
    assert days[0] == date(2026, 12, 14) and days[-1] == date(2026, 12, 20)


def test_week_html_shows_names_and_empty_days():
    html = week_html(
        week_of(date(2026, 12, 17)),
        [SlotView(SLOT, [booking(BookingStatus.CONFIRMED)], 2)],
        {"+1001": "Alice"},
        date(2026, 12, 17),
    )
    assert "9:00 AM" in html and "Alice" in html and "+2 waiting" in html
    assert html.count("No lessons") == 6
