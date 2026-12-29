"""Full and snapshot+tail replay utilities (incomplete starter)."""

from __future__ import annotations

from typing import Any

from store import EventStore, Snapshot


def replay_full(store: EventStore, stream_id: str) -> dict[str, Any]:
    raise NotImplementedError("replay_full not implemented")


def replay_from_snapshot(store: EventStore, stream_id: str) -> dict[str, Any]:
    raise NotImplementedError("replay_from_snapshot not implemented")


def take_snapshot(store: EventStore, stream_id: str) -> Snapshot:
    raise NotImplementedError("take_snapshot not implemented")
