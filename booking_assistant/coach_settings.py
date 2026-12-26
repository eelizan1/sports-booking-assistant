"""What the coach decides on the dashboard's Settings page: lesson types, weekly hours, days off, booking rules and how
clients pay."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_DAYS_AHEAD = 90

PRIVATE, GROUP = "private", "group"  # the ids of the two types every new schedule starts with


def _one_line(value: str) -> str:
    return " ".join(value.split())


def _whole_minute(value: time) -> time:
    if value.tzinfo or value.second or value.microsecond:
        raise ValueError("not a plain HH:MM time")
    return value


# Texted to clients as typed. Blank when the coach doesn't take that kind of payment.
PaymentHandle = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100), AfterValidator(_one_line)]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class LessonType(_Frozen):
    id: str = Field(pattern=r"^[a-z0-9-]{1,40}$")  # never changes, so a renamed type is still the same type
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40), AfterValidator(_one_line)
    ]
    capacity: int = Field(ge=1, le=20)  # players; more than 1 makes it a group


class WeeklyTime(_Frozen):
    weekday: int = Field(ge=0, le=6)  # Monday is 0
    time: Annotated[time, AfterValidator(_whole_minute)]
    type_id: str


class DaysOff(_Frozen):
    first: date
    last: date

    @model_validator(mode="after")
    def _in_order(self) -> DaysOff:
        if self.last < self.first:
            raise ValueError("days off end before they start")
        return self


def _default_week() -> tuple[WeeklyTime, ...]:
    hours = ((8, PRIVATE), (9, PRIVATE), (10, PRIVATE), (17, PRIVATE), (18, GROUP))
    return tuple(WeeklyTime(weekday=d, time=time(h), type_id=t) for d in range(7) for h, t in hours)


class CoachSettings(_Frozen):
    lesson_types: tuple[LessonType, ...] = Field(
        default=(
            LessonType(id=PRIVATE, name="Private lesson", capacity=1),
            LessonType(id=GROUP, name="Group lesson", capacity=4),
        ),
        min_length=1,
        max_length=20,
    )
    weekly_times: tuple[WeeklyTime, ...] = Field(default_factory=_default_week, max_length=500)
    days_off: tuple[DaysOff, ...] = Field(default=(), max_length=100)

    days_ahead: int = Field(default=28, ge=1, le=MAX_DAYS_AHEAD)  # how far ahead clients can book, counting today
    waitlist_max: int = Field(default=3, ge=0, le=20)
    swap_expiry_hours: int = Field(default=24, ge=1, le=168)  # how long the other client has to answer
    swap_cutoff_hours: int = Field(default=24, ge=0, le=168)  # swaps close this long before either lesson

    venmo: PaymentHandle = ""
    zelle: PaymentHandle = ""

    @model_validator(mode="after")
    def _consistent(self) -> CoachSettings:
        ids = {t.id for t in self.lesson_types}
        names = {t.name.casefold() for t in self.lesson_types}
        if len(ids) < len(self.lesson_types) or len(names) < len(self.lesson_types):
            raise ValueError("two lesson types are the same")
        if any(t.type_id not in ids for t in self.weekly_times):
            raise ValueError("a weekly time uses a lesson type that does not exist")
        if len({(t.weekday, t.time) for t in self.weekly_times}) < len(self.weekly_times):
            raise ValueError("two lessons start at the same time")
        return self

    def lesson_type(self, type_id: str) -> LessonType | None:
        return next((t for t in self.lesson_types if t.id == type_id), None)

    def is_day_off(self, day: date) -> bool:
        return any(d.first <= day <= d.last for d in self.days_off)

    def lessons_on(self, day: date) -> dict[datetime, LessonType]:
        """The lessons on offer that day, by start time."""
        if self.is_day_off(day):
            return {}
        types = {t.id: t for t in self.lesson_types}
        return {
            datetime.combine(day, t.time): types[t.type_id] for t in self.weekly_times if t.weekday == day.weekday()
        }
