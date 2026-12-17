"""Demo payment provider: the link opens the Streamlit app, which confirms the booking.

Swap for a Stripe Checkout adapter with the same create_link() method.
"""

from __future__ import annotations

from ..models import Booking


class FakePayments:
    def __init__(self, app_url: str):
        self._app_url = app_url.rstrip("/")

    def create_link(self, booking: Booking) -> str:
        return f"{self._app_url}/?pay={booking.id}"
