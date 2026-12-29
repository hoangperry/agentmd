"""Crash-safe KV store (incomplete starter)."""

from __future__ import annotations

from pathlib import Path

from wal import append_record, replay_wal


class KVStore:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.wal_path = self.data_dir / "kv.wal"
        self._data: dict[str, str] = {}
        self._tombstones: set[str] = set()
        self._seq = 0
        recs, _ = replay_wal(self.wal_path)
        for r in recs:
            self._seq = max(self._seq, int(r["seq"]))
            if r["op"] == "PUT":
                self._data[r["key"]] = r["value"]
            elif r["op"] == "DEL":
                self._data.pop(r["key"], None)

    def put(self, key: str, value: str) -> int:
        self._seq += 1
        append_record(self.wal_path, "PUT", key, value, self._seq)
        self._data[key] = value
        return self._seq

    def delete(self, key: str) -> bool:
        if key not in self._data:
            return False
        self._seq += 1
        append_record(self.wal_path, "DEL", key, None, self._seq)
        del self._data[key]
        return True

    def get(self, key: str, default: str | None = None) -> str | None:
        return self._data.get(key, default)

    def keys(self) -> list[str]:
        return sorted(self._data.keys())

    def tombstones(self) -> set[str]:
        return set(self._tombstones)

    def compact(self, *, keep_tombstones: bool = True) -> int:
        raise NotImplementedError("compact not implemented")
