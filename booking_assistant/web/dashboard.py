"""The /api routes for the React dashboard.

Everything except sign-in needs the session cookie (see auth.py). Errors are {"error": code}. The simulator's
routes under /api/test only exist when ENABLE_TEST_TOOLS is on.
"""

from __future__ import annotations

import hmac
from datetime import timedelta

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ..bootstrap import App
from ..coach_settings import MAX_DAYS_AHEAD, CoachSettings
from ..services.calendar import week_of
from . import auth
from .schemas import (
    DashboardOut,
    LoginBody,
    MessageOut,
    PersonOut,
    Phone,
    ResetBody,
    SessionOut,
    SlotClientOut,
    SlotOut,
    SwapOut,
    TextBody,
)

HISTORY_WEEKS = 12  # how far back the calendar goes


class ApiError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def dashboard_data(booking_app: App) -> DashboardOut:
    """Everything the screens show, read in one go, so they never mix old and new rows."""
    settings, now = booking_app.settings, booking_app.settings.now()
    clients = booking_app.repo.list_clients()
    names = {c.phone: c.name for c in clients}

    def person(phone: str) -> PersonOut:
        return PersonOut(phone=phone, name=names.get(phone))

    first = week_of(now.date())[0] - timedelta(weeks=HISTORY_WEEKS)
    last = now.date() + timedelta(days=MAX_DAYS_AHEAD)  # also lessons booked before the coach lowered days_ahead
    return DashboardOut(
        now=now,
        days_ahead=booking_app.schedule.settings().days_ahead,
        coach_phone=settings.coach_phone,
        clients=[person(c.phone) for c in clients],
        slots=[
            SlotOut(
                id=v.slot.id,
                starts_at=v.slot.starts_at,
                lesson_type=v.slot.type_name,
                group=v.slot.is_group,
                capacity=v.slot.capacity,
                seats_taken=v.seats_taken,
                state=v.state,
                clients=[
                    SlotClientOut(phone=b.phone, name=names.get(b.phone), players=b.party_size) for b in v.bookings
                ],
                waiting=v.waiting,
                cancellations=v.cancellations,
                off_schedule=v.slot.off_schedule,
            )
            for v in booking_app.calendar.views(first, last)
        ],
        swaps=[
            SwapOut(
                id=s.request.id,
                requester=person(s.requester),
                holder=person(s.holder),
                offered_at=s.offered.starts_at,
                wanted_at=s.wanted.starts_at,
                lesson_type=s.wanted.type_name,
                status=s.request.status.value,
                expires_at=s.request.expires_at,
            )
            for s in reversed(booking_app.booking.swap_history())
        ],
    )


def add_dashboard(server: FastAPI, booking_app: App) -> None:
    """Add the /api routes to the web server."""
    settings = booking_app.settings
    throttle = auth.LoginThrottle()

    # ---- checks and errors ------------------------------------------------

    def from_dashboard(request: Request, response: Response) -> None:
        response.headers["Cache-Control"] = "no-store"
        if request.headers.get(auth.APP_HEADER) != "1":
            raise ApiError(403, "not_allowed")

    def is_signed_in(request: Request) -> bool:
        return settings.app_password_safe and auth.token_valid(settings.app_password, request.cookies.get(auth.COOKIE))

    def signed_in(request: Request) -> None:
        if not is_signed_in(request):
            raise ApiError(401, "signed_out")

    def error(status: int, code: str) -> JSONResponse:
        return JSONResponse({"error": code}, status_code=status, headers={"Cache-Control": "no-store"})

    @server.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        return error(exc.status, exc.code)

    @server.exception_handler(RequestValidationError)
    async def bad_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        return error(400, "bad_request")

    public = APIRouter(prefix="/api", dependencies=[Depends(from_dashboard)])
    private = APIRouter(prefix="/api", dependencies=[Depends(from_dashboard), Depends(signed_in)])
    test_tools = APIRouter(prefix="/test")

    # ---- sign-in ----------------------------------------------------------

    @public.get("/session")
    def session_state(request: Request) -> SessionOut:
        signed = is_signed_in(request)
        return SessionOut(signed_in=signed, test_tools=signed and settings.test_tools)

    @public.post("/login")
    def login(body: LoginBody, response: Response) -> SessionOut:
        if not settings.app_password_safe:
            raise ApiError(503, "no_password_set")
        if throttle.blocked():
            raise ApiError(429, "too_many_tries")
        if not hmac.compare_digest(body.password.encode(), settings.app_password.encode()):
            throttle.record_failure()
            raise ApiError(401, "wrong_password")
        response.set_cookie(
            auth.COOKIE,
            auth.make_token(settings.app_password),
            max_age=auth.SESSION_DAYS * 86400,
            path="/api",
            httponly=True,
            samesite="strict",
            secure=settings.hosted,  # a local run is plain http
        )
        return SessionOut(signed_in=True, test_tools=settings.test_tools)

    @public.post("/logout")
    def logout(response: Response) -> SessionOut:
        response.delete_cookie(auth.COOKIE, path="/api", httponly=True, samesite="strict", secure=settings.hosted)
        return SessionOut(signed_in=False)

    # ---- what the screens read ---------------------------------------------

    @private.get("/dashboard")
    def dashboard() -> DashboardOut:
        booking_app.refresh()
        return dashboard_data(booking_app)

    @private.get("/conversations/{phone}")
    def conversation(phone: Phone) -> list[MessageOut]:
        booking_app.refresh()
        return [
            MessageOut(
                id=m.id, direction=m.direction, automatic=m.author == "system", body=m.body, sent_at=m.created_at
            )
            for m in booking_app.repo.conversation(phone)
        ]

    # ---- the coach's settings ------------------------------------------------

    @private.get("/settings")
    def coach_settings() -> CoachSettings:
        return booking_app.schedule.settings()

    @private.post("/settings")
    def change_coach_settings(body: CoachSettings) -> CoachSettings:
        """Replaces all of them. Booked lessons stay as they are."""
        booking_app.change_coach_settings(body)
        return booking_app.schedule.settings()

    # ---- text simulator and demo controls ------------------------------------

    @test_tools.post("/text")
    def simulator_text(body: TextBody) -> dict:
        """Text the assistant as this phone. Answers once the agent has replied, which can take a minute."""
        booking_app.refresh()
        booking_app.router.handle(body.phone, body.text)
        return {"ok": True}

    @test_tools.post("/expire-swaps")
    def expire_swaps() -> dict:
        """Skip the 24 hour wait, to demo a swap request running out."""
        booking_app.booking.expire_swaps(as_of=settings.now() + timedelta(days=365))
        return {"ok": True}

    @test_tools.post("/reset")
    def reset(_: ResetBody) -> dict:
        booking_app.reset()
        return {"ok": True}

    if settings.test_tools:
        private.include_router(test_tools)
    server.include_router(public)
    server.include_router(private)
