"""Reference implementation: event store with optimistic concurrency, idempotency, and snapshots."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from events import Event


class ConcurrencyError(RuntimeError):
    """Raised on optimistic concurrency version conflict."""


@dataclass(frozen=True)
class Snapshot:
    stream_id: str
    version: int
    state: dict[str, Any]


class EventStore:
    def __init__(self) -> None:
        self._streams: dict[str, list[Event]] = {}
        self._commands: dict[tuple[str, str], list[Event]] = {}
        self._snapshots: dict[str, Snapshot] = {}

    def append(
        self,
        stream_id: str,
        expected_version: int,
        events: Sequence[dict[str, Any]],
        *,
        command_id: str | None = None,
    ) -> list[Event]:
        if command_id is not None:
            cmd_key = (stream_id, command_id)
            if cmd_key in self._commands:
                return [
                    Event(
                        stream_id=e.stream_id,
                        version=e.version,
                        event_type=e.event_type,
                        schema_version=e.schema_version,
                        payload=copy.deepcopy(e.payload),
                        command_id=e.command_id,
                    )
                    for e in self._commands[cmd_key]
                ]

        stream = self._streams.setdefault(stream_id, [])
        current_version = len(stream)
        if current_version != expected_version:
            raise ConcurrencyError(
                f"Stream {stream_id!r} version conflict: expected {expected_version}, actual {current_version}"
            )

        appended: list[Event] = []
        ver = current_version
        for raw in events:
            ver += 1
            ev = Event(
                stream_id=stream_id,
                version=ver,
                event_type=str(raw["event_type"]),
                schema_version=int(raw.get("schema_version", 2)),
                payload=copy.deepcopy(dict(raw["payload"])),
                command_id=command_id,
            )
            appended.append(ev)

        stream.extend(appended)
        if command_id is not None:
            self._commands[(stream_id, command_id)] = list(appended)
        return list(appended)

    def read_stream(self, stream_id: str, *, from_version: int = 1) -> list[Event]:
        return [
            Event(
                stream_id=e.stream_id,
                version=e.version,
                event_type=e.event_type,
                schema_version=e.schema_version,
                payload=copy.deepcopy(e.payload),
                command_id=e.command_id,
            )
            for e in self._streams.get(stream_id, [])
            if e.version >= from_version
        ]

    def stream_version(self, stream_id: str) -> int:
        return len(self._streams.get(stream_id, []))

    def save_snapshot(self, snapshot: Snapshot) -> None:
        self._snapshots[snapshot.stream_id] = Snapshot(
            stream_id=snapshot.stream_id,
            version=snapshot.version,
            state=copy.deepcopy(snapshot.state),
        )

    def load_snapshot(self, stream_id: str) -> Snapshot | None:
        snap = self._snapshots.get(stream_id)
        if snap is None:
            return None
        return Snapshot(
            stream_id=snap.stream_id,
            version=snap.version,
            state=copy.deepcopy(snap.state),
        )
