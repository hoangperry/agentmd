"""Event store with optimistic concurrency and snapshots (incomplete starter)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from events import Event


class ConcurrencyError(RuntimeError):
    pass


@dataclass(frozen=True)
class Snapshot:
    stream_id: str
    version: int
    state: dict[str, Any]


class EventStore:
    def __init__(self) -> None:
        self._streams: dict[str, list[Event]] = {}

    def append(
        self,
        stream_id: str,
        expected_version: int,
        events: Sequence[dict[str, Any]],
        *,
        command_id: str | None = None,
    ) -> list[Event]:
        # BUG: no concurrency check or command idempotency
        stream = self._streams.setdefault(stream_id, [])
        out: list[Event] = []
        for raw in events:
            ev = Event(
                stream_id=stream_id,
                version=len(stream) + 1,
                event_type=raw["event_type"],
                schema_version=raw.get("schema_version", 2),
                payload=dict(raw["payload"]),
                command_id=command_id,
            )
            stream.append(ev)
            out.append(ev)
        return out

    def read_stream(self, stream_id: str, *, from_version: int = 1) -> list[Event]:
        return [e for e in self._streams.get(stream_id, []) if e.version >= from_version]

    def stream_version(self, stream_id: str) -> int:
        return len(self._streams.get(stream_id, []))

    def save_snapshot(self, snapshot: Snapshot) -> None:
        raise NotImplementedError("save_snapshot not implemented")

    def load_snapshot(self, stream_id: str) -> Snapshot | None:
        return None
