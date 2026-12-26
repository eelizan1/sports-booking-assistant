"""Taken times: what a client is told they can do about a lesson someone else holds."""

import json
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import event

from booking_assistant.services.waitlist import WaitlistChoice
from tests.conftest import ALICE, BOB, CARA
from tests.fakes import FakeClaude, text, tool
from tests.test_agents import make_router

SAT, SUN = date(2026, 12, 19), date(2026, 12, 20)
SAT_9 = datetime(2026, 12, 19, 9)
SAT_6PM = datetime(2026, 12, 19, 18)  # group
SUN_10 = datetime(2026, 12, 20, 10)


def taken(booking, phone, day, party_size=1):
    """Each taken time that day: the own lessons the client could trade for it, and their waitlist choice."""
    found = booking.availability(phone, day, day, party_size)
    return {t.slot.starts_at: ([s.starts_at for s in t.swap_for], t.waitlist) for t in found.taken}


@pytest.fixture
def bob_has_sunday(booking):
    booking.book(BOB, SUN_10, 1)


def test_without_a_lesson_there_is_only_the_waitlist(booking, bob_has_sunday):
    assert taken(booking, ALICE, SUN) == {SUN_10: ([], WaitlistChoice.CAN_JOIN)}
    assert SUN_10 not in [s.starts_at for s in booking.open_slots(SUN, SUN)]


def test_a_lesson_of_the_same_type_can_be_traded(booking, bob_has_sunday):
    booking.book(ALICE, SAT_9, 1)
    booking.book(ALICE, SAT_6PM, 1)  # a group lesson can't be traded for a private one
    assert taken(booking, ALICE, SUN) == {SUN_10: ([SAT_9], WaitlistChoice.CAN_JOIN)}


def test_own_lessons_are_not_listed_as_taken(booking, bob_has_sunday):
    assert taken(booking, BOB, SUN) == {}


def test_swap_is_not_suggested_when_a_request_would_be_refused(booking, clock, bob_has_sunday):
    booking.book(ALICE, SAT_9, 1)
    booking.request_swap(ALICE, SUN_10)
    assert taken(booking, ALICE, SUN)[SUN_10][0] == []  # already asked
    booking.respond_to_swap(BOB, accept=False)
    assert taken(booking, ALICE, SUN)[SUN_10][0] == []  # already declined

    booking.book(CARA, SAT_9.replace(hour=10), 1)
    assert taken(booking, CARA, SUN)[SUN_10][0] == [SAT_9.replace(hour=10)]
    clock.now = SAT_9 - timedelta(hours=2)
    assert taken(booking, CARA, SUN)[SUN_10][0] == []  # too close to the lesson


def test_waitlist_choice(booking, bob_has_sunday):
    booking.book(ALICE, SUN_10, 1)
    assert taken(booking, ALICE, SUN)[SUN_10][1] == WaitlistChoice.ALREADY_ON_IT
    for n in range(booking.coach_settings().waitlist_max - 1):
        booking.book(f"+200{n}", SUN_10, 1)
    assert taken(booking, CARA, SUN)[SUN_10][1] == WaitlistChoice.FULL


def test_a_group_is_taken_only_for_parties_that_no_longer_fit(booking):
    booking.book(BOB, SAT_6PM, 3)
    assert taken(booking, ALICE, SAT, party_size=1) == {}
    assert taken(booking, ALICE, SAT, party_size=2) == {SAT_6PM: ([], WaitlistChoice.CAN_JOIN)}


def test_more_taken_times_need_no_more_queries(booking, repo):
    queries = []
    event.listen(repo._engine, "before_cursor_execute", lambda *args: queries.append(args[2]))

    def count(start, end):
        queries.clear()
        found = booking.availability(ALICE, start, end)
        return len(found.taken), len(queries)

    booking.book(ALICE, SAT_9, 1)
    for n, slot in enumerate(booking.open_slots(SUN, SUN + timedelta(days=6))):
        booking.book(f"+300{n}", slot.starts_at, slot.capacity)
    one_day, week = count(SUN, SUN), count(SUN, SUN + timedelta(days=6))
    assert week[0] > one_day[0] > 0
    assert week[1] == one_day[1]


def test_the_agent_sees_taken_times_but_not_who_has_them(repo, booking, settings, clock, bob_has_sunday):
    booking.book(ALICE, SAT_9, 1)
    fake = FakeClaude([tool("find_open_times", start_day="2026-12-20")], [text("That one's booked.")])
    make_router(fake, repo, booking, settings, clock).handle(ALICE, "can i move to sunday at 10?")
    result = fake.tool_results[0]["content"]
    assert json.loads(result)["taken_times"] == [
        {
            "day": "2026-12-20",
            "start_time": "10:00",
            "when": "Sun Dec 20, 10:00 AM",
            "type": "private lesson",
            "capacity": 1,
            "swap_for": ["Sat Dec 19, 9:00 AM"],
            "waitlist": "can join",
        }
    ]
    assert "Bob" not in result and BOB not in result
