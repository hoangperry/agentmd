# Task: `h08_cache_lru_ttl` — Thread-Safe LRU + TTL Cache

Fix and harden the buggy LRU+TTL cache in `cache_lru_ttl.py` while preserving its public API using Python 3.11+ standard library only.

## Required Public API (`cache_lru_ttl.py`)

`class LRUTTLCache`:
- `__init__(self, capacity: int, default_ttl: float | None = None, *, clock: Callable[[], float] = time.monotonic)`
  - `capacity` MUST be `>= 0` (raises `ValueError` if `< 0`). When `capacity == 0`, the cache stores no items and every `get` misses cleanly.
  - `default_ttl`, if not `None`, MUST be `> 0` (raises `ValueError` otherwise).
- `get(self, key: Any, default: Any = None) -> Any`
  - **Must correctly distinguish cached `None` from missing keys:** if `set("k", None)` was called and has not expired, `get("k", "fallback")` MUST return `None` and count as a **hit**!
  - If key is absent or expired (`expires_at is not None and clock() >= expires_at`), remove expired entry (if present), increment `misses`, and return `default`.
  - On hit, refresh recency order (move to MRU), increment `hits`, and return the cached value.
- `set(self, key: Any, value: Any, ttl: float | None = None) -> None`
  - If `ttl is not None and ttl <= 0`, raise `ValueError`.
  - Effective TTL is `ttl` if provided else `default_ttl`.
  - If `capacity == 0`, do nothing.
  - Before evicting a live LRU entry due to capacity, purge expired entries first! Only increment `evictions` when a live (non-expired) entry is evicted due to capacity.
  - Updating an existing key refreshes its value, expiration, and MRU recency without increasing count.
- `delete(self, key: Any) -> bool`: removes key if present (and returns `True` if a live non-expired key was removed, `False` otherwise).
- `size(self) -> int`: purges expired entries and returns the count of currently live entries.
- `stats(self) -> dict[str, int]`: returns `{"hits": ..., "misses": ..., "evictions": ...}` (a fresh copy).
- `clear(self) -> None`: empties all cached entries (does NOT crash; keeps stats intact or clears entries only).
- **Thread Safety:** All methods MUST be thread-safe via a lock so concurrent `get`/`set` operations never lose hit/miss/eviction counts or exceed `capacity`.

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
