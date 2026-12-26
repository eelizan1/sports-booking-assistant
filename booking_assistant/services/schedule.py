"""Keeps the bookable slots in line with the coach's settings, without ever touching a booked lesson's time or type."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta

from ..coach_settings import CoachSettings, LessonType
from ..models import Slot
from ..ports import CoachSettingsRepository, SlotRepository


def planned_lessons(settings: CoachSettings, start: date) -> dict[datetime, LessonType]:
    """Every lesson on offer from start to the last day clients can book."""
    planned = {}
    for offset in range(settings.days_ahead):
        planned |= settings.lessons_on(start + timedelta(days=offset))
    return planned


def revised_slot(slot: Slot, seats_taken: int, planned: LessonType | None, settings: CoachSettings) -> Slot:
    """The slot as it should be now. planned is what the settings offer at its time, if anything.

    An empty slot follows the settings. A booked lesson that no longer matches them stays as it was booked and takes
    nobody new. A called-off slot stays called off.
    """
    if slot.cancelled:
        return slot
    on_offer = planned is not None and (seats_taken == 0 or planned.id == slot.type_id)
    current = planned if on_offer else settings.lesson_type(slot.type_id)
    if current is None:  # its type was deleted
        return replace(slot, off_schedule=True)
    return replace(
        slot,
        type_id=current.id,
        type_name=current.name,
        capacity=max(current.capacity, seats_taken),
        off_schedule=not on_offer,
    )


class ScheduleService:
    def __init__(
        self,
        settings_repo: CoachSettingsRepository,
        slots: SlotRepository,
        clock: Callable[[], datetime] = datetime.now,
    ):
        self._settings_repo = settings_repo
        self._slots = slots
        self._clock = clock

    def settings(self) -> CoachSettings:
        return self._settings_repo.load_coach_settings() or CoachSettings()

    def change(self, settings: CoachSettings) -> None:
        self._settings_repo.save_coach_settings(settings)
        self.sync()

    def sync(self) -> None:
        """Add, revise and withdraw upcoming slots. Does nothing when they already match."""
        settings, now = self.settings(), self._clock()
        planned = planned_lessons(settings, now.date())
        self._slots.sync_slots(
            now, planned, lambda slot, taken: revised_slot(slot, taken, planned.get(slot.starts_at), settings)
        )
