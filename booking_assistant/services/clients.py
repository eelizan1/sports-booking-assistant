"""Client lookups shared by the services."""

from __future__ import annotations

from ..ports import ClientRepository


def client_name(clients: ClientRepository, phone: str) -> str:
    """The client's name, or their number until they give one."""
    client = next((c for c in clients.list_clients() if c.phone == phone), None)
    return client.name if client and client.name else phone
