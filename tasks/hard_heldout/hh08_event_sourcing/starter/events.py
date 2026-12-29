"""Event definitions and v1->v2 upcaster (incomplete starter)."""

from __future__ import annotations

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
    # BUG: no v1->v2 upcasting implemented
    return event
