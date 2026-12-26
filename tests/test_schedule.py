"""The coach's settings: what they accept, and how the slots follow them without disturbing booked lessons."""

from datetime import date, datetime, time

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from booking_assistant.adapters.sql_repository import SqlRepository
from booking_assistant.coach_settings import CoachSettings, DaysOff, LessonType, WeeklyTime
from booking_assistant.errors import RuleError
from booking_assistant.services.calendar import CalendarService
from booking_assistant.templates import kind
from tests.conftest import ALICE, BOB, CARA, NOW

SAT, SUN = date(2026, 12, 19), date(2026, 12, 20)
SAT_9, SAT_6PM = datetime(2026, 12, 19, 9), datetime(2026, 12, 19, 18)
PRIVATE, GROUP = CoachSettings().lesson_types


def weekly(*times, weekdays=range(7)):
    return tuple(WeeklyTime(weekday=d, time=time(h), type_id=t) for d in weekdays for h, t in times)


def shown(repo, day):
    return {v.slot.starts_at.hour: v for v in CalendarService(repo).views(day, day)}


def test_new_hours_replace_the_empty_slots(repo, booking, schedule):
    schedule.change(CoachSettings(weekly_times=weekly((9, "private"), (14, "group"), weekdays=[5])))
    assert [(s.starts_at.hour, s.capacity) for s in booking.open_slots(SAT, SUN)] == [(9, 1), (14, 4)]
    assert list(shown(repo, SAT)) == [9, 14] and shown(repo, SUN) == {}
    with pytest.raises(RuleError, match="isn't available"):
        booking.book(ALICE, datetime(2026, 12, 19, 10), 1)

    schedule.change(CoachSettings())  # and back again
    assert list(shown(repo, SAT)) == [8, 9, 10, 17, 18]


def test_a_booked_lesson_outside_the_new_hours_stays_but_takes_nobody_new(repo, booking, schedule):
    booking.book(ALICE, SAT_6PM, 2)
    schedule.change(CoachSettings(weekly_times=()))
    slot = shown(repo, SAT)[18].slot
    assert slot.off_schedule and [s.id for _, s in booking.upcoming(ALICE)] == [slot.id]
    with pytest.raises(RuleError):
        booking.book(BOB, SAT_6PM, 1)
    assert repo.add_booking(slot.id, BOB, 1) is None  # even if the slot was read before the change
    booking.cancel(ALICE)
    assert shown(repo, SAT) == {}


def test_a_freed_lesson_outside_the_hours_is_not_offered_to_the_waitlist(repo, booking, schedule):
    booking.book(ALICE, SAT_9, 1)
    booking.book(BOB, SAT_9, 1)
    schedule.change(CoachSettings(weekly_times=()))
    booking.cancel(ALICE)
    assert repo.offered_entry_for(BOB) is None


def test_a_booked_lesson_keeps_its_type_until_it_is_free(repo, booking, schedule):
    booking.book(ALICE, SAT_9, 1)
    schedule.change(CoachSettings(weekly_times=weekly((9, "group"))))
    assert shown(repo, SAT)[9].slot.type_id == "private" and shown(repo, SUN)[9].slot.type_id == "group"
    booking.cancel(ALICE)
    schedule.sync()
    assert (shown(repo, SAT)[9].slot.capacity, shown(repo, SAT)[9].slot.off_schedule) == (4, False)


def test_renaming_and_resizing_a_type_reaches_booked_lessons_but_removes_nobody(repo, booking, schedule):
    booking.book(ALICE, SAT_6PM, 3)
    clinic = LessonType(id="group", name="Cardio Tennis", capacity=2)
    schedule.change(CoachSettings(lesson_types=(PRIVATE, clinic)))
    slot = shown(repo, SAT)[18].slot
    assert (slot.type_name, slot.capacity, slot.off_schedule) == ("Cardio Tennis", 3, False)
    assert shown(repo, SUN)[18].slot.capacity == 2


def test_days_off_and_how_far_ahead(repo, booking, schedule):
    schedule.change(CoachSettings(days_off=(DaysOff(first=SAT, last=SAT),), days_ahead=4))
    assert shown(repo, SAT) == {} and len(shown(repo, SUN)) == 5
    assert shown(repo, date(2026, 12, 21)) == {}  # today is the 17th, so the 20th is the last day


def test_a_day_called_off_for_rain_stays_called_off(repo, booking, schedule):
    booking.rain_cancel(SAT, SAT)
    schedule.change(CoachSettings(weekly_times=weekly((9, "group"))))
    assert {v.state for v in shown(repo, SAT).values()} == {"cancelled"}


def test_rules_apply_to_the_waitlist_and_swaps(booking, schedule):
    schedule.change(CoachSettings(waitlist_max=0, swap_cutoff_hours=72))
    booking.book(ALICE, SAT_9, 1)
    booking.book(BOB, datetime(2026, 12, 20, 9), 1)
    with pytest.raises(RuleError, match="waitlist"):
        booking.book(CARA, SAT_9, 1)
    with pytest.raises(RuleError, match="72 hours"):
        booking.request_swap(ALICE, datetime(2026, 12, 20, 9))


def test_types_of_the_same_size_cannot_be_swapped(booking, schedule):
    kids = LessonType(id="kids", name="Kids lesson", capacity=1)
    schedule.change(CoachSettings(lesson_types=(PRIVATE, kids), weekly_times=weekly((9, "private"), (10, "kids"))))
    booking.book(ALICE, datetime(2026, 12, 20, 9), 1)
    booking.book(BOB, datetime(2026, 12, 20, 10), 1)
    with pytest.raises(RuleError, match="private lesson and a kids lesson"):
        booking.request_swap(ALICE, datetime(2026, 12, 20, 10))


def test_type_names_inside_a_sentence(repo):
    slot = repo.slot_at(SAT_9)
    names = {}
    for name in ("Private lesson", "Cardio Tennis", "VIP"):
        slot.type_name = name
        names[name] = kind(slot)
    assert names == {"Private lesson": "private lesson", "Cardio Tennis": "Cardio Tennis", "VIP": "VIP"}


@pytest.mark.parametrize(
    "changes",
    [
        {"lesson_types": []},
        {"lesson_types": [PRIVATE, GROUP, {"id": "x", "name": " private  LESSON ", "capacity": 1}]},
        {"lesson_types": [PRIVATE]},  # the group times are left without a type
        {"weekly_times": weekly((9, "private"), (9, "group"))},
        {"weekly_times": [{"weekday": 0, "time": "09:00:30", "type_id": "private"}]},
        {"days_off": [{"first": "2026-12-20", "last": "2026-12-19"}]},
        {"days_ahead": 0},
    ],
)
def test_settings_that_make_no_sense_are_refused(changes):
    with pytest.raises(ValidationError):
        CoachSettings(**changes)


def test_a_database_from_before_the_settings_page_still_opens(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    with create_engine(url).begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE slots (id INTEGER PRIMARY KEY, starts_at DATETIME NOT NULL UNIQUE, "
                "capacity INTEGER NOT NULL, cancelled BOOLEAN NOT NULL)"
            )
        )
        conn.execute(text("INSERT INTO slots VALUES (1, '2026-12-19 18:00:00.000000', 4, 0)"))
    repo = SqlRepository(url)
    slot = repo.slot_at(SAT_6PM)
    assert (slot.type_id, slot.type_name, slot.on_offer) == ("group", "Group lesson", True)
    assert repo.add_booking(slot.id, ALICE, 2) is not None and NOW < slot.starts_at
