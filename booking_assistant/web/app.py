"""The FastAPI server: a health check and the dashboard API."""

from __future__ import annotations

from fastapi import FastAPI

from ..bootstrap import App
from .dashboard import add_dashboard


def create_server(booking_app: App) -> FastAPI:
    server = FastAPI(title="Sports Booking Assistant", docs_url=None, redoc_url=None, openapi_url=None)

    @server.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    add_dashboard(server, booking_app)
    return server
