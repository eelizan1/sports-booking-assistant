"""The dashboard API: sign-in, what it returns, and the text simulator (with a scripted fake Claude)."""

import os
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from booking_assistant.bootstrap import build_app
from booking_assistant.config import Settings
from booking_assistant.web import auth
from booking_assistant.web.app import create_server
from tests.fakes import FakeClaude, text, tool

PASSWORD = "a-long-test-password"
COACH, ALICE, BOB, NEW = "+15550000000", "+15550000001", "+15550000002", "+15553000001"


@pytest.fixture
def make_client(tmp_path):
    def make(*script, **changes):
        values = {
            "database_url": os.getenv("TEST_DATABASE_URL", "").strip() or f"sqlite:///{tmp_path / 'web.db'}",
            "app_password": PASSWORD,
            "coach_phone": COACH,
            "enable_test_tools": "true",
            **changes,
        }
        booking_app = build_app(Settings(**values), FakeClaude(*script))
        booking_app.reset()
        # https, because the cookie is Secure when the tests run on PostgreSQL
        client = TestClient(create_server(booking_app), base_url="https://test", headers={auth.APP_HEADER: "1"})
        client.booking_app = booking_app
        return client

    return make


@pytest.fixture
def signed_in(make_client):
    def make(*script, **changes):
        client = make_client(*script, **changes)
        assert client.post("/api/login", json={"password": PASSWORD}).status_code == 200
        return client

    return make


def add_clients(client) -> None:
    """A new app has no clients."""
    client.booking_app.repo.set_client_name(ALICE, "Alice")
    client.booking_app.repo.set_client_name(BOB, "Bob")


def free_slot(days=3, hour=9) -> datetime:
    day = Settings().now().date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, hour)


def shown(client, starts_at) -> dict:
    return next(s for s in client.get("/api/dashboard").json()["slots"] if s["starts_at"] == starts_at.isoformat())


# ---- sign-in -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/dashboard"),
        ("GET", f"/api/conversations/{ALICE}"),
        ("GET", "/api/settings"),
        ("POST", "/api/settings"),
        ("POST", "/api/test/text"),
        ("POST", "/api/test/expire-swaps"),
        ("POST", "/api/test/reset"),
    ],
)
def test_everything_needs_sign_in(make_client, method, path):
    response = make_client().request(method, path, json={} if method == "POST" else None)
    assert response.status_code == 401 and response.json() == {"error": "signed_out"}


def test_sign_in_and_out(make_client):
    client = make_client()
    assert client.get("/api/session").json() == {"signed_in": False, "test_tools": False}
    assert client.post("/api/login", json={"password": "nope"}).json() == {"error": "wrong_password"}
    cookie = client.post("/api/login", json={"password": PASSWORD}).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/session").json() == {"signed_in": True, "test_tools": True}
    client.post("/api/logout")
    assert client.get("/api/dashboard").status_code == 401


def test_forged_and_expired_cookies_are_refused(monkeypatch):
    good = auth.make_token(PASSWORD)
    expires, signature = good.split(".")
    for token in (None, "", "x", "1.é", f"{int(expires) + 1}.{signature}", auth.make_token("another password")):
        assert not auth.token_valid(PASSWORD, token)
    assert auth.token_valid(PASSWORD, good)
    monkeypatch.setattr(auth.time, "time", lambda: int(expires) + 1)
    assert not auth.token_valid(PASSWORD, good)


def test_sign_in_pauses_after_many_wrong_passwords(make_client):
    client = make_client()
    for _ in range(auth.MAX_FAILURES):
        assert client.post("/api/login", json={"password": "guess"}).status_code == 401
    assert client.post("/api/login", json={"password": PASSWORD}).status_code == 429


def test_hosted_app_without_a_safe_password_lets_nobody_in(make_client):
    client = make_client(app_password="booking", railway_environment="production")
    assert client.post("/api/login", json={"password": "booking"}).json() == {"error": "no_password_set"}


def test_requests_from_other_sites_are_refused(signed_in):
    assert signed_in().get("/api/dashboard", headers={auth.APP_HEADER: ""}).status_code == 403


def test_health_check_is_open(make_client):
    assert make_client().get("/healthz").json() == {"status": "ok"}


# ---- what the screens read ------------------------------------------------------


def test_dashboard_shows_slots_with_their_clients(signed_in):
    client = signed_in()
    add_clients(client)
    at = free_slot()
    client.booking_app.booking.book(ALICE, at, 1)
    client.booking_app.booking.book(BOB, at, 1)  # waitlisted
    slot = shown(client, at)
    assert (slot["state"], slot["seats_taken"], slot["capacity"], slot["group"]) == ("full", 1, 1, False)
    assert slot["clients"] == [{"phone": ALICE, "name": "Alice", "players": 1}] and slot["waiting"] == 1
    client.booking_app.booking.cancel(ALICE)
    assert shown(client, at)["cancellations"] == 1
    data = client.get("/api/dashboard").json()
    assert data["coach_phone"] == COACH and {"phone": BOB, "name": "Bob"} in data["clients"]


def test_swaps_are_listed_and_can_be_expired(signed_in):
    client = signed_in()
    add_clients(client)
    booking = client.booking_app.booking
    booking.book(ALICE, free_slot(3), 1)
    booking.book(BOB, free_slot(4), 1)
    booking.request_swap(ALICE, free_slot(4))
    (swap,) = client.get("/api/dashboard").json()["swaps"]
    assert (swap["requester"]["name"], swap["holder"]["name"], swap["status"]) == ("Alice", "Bob", "pending")
    client.post("/api/test/expire-swaps")
    assert client.get("/api/dashboard").json()["swaps"][0]["status"] == "expired"


def test_new_days_get_open_slots_while_the_server_keeps_running(signed_in, monkeypatch):
    today = Settings().now()
    monkeypatch.setattr(Settings, "now", lambda self: today)
    client = signed_in()
    before = client.get("/api/dashboard").json()["slots"][-1]["starts_at"]
    today += timedelta(days=1)  # the clock above reads this variable
    after = client.get("/api/dashboard").json()["slots"][-1]["starts_at"]
    assert datetime.fromisoformat(after) - datetime.fromisoformat(before) == timedelta(days=1)


# ---- text simulator --------------------------------------------------------------


def test_text_books_a_lesson_and_alerts_the_coach(signed_in):
    at = free_slot()
    booking_call = tool("book_lesson", day=f"{at:%Y-%m-%d}", start_time=f"{at:%H:%M}")
    client = signed_in([booking_call], [text("You're booked!")])
    add_clients(client)
    assert client.post("/api/test/text", json={"phone": "(555) 000-0001", "text": "yes"}).json() == {"ok": True}
    chat = client.get(f"/api/conversations/{ALICE}").json()
    assert [(m["direction"], m["body"]) for m in chat] == [("in", "yes"), ("out", "You're booked!")]
    (alert,) = client.get(f"/api/conversations/{COACH}").json()
    assert alert["automatic"] and alert["body"].startswith("New booking: Alice")
    assert shown(client, at)["state"] == "full"


@pytest.mark.parametrize("body", [{"phone": "12", "text": "hi"}, {"phone": NEW, "text": "  "}, {"phone": NEW}])
def test_bad_texts_are_refused(signed_in, body):
    response = signed_in().post("/api/test/text", json=body)
    assert response.status_code == 400 and response.json() == {"error": "bad_request"}


def test_only_people_who_text_in_are_clients_until_a_reset(signed_in):
    client = signed_in([text("Hi! What's your name?")])
    assert client.get("/api/dashboard").json()["clients"] == []
    client.post("/api/test/text", json={"phone": NEW, "text": "hello"})
    assert [c["phone"] for c in client.get("/api/dashboard").json()["clients"]] == [NEW]
    assert client.post("/api/test/reset", json={"confirm": "yes"}).status_code == 400
    assert len(client.get(f"/api/conversations/{NEW}").json()) == 2
    assert client.post("/api/test/reset", json={"confirm": "delete everything"}).status_code == 200
    assert client.get(f"/api/conversations/{NEW}").json() == []
    data = client.get("/api/dashboard").json()
    assert data["clients"] == [] and data["slots"]


def test_without_test_tools_there_is_no_simulator(signed_in):
    client = signed_in(enable_test_tools="false")
    assert client.get("/api/session").json() == {"signed_in": True, "test_tools": False}
    assert client.post("/api/test/text", json={"phone": NEW, "text": "hi"}).status_code == 404


# ---- the coach's settings ----------------------------------------------------------


def test_coach_changes_the_settings(signed_in):
    client = signed_in()
    at = free_slot()
    client.booking_app.booking.book(ALICE, at, 1)
    settings = client.get("/api/settings").json()
    assert [t["name"] for t in settings["lesson_types"]] == ["Private lesson", "Group lesson"]

    settings |= {"weekly_times": [], "days_ahead": 1}
    assert client.post("/api/settings", json=settings).json() == settings == client.get("/api/settings").json()
    data = client.get("/api/dashboard").json()
    upcoming = [s for s in data["slots"] if s["starts_at"] > data["now"]]
    assert [(s["starts_at"], s["off_schedule"]) for s in upcoming] == [(at.isoformat(), True)]
    assert upcoming[0]["lesson_type"] == "Private lesson" and data["days_ahead"] == 1


def test_bad_settings_change_nothing(signed_in):
    client = signed_in()
    before = client.get("/api/settings").json()
    response = client.post("/api/settings", json=before | {"lesson_types": []})
    assert response.status_code == 400 and client.get("/api/settings").json() == before
