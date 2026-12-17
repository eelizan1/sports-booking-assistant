"""The booking rules the agents call, tested directly on a real database."""

from datetime import date, datetime, timedelta

import pytest

from booking_assistant.errors import RuleError
from booking_assistant.models import BookingStatus
from tests.conftest import ALICE, BOB, CARA, COACH, NOW

SAT_9 = datetime(2026, 12, 19, 9)
SAT_6PM = datetime(2026, 12, 19, 18)


def last_text(repo, phone):
    return repo.conversation(phone)[-1].body


def test_open_slots_for_a_day(booking):
    times = [s.starts_at.hour for s in booking.open_slots(date(2026, 12, 18), date(2026, 12, 18))]
    assert times == [8, 9, 10, 17, 18]


def test_book_holds_and_payment_confirms(booking, repo):
    result = booking.book(ALICE, SAT_9, 1)
    assert result.status == "held" and result.payment_link == "https://pay.test/1"
    assert booking.confirm_payment(1) == "Payment received. Thank you!"
    assert repo.get_booking(1).status == BookingStatus.CONFIRMED
    assert "You're booked" in last_text(repo, ALICE)


def test_coach_is_texted_on_new_hold_and_on_payment(booking, repo):
    repo.set_client_name(ALICE, "Alice Ng")
    booking.book(ALICE, SAT_9, 1)
    assert last_text(repo, COACH) == (
        "New booking: Alice Ng, private lesson on Sat Dec 19, 9:00 AM. Waiting for payment (15 min hold)."
    )
    booking.confirm_payment(1)
    assert last_text(repo, COACH) == "Paid: Alice Ng is confirmed for the private lesson on Sat Dec 19, 9:00 AM."


def test_unknown_time_explains_open_times(booking):
    with pytest.raises(RuleError, match="9:00 AM"):
        booking.book(ALICE, datetime(2026, 12, 19, 14), 1)


def test_full_slot_waitlists_then_cancel_offers_spot(booking, repo):
    booking.book(ALICE, SAT_9, 1)
    assert booking.book(BOB, SAT_9, 1).status == "waitlisted"
    booking.cancel(ALICE)
    assert "Reply YES" in last_text(repo, BOB)
    assert booking.accept_offer(BOB).status == "held"


def test_reschedule_moves_booking(booking, repo):
    booking.book(ALICE, SAT_9, 1)
    old, new = booking.reschedule(ALICE, datetime(2026, 12, 20, 10))
    assert old.starts_at == SAT_9 and new.starts_at == datetime(2026, 12, 20, 10)


def test_cancel_asks_which_when_several(booking):
    booking.book(ALICE, SAT_9, 1)
    booking.book(ALICE, SAT_6PM, 1)
    with pytest.raises(RuleError, match="more than one"):
        booking.cancel(ALICE)
    assert booking.cancel(ALICE, SAT_6PM).starts_at == SAT_6PM


def test_expired_hold_frees_spot(booking, repo, clock):
    booking.book(ALICE, SAT_9, 1)
    booking.book(BOB, SAT_9, 1)
    clock.now = NOW + timedelta(minutes=16)
    booking.expire_holds()
    assert repo.get_booking(1).status == BookingStatus.EXPIRED
    assert "Reply YES" in last_text(repo, BOB)


def test_group_seats_and_party_limits(booking):
    booking.book(ALICE, SAT_6PM, 3)
    assert booking.book(BOB, SAT_6PM, 1).status == "held"
    assert booking.book(CARA, SAT_6PM, 1).status == "waitlisted"
    with pytest.raises(RuleError, match="up to 1"):
        booking.book(CARA, SAT_9, 2)


def test_rain_cancel_texts_clients(booking, repo):
    booking.book(ALICE, SAT_9, 1)
    booking.book(BOB, SAT_6PM, 2)
    assert booking.rain_cancel(date(2026, 12, 19), date(2026, 12, 20)) == 2
    assert "Rain cancel" in last_text(repo, ALICE)
    assert booking.open_slots(date(2026, 12, 19), date(2026, 12, 19)) == []


def test_schedule_lists_only_busy_slots(booking):
    booking.book(ALICE, SAT_9, 1)
    booking.book(BOB, SAT_9, 1)
    [summary] = booking.schedule(date(2026, 12, 17), date(2026, 12, 23))
    assert summary.slot.starts_at == SAT_9 and summary.waiting == 1


def test_coach_is_texted_on_cancel_reschedule_and_expired_hold(booking, repo):
    repo.set_client_name(ALICE, "Alice Ng")
    booking.book(ALICE, datetime(2026, 12, 19, 9), 1)
    booking.reschedule(ALICE, datetime(2026, 12, 19, 10))
    assert last_text(repo, COACH) == (
        "Rescheduled: Alice Ng moved the private lesson on Sat Dec 19, 9:00 AM "
        "to the private lesson on Sat Dec 19, 10:00 AM."
    )
    booking.cancel(ALICE)
    assert last_text(repo, COACH) == "Cancelled: Alice Ng cancelled the private lesson on Sat Dec 19, 10:00 AM."

    booking.book(BOB, datetime(2026, 12, 19, 9), 1)
    booking.expire_holds(as_of=NOW + timedelta(hours=1))
    assert last_text(repo, COACH).startswith("Unpaid: ")
