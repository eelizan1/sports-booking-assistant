"""Telling clients how to pay the coach: after a booking, and when they ask."""

import json
from datetime import datetime

import pytest
from sqlalchemy import text as sql

from booking_assistant.coach_settings import CoachSettings
from booking_assistant.templates import how_to_pay
from tests.conftest import ALICE, BOB
from tests.fakes import FakeClaude, text, tool
from tests.test_agents import make_router

SAT_9, SAT_10 = datetime(2026, 12, 19, 9), datetime(2026, 12, 19, 10)
HOW_TO_PAY = "To pay for your lesson, Venmo Sam @sam-example or Zelle 5550100"

book_sat_9 = tool("book_lesson", day="2026-12-19", start_time="09:00")
book_sat_10 = tool("book_lesson", day="2026-12-19", start_time="10:00")


@pytest.fixture
def paid(schedule):
    schedule.change(CoachSettings(venmo=" Sam  @sam-example ", zelle="5550100"))


def replies(repo, phone):
    """What the client was texted since their last message."""
    messages = repo.conversation(phone)
    last_in = max(n for n, m in enumerate(messages) if m.direction == "in")
    return [m.body for m in messages[last_in + 1 :]]


def test_the_text_names_only_what_the_coach_set():
    assert how_to_pay("@sam", "") == "To pay for your lesson, Venmo @sam"
    assert how_to_pay("", "5550100") == "To pay for your lesson, Zelle 5550100"
    assert how_to_pay("", "") == ""


def test_booking_is_followed_by_how_to_pay_once(repo, booking, settings, clock, paid):
    fake = FakeClaude([book_sat_9, book_sat_10], [text("Both booked!")])
    make_router(fake, repo, booking, settings, clock).handle(ALICE, "yes, both")
    assert replies(repo, ALICE) == ["Both booked!", HOW_TO_PAY]


def test_waitlist_says_how_to_pay_only_once_the_spot_is_booked(repo, booking, settings, clock, paid):
    booking.book(ALICE, SAT_9, 1)
    fake = FakeClaude(
        [book_sat_9], [text("You're on the waitlist.")], [tool("accept_waitlist_offer")], [text("Yours!")]
    )
    router = make_router(fake, repo, booking, settings, clock)
    router.handle(BOB, "yes, add me")
    assert replies(repo, BOB) == ["You're on the waitlist."]
    booking.cancel(ALICE)
    router.handle(BOB, "yes")
    assert replies(repo, BOB) == ["Yours!", HOW_TO_PAY]


def test_reschedule_does_not_repeat_how_to_pay(repo, booking, settings, clock, paid):
    booking.book(ALICE, SAT_9, 1)
    move = tool("reschedule_lesson", new_day="2026-12-19", new_start_time="10:00")
    make_router(FakeClaude([move], [text("Moved.")]), repo, booking, settings, clock).handle(ALICE, "10 instead?")
    assert replies(repo, ALICE) == ["Moved."]


def test_client_asks_how_to_pay(repo, booking, settings, clock, paid):
    fake = FakeClaude(
        [tool("send_payment_details", more_to_answer=False)],
        [tool("send_payment_details", more_to_answer=True)],
        [text("Lessons are an hour.")],
    )
    router = make_router(fake, repo, booking, settings, clock)
    router.handle(ALICE, "how do I pay?")
    assert replies(repo, ALICE) == [HOW_TO_PAY]
    router.handle(ALICE, "how do I pay, and how long is it?")
    assert replies(repo, ALICE) == ["Lessons are an hour.", HOW_TO_PAY]
    assert "call send_payment_details" in fake.calls[0]["system"]
    assert "sam-example" not in fake.calls[0]["system"]  # so the assistant can't mistype them


def test_nothing_set_means_no_payment_text(repo, booking, settings, clock):
    fake = FakeClaude(
        [book_sat_9], [text("Booked!")], [tool("send_payment_details", more_to_answer=False)], [text("The usual way.")]
    )
    router = make_router(fake, repo, booking, settings, clock)
    router.handle(ALICE, "yes")
    assert replies(repo, ALICE) == ["Booked!"]
    router.handle(ALICE, "how do I pay?")
    assert replies(repo, ALICE) == ["The usual way."]
    assert "You don't handle payment" in fake.calls[0]["system"]


def test_settings_saved_before_payment_details_still_load(repo, schedule):
    saved = json.loads(CoachSettings(days_ahead=14).model_dump_json(exclude={"venmo", "zelle"}))
    assert "venmo" not in saved
    with repo._engine.begin() as conn:
        conn.execute(sql("INSERT INTO coach_settings (id, data) VALUES (1, :data)"), {"data": json.dumps(saved)})
    assert schedule.settings() == CoachSettings(days_ahead=14)
