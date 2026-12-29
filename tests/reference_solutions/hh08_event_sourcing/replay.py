"""Reference implementation: full and snapshot+tail replay utilities."""

from __future__ import annotations

import copy
from typing import Any

from projections import apply_event, initial_order_state
from store import EventStore, Snapshot


def replay_full(store: EventStore, stream_id: str) -> dict[str, Any]:
    state = initial_order_state(stream_id)
    for ev in store.read_stream(stream_id, from_version=1):
        state = apply_event(state, ev)
    return state


def replay_from_snapshot(store: EventStore, stream_id: str) -> dict[str, Any]:
    snap = store.load_snapshot(stream_id)
    if snap is None:
        return replay_full(store, stream_id)
    state = copy.deepcopy(snap.state)
    for ev in store.read_stream(stream_id, from_version=snap.version + 1):
        state = apply_event(state, ev)
    return state


def take_snapshot(store: EventStore, stream_id: str) -> Snapshot:
    state = replay_from_snapshot(store, stream_id)
    snap = Snapshot(stream_id=stream_id, version=int(state["version"]), state=copy.deepcopy(state))
    store.save_snapshot(snap)
    return Snapshot(stream_id=snap.stream_id, version=snap.version, state=copy.deepcopy(snap.state))
