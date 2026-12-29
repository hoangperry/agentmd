"""Reference implementation: pure order aggregate reducer and inventory projection."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from typing import Any

from events import Event, upcast_event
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


def _recompute_total(items: dict[str, dict[str, int]]) -> int:
    return sum(int(v["qty"]) * int(v["unit_price_cents"]) for v in items.values())


def apply_event(state: dict[str, Any], event: Event) -> dict[str, Any]:
    ev = upcast_event(event)
    nxt = copy.deepcopy(state)
    nxt["version"] = ev.version
    etype = ev.event_type
    p = ev.payload

    if etype == "OrderCreated":
        if nxt["status"] != "NEW":
            raise ValueError(f"OrderCreated invalid in status {nxt['status']}")
        nxt["status"] = "OPEN"
        nxt["customer"] = p["customer"]
        nxt["currency"] = p.get("currency", "USD")
    elif etype == "ItemAdded":
        if nxt["status"] != "OPEN":
            raise ValueError(f"ItemAdded invalid in status {nxt['status']}")
        sku = str(p["sku"])
        qty = int(p["qty"])
        price = int(p["unit_price_cents"])
        if qty <= 0 or price < 0:
            raise ValueError("qty must be > 0 and unit_price_cents >= 0")
        existing = nxt["items"].get(sku)
        new_qty = (existing["qty"] if existing else 0) + qty
        nxt["items"][sku] = {"qty": new_qty, "unit_price_cents": price}
        nxt["total_cents"] = _recompute_total(nxt["items"])
    elif etype == "ItemRemoved":
        if nxt["status"] != "OPEN":
            raise ValueError(f"ItemRemoved invalid in status {nxt['status']}")
        sku = str(p["sku"])
        qty = int(p["qty"])
        if qty <= 0:
            raise ValueError("Removed qty must be > 0")
        existing = nxt["items"].get(sku)
        if existing is not None:
            rem = existing["qty"] - qty
            if rem <= 0:
                del nxt["items"][sku]
            else:
                nxt["items"][sku]["qty"] = rem
        nxt["total_cents"] = _recompute_total(nxt["items"])
    elif etype == "OrderShipped":
        if nxt["status"] != "OPEN":
            raise ValueError(f"OrderShipped invalid in status {nxt['status']}")
        if not nxt["items"]:
            raise ValueError("Cannot ship an empty order")
        nxt["status"] = "SHIPPED"
    elif etype == "OrderCancelled":
        if nxt["status"] != "OPEN":
            raise ValueError(f"OrderCancelled invalid in status {nxt['status']}")
        nxt["status"] = "CANCELLED"
    else:
        raise ValueError(f"Unknown event_type: {etype!r}")

    return nxt


def build_inventory_projection(store: EventStore, stream_ids: Sequence[str]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for sid in stream_ids:
        state = initial_order_state(sid)
        for ev in store.read_stream(sid, from_version=1):
            state = apply_event(state, ev)
        if state["status"] in {"OPEN", "SHIPPED"}:
            for sku, info in state["items"].items():
                q = int(info["qty"])
                if q > 0:
                    totals[sku] = totals.get(sku, 0) + q
    return {k: totals[k] for k in sorted(totals) if totals[k] > 0}
