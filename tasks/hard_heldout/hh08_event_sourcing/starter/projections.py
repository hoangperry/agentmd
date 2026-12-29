"""Order aggregate reducer and inventory projection (incomplete starter)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from events import Event
from store import EventStore


def initial_order_state(stream_id: str) -> dict[str, Any]:
    return {
        "order_id": stream_id,
        "version": 0,
        "status": "NEW",
        "customer": None,
        "currency": "USD",
        "items": {},
        "total_cents": 0,
    }


def apply_event(state: dict[str, Any], event: Event) -> dict[str, Any]:
    raise NotImplementedError("apply_event not implemented")


def build_inventory_projection(store: EventStore, stream_ids: Sequence[str]) -> dict[str, int]:
    raise NotImplementedError("build_inventory_projection not implemented")
