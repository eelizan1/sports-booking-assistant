"""The agents and router, driven by a scripted fake Claude (no API calls)."""

import json
from datetime import date, datetime

from booking_assistant.agents.admin_agent import AdminAgent
from booking_assistant.agents.base import date_context, history_to_messages
from booking_assistant.agents.booking_agent import BookingAgent
from booking_assistant.router import MessageRouter
from tests.conftest import ALICE, BOB, CARA, COACH
from tests.fakes import FakeClaude, FakeSms, text, tool


def make_router(fake, repo, booking, settings, clock):
    for name, phone in (("Alice", ALICE), ("Bob", BOB), ("Cara", CARA)):
        repo.set_client_name(phone, name)
    return MessageRouter(
        BookingAgent(fake, "claude-opus-5-5", "medium", repo, booking),
        AdminAgent(fake, "claude-opus-5-5", "medium", repo, booking),
        booking,
        FakeSms(repo),
        repo,
        repo,
        COACH,
        clock,
    )


def test_client_asks_for_friday_and_books(repo, booking, settings, clock):
    fake = FakeClaude(
        [tool("find_open_times", start_day="2026-12-18")],
        [text("Friday I have 8, 9 and 10am, or 5pm. Which works?")],
        [text("Private lesson, Friday Dec 18 at 9:00 AM. Shall I book it?")],
        [tool("book_lesson", day="2026-12-18", start_time="09:00")],
        [text("You're booked for Friday at 9!")],
    )
    router = make_router(fake, repo, booking, settings, clock)

    assert "Friday" in router.handle(ALICE, "i want to book a session for this friday")
    # The prompt maps weekdays to dates, so "this friday" resolves without asking.
    assert "2026-12-18 Friday" in fake.calls[0]["system"]
    assert "9:00 AM" in fake.tool_results[0]["content"]

    router.handle(ALICE, "9am please")
    # The second turn sees the whole conversation.
    assert [m["role"] for m in fake.calls[2]["messages"]] == ["user", "assistant", "user"]
    assert booking.upcoming(ALICE) == [] and repo.conversation(COACH) == []

    router.handle(ALICE, "yes")
    assert json.loads(fake.tool_results[1]["content"])["status"] == "confirmed"
    assert repo.conversation(COACH)[-1].body.startswith("New booking: Alice")


def test_no_date_asks_first_then_offers_this_week_then_the_week_asked_for(repo, booking, settings, clock):
    fake = FakeClaude(
        [text("Private or group, and what date and time? I can also send this week's availability.")],
        [tool("find_open_times", start_day="2026-12-17", end_day="2026-12-20")],
        [text("Here's what's open this week.")],
        [tool("find_open_times", start_day="2026-12-21", end_day="2026-12-27")],
        [text("Here's next week.")],
    )
    router = make_router(fake, repo, booking, settings, clock)

    router.handle(ALICE, "i want to book a lesson")
    assert "ask in one short text which lesson type they'd like" in fake.calls[0]["system"]

    def offered_days(result):
        return sorted({t["day"] for t in json.loads(result["content"])["open_times"]})

    router.handle(ALICE, "not really")
    assert offered_days(fake.tool_results[0]) == [f"2026-12-{d}" for d in range(17, 21)]

    router.handle(ALICE, "what about next week?")
    assert offered_days(fake.tool_results[1]) == [f"2026-12-{d}" for d in range(21, 28)]


def test_dates_are_grouped_by_week():
    this_week, next_week, *later = date_context(datetime(2026, 12, 17, 7), 28).splitlines()[1:]
    assert this_week.startswith("- This week: 2026-12-17 Thursday") and this_week.endswith("2026-12-20 Sunday")
    assert next_week.startswith("- Next week: 2026-12-21 Monday") and next_week.endswith("2026-12-27 Sunday")
    assert later[0].startswith("- Week of 2026-12-28: 2026-12-28 Monday")
    assert later[-1].endswith("2027-01-13 Wednesday")

    # On a Sunday only today is left of this week.
    assert date_context(datetime(2026, 12, 20, 7), 28).splitlines()[1] == "- This week: 2026-12-20 Sunday"


def test_every_date_the_agent_sees_has_slots(booking, clock):
    last_day = date(2027, 1, 13)
    assert f"{last_day}" in date_context(clock(), booking.coach_settings().days_ahead)
    assert booking.open_slots(last_day, last_day)
    assert not booking.open_slots(date(2027, 1, 14), date(2027, 1, 31))


def test_rule_errors_go_back_to_claude(repo, booking, settings, clock):
    fake = FakeClaude([tool("book_lesson", day="2026-12-19", start_time="14:00")], [text("2pm isn't open.")])
    make_router(fake, repo, booking, settings, clock).handle(ALICE, "sat 2pm")
    assert fake.tool_results[0]["is_error"] and "isn't available" in fake.tool_results[0]["content"]


def test_coach_upcoming_bookings_use_names(repo, booking, settings, clock):
    booking.book(ALICE, __import__("datetime").datetime(2026, 12, 19, 9), 1)
    fake = FakeClaude([tool("list_bookings", start_day="2026-12-17", end_day="2026-12-30")], [text("Sat 9am Alice")])
    make_router(fake, repo, booking, settings, clock).handle(COACH, "any upcoming bookings?")
    lesson = json.loads(fake.tool_results[0]["content"])["lessons"][0]
    assert lesson["clients"][0] == {"name": "Alice", "players": 1}


def test_rain_cancel_needs_a_yes_in_a_new_message(repo, booking, settings, clock):
    booking.book(ALICE, __import__("datetime").datetime(2026, 12, 19, 9), 1)
    fake = FakeClaude(
        [tool("preview_cancellation", start_day="2026-12-19", end_day="2026-12-19")],
        [tool("confirm_cancellation")],  # tries to skip the coach's yes: code refuses
        [text("This cancels Alice's 9am Saturday. Confirm?")],
        [tool("confirm_cancellation")],
        [text("Done, Alice has been texted.")],
    )
    router = make_router(fake, repo, booking, settings, clock)
    router.handle(COACH, "rain cancel saturday")
    assert fake.tool_results[1]["is_error"]
    assert booking.upcoming(ALICE)

    router.handle(COACH, "yes")
    assert json.loads(fake.tool_results[2]["content"])["clients_texted"] == 1
    assert booking.upcoming(ALICE) == []


def test_each_reply_logs_where_the_time_went(repo, booking, settings, clock, caplog):
    fake = FakeClaude([tool("my_lessons")], [text("None yet.")])
    with caplog.at_level("INFO", logger="booking_assistant.timing"):
        make_router(fake, repo, booking, settings, clock).handle(ALICE, "my lessons?")
    assert "in 2 Claude calls" in caplog.text and ALICE not in caplog.text


def test_replies_never_start_with_a_timestamp(repo, booking, settings, clock):
    fake = FakeClaude([text("[Thu Dec 17 07:00] Hi Alice!")], [text("[Thu Dec 17 07:00] [Looked up: x] Sure.")])
    router = make_router(fake, repo, booking, settings, clock)
    assert router.handle(ALICE, "hi") == "Hi Alice!"
    assert router.handle(ALICE, "can you help?") == "Sure."
    assert [m.body for m in repo.conversation(ALICE)] == ["hi", "Hi Alice!", "can you help?", "Sure."]


def test_history_notes_stay_out_of_the_agents_own_turns(repo):
    repo.log_message(ALICE, "in", "what's open?")
    repo.log_message(ALICE, "out", "[Sat Dec 26 00:33] 9 AM is open.", "agent", "find_open_times()")  # an old reply
    repo.log_message(ALICE, "out", "A spot opened up!", "system")
    repo.log_message(ALICE, "in", "yes")

    asked, replied, latest = history_to_messages(repo.conversation(ALICE))
    assert asked["role"] == "user" and asked["content"].endswith("] what's open?")
    assert replied == {"role": "assistant", "content": "9 AM is open."}
    assert latest["role"] == "user"
    assert "[Looked up before that reply: find_open_times()]" in latest["content"]
    assert "[Automatic text sent by the system] A spot opened up!" in latest["content"]
    assert latest["content"].endswith("] yes")


def test_agent_failure_sends_fallback(repo, booking, settings, clock):
    fake = FakeClaude()  # empty script: the call raises, like an outage
    fake.beta.messages.create = lambda **kw: (_ for _ in ()).throw(
        __import__("anthropic").APIConnectionError(
            request=__import__("httpx2").Request("POST", "https://api.anthropic.com")
        )
    )
    reply = make_router(fake, repo, booking, settings, clock).handle(ALICE, "hi")
    assert "coach will text you back" in reply


def test_new_number_becomes_a_client_who_must_give_a_name(repo, booking, settings, clock):
    fake = FakeClaude(
        [tool("book_lesson", day="2026-12-18", start_time="09:00")],  # tries to book before the name
        [text("Happy to! What's your name?")],
        [tool("save_client_name", name="Erin  Park"), tool("book_lesson", day="2026-12-18", start_time="09:00")],
        [text("Thanks Erin! You're booked for Friday at 9.")],
    )
    router = make_router(fake, repo, booking, settings, clock)
    router.handle("(555) 300-0001", "friday 9am?")
    assert any(c.phone == "+15553000001" and c.name is None for c in repo.list_clients())
    assert "new client, name not known yet" in fake.calls[0]["system"]
    assert fake.tool_results[0]["is_error"] and "name" in fake.tool_results[0]["content"]

    router.handle("+15553000001", "Erin Park")
    assert json.loads(fake.tool_results[1]["content"])["name"] == "Erin Park"
    assert json.loads(fake.tool_results[2]["content"])["status"] == "confirmed"
    assert [c.name for c in repo.list_clients() if c.phone == "+15553000001"] == ["Erin Park"]


def test_coach_asks_again_after_a_new_booking_without_an_apology(repo, booking, settings, clock):
    """The earlier "no bookings" reply was right at the time; the history must show that."""
    fake = FakeClaude(
        [tool("list_bookings", start_day="2026-12-17", end_day="2026-12-30")],
        [text("No upcoming lessons right now.")],
        [tool("list_bookings", start_day="2026-12-17", end_day="2026-12-30")],
        [text("Alice, Sat 9am.")],
    )
    router = make_router(fake, repo, booking, settings, clock)
    router.handle(COACH, "any upcoming bookings?")
    booking.book(ALICE, __import__("datetime").datetime(2026, 12, 19, 9), 1)  # sends the coach an alert
    router.handle(COACH, "any upcoming bookings?")

    second = fake.calls[2]
    history = " ".join(m["content"] for m in second["messages"] if isinstance(m["content"], str))
    assert "[Looked up before that reply: list_bookings(start_day='2026-12-17'" in history
    assert "[Automatic text sent by the system] New booking: Alice" in history
    assert "Each earlier reply was right for the moment it was sent" in second["system"]
    assert repo.conversation(COACH)[1].author == "agent"
