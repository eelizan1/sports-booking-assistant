"""Settings that differ between your own computer and a hosted app."""

import pytest

from booking_assistant.config import Settings

POSTGRES = "postgresql://localhost/booking"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in ("DATABASE_URL", "APP_PASSWORD", "ENABLE_TEST_TOOLS", "RAILWAY_ENVIRONMENT_NAME", "TIMEZONE"):
        monkeypatch.delenv(name, raising=False)


def test_blank_database_url_means_sqlite(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", " ")
    settings = Settings()
    assert settings.database_url.startswith("sqlite") and not settings.hosted
    assert settings.test_tools and settings.app_password_safe


@pytest.mark.parametrize("hosted", [{"database_url": POSTGRES}, {"railway_environment": "production"}])
def test_hosted_needs_its_own_password_and_turns_test_tools_off(hosted):
    settings = Settings(**hosted)
    assert settings.hosted and not settings.test_tools and not settings.app_password_safe
    assert Settings(**hosted, app_password="a-long-password").app_password_safe
    assert Settings(**hosted, enable_test_tools="true").test_tools


def test_now_is_the_coachs_time():
    ahead = Settings(timezone="Asia/Tokyo").now() - Settings(timezone="UTC").now()
    assert Settings().now().tzinfo is None
    assert round(ahead.total_seconds() / 3600) == 9
