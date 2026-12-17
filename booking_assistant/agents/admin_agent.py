"""Coach-facing agent: looks at the schedule and calls off days for rain (with a confirm step)."""

from __future__ import annotations

from datetime import date, datetime

import anthropic

from .. import templates
from ..errors import RuleError
from ..ports import Repository
from ..services.booking import BookingService
from .base import DAY, HISTORY_NOTE, AgentReply, Tool, ToolAgent, date_context, parse_day

SYSTEM_PROMPT = """You are the text-message assistant for a tennis and pickleball coach. The coach texts you to \
check their schedule and to call off lessons.

How you write: these are SMS messages. Keep replies short and plain, no markdown, no emojis. When listing \
lessons, one line per lesson: day and time, type, and who (name and status), plus any waitlist.

How to help:
- For questions about bookings ("anything upcoming?", "what's on this week?", "am I free Saturday?"), call \
list_bookings with the right date range. "Upcoming" with no period means the next 14 days.
- Never state bookings from memory. Always look them up for the current message.
- To call off lessons (rain, courts closed): first call preview_cancellation and tell the coach exactly \
which lessons and clients it affects, then ask them to confirm. Only after they reply yes in a new message, \
call confirm_cancellation. Every affected client gets a text automatically.
- If a tool returns an error, explain it simply.
- The coach also gets automatic texts in this chat ("New booking: ..." and "Paid: ..."). Those were sent by \
the system, not written by you; you don't need to repeat or explain them.

{history_note}

{date_context}"""


class AdminAgent(ToolAgent):
    def __init__(
        self,
        client: anthropic.Anthropic,
        model: str,
        effort: str,
        repo: Repository,
        booking: BookingService,
    ):
        super().__init__(client, model, effort, repo)
        self._repo = repo
        self._booking = booking
        self._pending: dict[str, tuple[date, date, int]] = {}  # phone -> cancellation awaiting a yes
        self._turn = 0

    def reply(self, phone: str, now: datetime) -> AgentReply:
        self._turn += 1  # a pending cancellation can only be confirmed in a later message
        return super().reply(phone, now)

    def system_prompt(self, phone: str, now: datetime) -> str:
        return SYSTEM_PROMPT.format(history_note=HISTORY_NOTE, date_context=date_context(now))

    def tools(self, phone: str, now: datetime) -> list[Tool]:
        b = self._booking

        def lessons(start: date, end: date) -> list[dict]:
            names = {c.phone: c.name for c in self._repo.list_clients() if c.name}
            return [
                {
                    "when": templates.when(s.slot.starts_at),
                    "type": templates.kind(s.slot),
                    "cancelled": s.slot.cancelled,
                    "seats": f"{sum(x.party_size for x in s.bookings)}/{s.slot.capacity}",
                    "clients": [
                        {
                            "name": names.get(x.phone, x.phone),
                            "players": x.party_size,
                            "status": "paid" if x.status.value == "confirmed" else "awaiting payment",
                        }
                        for x in s.bookings
                    ],
                    "waitlist": s.waiting,
                }
                for s in b.schedule(start, end)
            ]

        def list_bookings(start_day: str, end_day: str) -> dict:
            return {"lessons": lessons(parse_day(start_day), parse_day(end_day))}

        def preview_cancellation(start_day: str, end_day: str) -> dict:
            start, end = sorted((parse_day(start_day), parse_day(end_day)))
            self._pending[phone] = (start, end, self._turn)
            affected = [x for x in lessons(start, end) if not x["cancelled"]]
            return {
                "would_cancel": affected,
                "days": f"{start} to {end}",
                "next_step": "Ask the coach to confirm. Call confirm_cancellation only after they say yes.",
            }

        def confirm_cancellation() -> dict:
            pending = self._pending.get(phone)
            if pending is None:
                raise RuleError("Nothing is waiting to be cancelled. Call preview_cancellation first.")
            if pending[2] == self._turn:
                raise RuleError("The coach hasn't confirmed yet. Ask them first and wait for their yes.")
            del self._pending[phone]
            return {
                "cancelled_days": f"{pending[0]} to {pending[1]}",
                "clients_texted": b.rain_cancel(pending[0], pending[1]),
            }

        def discard_cancellation() -> dict:
            self._pending.pop(phone, None)
            return {"discarded": True}

        dates = {"start_day": DAY, "end_day": DAY}
        return [
            Tool(
                "list_bookings",
                "Booked, held and cancelled lessons and waitlists from start_day to end_day "
                "(inclusive). Use the same date for one day.",
                list_bookings,
                dates,
                ["start_day", "end_day"],
            ),
            Tool(
                "preview_cancellation",
                "Show which lessons would be cancelled from start_day to end_day, and "
                "set it up for the coach to confirm.",
                preview_cancellation,
                dates,
                ["start_day", "end_day"],
            ),
            Tool(
                "confirm_cancellation",
                "Cancel the previewed lessons and text the clients. Only after the coach said yes.",
                confirm_cancellation,
            ),
            Tool("discard_cancellation", "Drop a previewed cancellation the coach said no to.", discard_cancellation),
        ]
