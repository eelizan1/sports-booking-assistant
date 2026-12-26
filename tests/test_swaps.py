"""Swap requests: who can ask, what a yes, a no and an expiry do, and who is texted."""

from datetime import date, datetime, timedelta

import pytest

from booking_assistant.errors import RuleError
from booking_assistant.models import BookingStatus, SwapStatus
from tests.conftest import ALICE, BOB, CARA, COACH, NOW
from tests.fakes import FakeClaude, text, tool
from tests.test_agents import make_router

FRI_5PM = datetime(2026, 12, 18, 17)
SAT_9 = datetime(2026, 12, 19, 9)
SAT_6PM = datetime(2026, 12, 19, 18)
SUN_10 = datetime(2026, 12, 20, 10)
SUN_6PM = datetime(2026, 12, 20, 18)


def last_text(repo, phone):
    return repo.conversation(phone)[-1].body


def count_texts(repo, *phones):
    return [len(repo.conversation(p)) for p in phones]


def lessons(booking, phone):
    return [s.starts_at for _, s in booking.upcoming(phone)]


@pytest.fixture
def pair(booking, repo):
    """Alice has Saturday 9am, Bob has Sunday 10am."""
    repo.set_client_name(ALICE, "Alice")
    repo.set_client_name(BOB, "Bob")
    booking.book(ALICE, SAT_9, 1)
    booking.book(BOB, SUN_10, 1)


def test_request_texts_the_holder_and_changes_nothing_yet(booking, repo, pair):
    booking.request_swap(ALICE, SUN_10)
    assert last_text(repo, BOB) == (
        "Swap request: another client would like to trade their private lesson on Sat Dec 19, 9:00 AM for yours on "
        "Sun Dec 20, 10:00 AM. Reply YES to swap or NO to keep your lesson. This request expires Fri Dec 18, 7:00 AM."
    )
    assert lessons(booking, ALICE) == [SAT_9] and lessons(booking, BOB) == [SUN_10]


def test_accept_swaps_and_texts_both_clients_and_the_coach(booking, repo, pair):
    booking.request_swap(ALICE, SUN_10)
    booking.respond_to_swap(BOB, accept=True)
    assert lessons(booking, ALICE) == [SUN_10] and lessons(booking, BOB) == [SAT_9]
    assert last_text(repo, ALICE) == (
        "Swap confirmed: your private lesson is now on Sun Dec 20, 10:00 AM instead of Sat Dec 19, 9:00 AM."
    )
    assert last_text(repo, BOB) == (
        "Swap confirmed: your private lesson is now on Sat Dec 19, 9:00 AM instead of Sun Dec 20, 10:00 AM."
    )
    assert last_text(repo, COACH) == (
        "Swap: Alice and Bob traded private lessons. Alice is now on Sun Dec 20, 10:00 AM "
        "and Bob is now on Sat Dec 19, 9:00 AM."
    )
    with pytest.raises(RuleError, match="no open swap request"):
        booking.respond_to_swap(BOB, accept=True)


def test_decline_texts_the_requester_who_keeps_their_lesson(booking, repo, pair):
    booking.request_swap(ALICE, SUN_10)
    coach_texts = count_texts(repo, COACH)
    booking.respond_to_swap(BOB, accept=False)
    assert "was declined" in last_text(repo, ALICE) and "still have" in last_text(repo, ALICE)
    assert lessons(booking, ALICE) == [SAT_9] and lessons(booking, BOB) == [SUN_10]
    assert count_texts(repo, COACH) == coach_texts
    with pytest.raises(RuleError, match="already declined"):  # Bob isn't asked the same thing twice
        booking.request_swap(ALICE, SUN_10)


def test_request_expires_after_24_hours_and_both_are_texted_once(booking, repo, clock, pair):
    booking.request_swap(ALICE, SUN_10)
    clock.now = NOW + timedelta(hours=24, minutes=-1)
    booking.expire_swaps()
    assert len(booking.pending_swaps(BOB)) == 1
    clock.now = NOW + timedelta(hours=24)
    booking.expire_swaps()
    assert "has expired" in last_text(repo, ALICE) and "has expired" in last_text(repo, BOB)
    before = count_texts(repo, ALICE, BOB)
    booking.expire_swaps()
    assert count_texts(repo, ALICE, BOB) == before
    with pytest.raises(RuleError, match="no open swap request"):
        booking.respond_to_swap(BOB, accept=True)


@pytest.mark.parametrize("requester, wanted", [(ALICE, SUN_10), (BOB, FRI_5PM)])
def test_request_expires_when_either_lesson_reaches_the_threshold(booking, repo, clock, requester, wanted):
    booking.book(ALICE, FRI_5PM, 1)
    booking.book(BOB, SUN_10, 1)
    booking.request_swap(requester, wanted)
    clock.now = FRI_5PM - timedelta(hours=24)  # 10 hours after the request
    holder = BOB if requester == ALICE else ALICE
    with pytest.raises(RuleError, match="no open swap request"):
        booking.respond_to_swap(holder, accept=True)
    assert "has expired" in last_text(repo, ALICE) and "has expired" in last_text(repo, BOB)


def test_lessons_within_the_threshold_cannot_be_swapped(booking, clock, pair):
    clock.now = SAT_9 - timedelta(hours=24)
    with pytest.raises(RuleError, match="24 hours before"):
        booking.request_swap(ALICE, SUN_10)
    with pytest.raises(RuleError, match="24 hours before"):
        booking.request_swap(BOB, SAT_9)


def test_one_open_request_per_booking(booking, pair):
    booking.book(CARA, datetime(2026, 12, 20, 9), 1)
    booking.request_swap(ALICE, SUN_10)
    for phone, wanted in [(ALICE, datetime(2026, 12, 20, 9)), (CARA, SUN_10), (CARA, SAT_9), (BOB, SAT_9)]:
        with pytest.raises(RuleError, match="already has an open swap request"):
            booking.request_swap(phone, wanted)


def test_requests_that_make_no_sense_are_refused(booking, pair):
    with pytest.raises(RuleError, match="reschedule instead"):
        booking.request_swap(ALICE, datetime(2026, 12, 20, 9))
    with pytest.raises(RuleError, match="booked twice"):
        booking.request_swap(ALICE, SAT_9)
    with pytest.raises(RuleError, match="no upcoming lessons"):
        booking.request_swap(CARA, SUN_10)
    booking.book(CARA, SUN_6PM, 4)
    with pytest.raises(RuleError, match="same type"):
        booking.request_swap(ALICE, SUN_6PM)


@pytest.mark.parametrize(
    "change",
    [
        lambda b: b.cancel(ALICE),
        lambda b: b.reschedule(BOB, datetime(2026, 12, 20, 9)),
        lambda b: b.rain_cancel(date(2026, 12, 19), date(2026, 12, 19)),
    ],
    ids=["cancel", "reschedule", "rain"],
)
def test_changing_either_lesson_closes_the_request(booking, repo, pair, change):
    booking.request_swap(ALICE, SUN_10)
    change(booking)
    assert repo.list_swaps()[0].status == SwapStatus.EXPIRED
    assert "has expired" in last_text(repo, ALICE) and "has expired" in last_text(repo, BOB)


def test_exchange_is_all_or_nothing(booking, repo, pair):
    """If the second booking changed at the last moment, the first one must not move either."""
    swap = booking.request_swap(ALICE, SUN_10).request
    repo.set_booking_status(swap.wanted_booking_id, BookingStatus.CANCELLED)
    assert repo.accept_swap(swap) is False
    assert lessons(booking, ALICE) == [SAT_9]
    assert repo.list_swaps()[0].status == SwapStatus.PENDING


def test_group_swap_respects_capacity(booking):
    booking.book(ALICE, SAT_6PM, 3)
    booking.book(BOB, SUN_6PM, 1)
    booking.book(CARA, SUN_6PM, 2)
    booking.request_swap(ALICE, SUN_6PM)  # 3 players can't replace Bob's 1, but can replace Cara's 2
    booking.respond_to_swap(CARA, accept=True)
    assert lessons(booking, ALICE) == [SUN_6PM] and lessons(booking, CARA) == [SAT_6PM]
    assert lessons(booking, BOB) == [SUN_6PM]


def test_swap_takes_the_requester_off_the_waitlist_for_that_slot(booking, repo, pair):
    assert booking.book(ALICE, SUN_10, 1).status == "waitlisted"
    swap = booking.request_swap(ALICE, SUN_10)
    booking.respond_to_swap(BOB, accept=True)
    assert repo.waiting_entries(swap.wanted.id) == []


def test_swap_by_text(repo, booking, settings, clock, pair):
    fake = FakeClaude(
        [tool("request_swap", wanted_day="2026-12-20", wanted_start_time="10:00")],
        [text("Asked! Your Saturday lesson stays booked meanwhile.")],
        [tool("respond_to_swap", accept=True, more_to_answer=False)],
    )
    router = make_router(fake, repo, booking, settings, clock)
    router.handle(ALICE, "can I swap with whoever has sunday 10?")
    router.handle(BOB, "yes")
    assert "Open swap requests: received" in fake.calls[2]["system"]
    assert not any(r.get("is_error") for r in fake.tool_results)
    assert "Bob" not in fake.tool_results[0]["content"]  # clients aren't told who the other client is
    assert lessons(booking, ALICE) == [SUN_10] and lessons(booking, BOB) == [SAT_9]
    # The automatic text is Bob's only answer, with no second Claude call.
    answer, confirmation = repo.conversation(BOB)[-2:]
    assert answer.body == "yes" and confirmation.body.startswith("Swap confirmed")
    assert len(fake.calls) == 3


@pytest.mark.parametrize(
    "accept, reply", [(True, "Yes, Friday at 5 is open too."), (False, "No problem, you keep your lesson.")]
)
def test_agent_still_replies_when_the_confirmation_is_not_enough(repo, booking, settings, clock, pair, accept, reply):
    booking.request_swap(ALICE, SUN_10)
    fake = FakeClaude([tool("respond_to_swap", accept=accept, more_to_answer=accept)], [text(reply)])
    assert make_router(fake, repo, booking, settings, clock).handle(BOB, "my answer") == reply
    assert last_text(repo, BOB) == reply


def test_a_failed_yes_still_gets_a_reply(repo, booking, settings, clock, pair):
    fake = FakeClaude([tool("respond_to_swap", accept=True, more_to_answer=False)], [text("That request has closed.")])
    assert make_router(fake, repo, booking, settings, clock).handle(BOB, "yes") == "That request has closed."


def test_any_inbound_text_expires_old_requests(repo, booking, settings, clock, pair):
    booking.request_swap(ALICE, SUN_10)
    clock.now = NOW + timedelta(hours=25)
    make_router(FakeClaude([text("Hi!")]), repo, booking, settings, clock).handle(CARA, "hi")
    assert "has expired" in last_text(repo, ALICE) and "has expired" in last_text(repo, BOB)
