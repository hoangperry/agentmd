# Task: `hh08_event_sourcing` — Event-Sourced Order & Inventory Aggregate

Implement a 4-file event-sourced order/inventory engine (`events.py`, `store.py`, `projections.py`, `replay.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `events.py`
- `@dataclass(frozen=True) class Event`:
  - `stream_id: str`
  - `version: int` (1-based strictly sequential per stream)
  - `event_type: str` (`"OrderCreated"`, `"ItemAdded"`, `"ItemRemoved"`, `"OrderCancelled"`, `"OrderShipped"`)
  - `schema_version: int` (`1` or `2`)
  - `payload: dict[str, Any]`
  - `command_id: str | None = None`
- `upcast_event(event: Event) -> Event`:
  - Backward-compatible schema upcaster `v1 -> v2`!
  - If `event.schema_version >= 2`: return unchanged (with shallow copy of payload).
  - For `schema_version == 1`:
    - `"ItemAdded"` v1 payload `{"sku": str, "qty": int, "price_cents": int}` -> v2 payload `{"sku": str, "qty": int, "unit_price_cents": int, "currency": "USD"}` (renames `price_cents` -> `unit_price_cents` and adds default `"currency": "USD"` if missing).
    - `"OrderCreated"` v1 payload `{"customer": str}` -> v2 payload `{"customer": str, "currency": "USD"}` (adds default `"currency": "USD"` if missing).
    - Other event types: preserve payload and set `schema_version = 2`.
  - Always returns an `Event` with `schema_version == 2` without mutating the input event.

### 2. `store.py`
- `class ConcurrencyError(RuntimeError): pass`
- `@dataclass(frozen=True) class Snapshot`:
  - `stream_id: str`
  - `version: int`
  - `state: dict[str, Any]`
- `class EventStore`:
  - In-memory (or optional JSON-serializable) per-stream append-only event store with optimistic concurrency and command idempotency:
  - `append(stream_id: str, expected_version: int, events: Sequence[dict[str, Any]], *, command_id: str | None = None) -> list[Event]`:
    - Each item in `events` is a dict `{"event_type": str, "payload": dict, "schema_version": int (default 2)}`.
    - **Idempotent command deduplication**: if `command_id` is not `None` and was ALREADY committed on `stream_id`, MUST NOT append duplicate events and MUST return the exact previously committed `list[Event]` for that `command_id` (even if `expected_version` is now older than current stream version!).
    - **Optimistic concurrency**: if `current_version != expected_version`, raise `ConcurrencyError` WITHOUT appending any events!
    - Atomically assign sequential versions `expected_version + 1, expected_version + 2, ...`, store all events, record `command_id`, and return newly appended `list[Event]`.
  - `read_stream(stream_id: str, *, from_version: int = 1) -> list[Event]`:
    - Return events with `event.version >= from_version` in strictly ascending version order.
  - `stream_version(stream_id: str) -> int`: return `0` if stream has no events, else latest version.
  - `save_snapshot(snapshot: Snapshot) -> None` and `load_snapshot(stream_id: str) -> Snapshot | None`:
    - Store/retrieve deep-copied snapshot (no external mutation leakage!).

### 3. `projections.py`
- `initial_order_state(stream_id: str) -> dict[str, Any]`:
  - Returns `{"order_id": stream_id, "version": 0, "status": "NEW", "customer": None, "currency": "USD", "items": {}, "total_cents": 0}`.
- `apply_event(state: dict[str, Any], event: Event) -> dict[str, Any]`:
  - Upcasts `event` via `upcast_event(event)` FIRST so v1 and v2 events are handled identically!
  - Returns a **new** state dict (does NOT mutate caller's `state` dict in place!).
  - Updates `"version": event.version`.
  - State transitions:
    - `"OrderCreated"`: sets `status = "OPEN"`, `customer = payload["customer"]`, `currency = payload.get("currency", "USD")`.
    - `"ItemAdded"`: requires `status == "OPEN"` (else `ValueError`), adds/increments `items[sku] = {"qty": existing_qty + qty, "unit_price_cents": unit_price_cents}` and recomputes `total_cents = sum(v["qty"] * v["unit_price_cents"] for v in items.values())`.
    - `"ItemRemoved"`: requires `status == "OPEN"` (else `ValueError`), decrements `qty` by `payload["qty"]` (removing `sku` if `<= 0`) and recomputes `total_cents`.
    - `"OrderShipped"`: requires `status == "OPEN"` and non-empty `items` (else `ValueError`), sets `status = "SHIPPED"`.
    - `"OrderCancelled"`: requires `status == "OPEN"` (cannot cancel `"SHIPPED"` -> `ValueError`), sets `status = "CANCELLED"`.
- `build_inventory_projection(store: EventStore, stream_ids: Sequence[str]) -> dict[str, int]`:
  - Replays all specified streams and computes net reserved/shipped quantities per SKU across all non-cancelled (`status in {"OPEN", "SHIPPED"}`) orders (cancelled orders release their inventory back to `0`!). Returns `{sku: total_qty}` excluding zero-quantity SKUs.

### 4. `replay.py`
- `replay_full(store: EventStore, stream_id: str) -> dict[str, Any]`:
  - Fold all events from version 1 over `initial_order_state(stream_id)`.
- `replay_from_snapshot(store: EventStore, stream_id: str) -> dict[str, Any]`:
  - Load snapshot if present (deep copy its `state`), read only tail events with `from_version = snapshot.version + 1`, and fold them over the snapshot state. If no snapshot exists, equivalent to `replay_full`.
  - MUST produce **exact identical state** to `replay_full(store, stream_id)`!
- `take_snapshot(store: EventStore, stream_id: str) -> Snapshot`:
  - Computes current state via `replay_from_snapshot`, persists a `Snapshot(stream_id, state["version"], state)` into `store`, and returns it.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
