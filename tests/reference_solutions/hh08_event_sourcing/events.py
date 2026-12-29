"""Reference implementation: immutable Event dataclass and v1->v2 schema upcaster."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Event:
    stream_id: str
    version: int
    event_type: str
    schema_version: int
    payload: dict[str, Any]
    command_id: str | None = None


def upcast_event(event: Event) -> Event:
    payload = copy.deepcopy(event.payload)
    if event.schema_version >= 2:
        return Event(
            stream_id=event.stream_id,
            version=event.version,
            event_type=event.event_type,
            schema_version=event.schema_version,
            payload=payload,
            command_id=event.command_id,
        )

    if event.schema_version == 1:
        if event.event_type == "ItemAdded":
            if "price_cents" in payload and "unit_price_cents" not in payload:
                payload["unit_price_cents"] = payload.pop("price_cents")
            payload.setdefault("currency", "USD")
        elif event.event_type == "OrderCreated":
            payload.setdefault("currency", "USD")
        return Event(
            stream_id=event.stream_id,
            version=event.version,
            event_type=event.event_type,
            schema_version=2,
            payload=payload,
            command_id=event.command_id,
        )

    raise ValueError(f"Unsupported schema_version: {event.schema_version!r}")
