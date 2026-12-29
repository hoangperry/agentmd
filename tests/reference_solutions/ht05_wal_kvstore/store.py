"""Reference implementation: crash-safe WAL KV store."""

from __future__ import annotations

from pathlib import Path

from compactor import compact_wal
from wal import append_record, replay_wal, truncate_wal


class KVStore:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.wal_path = self.data_dir / "kv.wal"
        self._data: dict[str, str] = {}
        self._tombstones: set[str] = set()
        self._seq = 0
        self._recover()

    def _recover(self) -> None:
        recs, valid_offset = replay_wal(self.wal_path, recover_tail=True)
        if self.wal_path.is_file() and self.wal_path.stat().st_size > valid_offset:
            truncate_wal(self.wal_path, valid_offset)
        for rec in recs:
            self._seq = max(self._seq, int(rec["seq"]))
            k = rec["key"]
            if rec["op"] == "PUT":
                self._data[k] = str(rec["value"])
                self._tombstones.discard(k)
            elif rec["op"] == "DEL":
                self._data.pop(k, None)
                self._tombstones.add(k)

    def put(self, key: str, value: str) -> int:
        if not isinstance(key, str) or not key:
            raise ValueError("key must be a non-empty string")
        if not isinstance(value, str):
            raise ValueError("value must be a string")
        self._seq += 1
        append_record(self.wal_path, "PUT", key, value, self._seq)
        self._data[key] = value
        self._tombstones.discard(key)
        return self._seq

    def delete(self, key: str) -> bool:
        if key not in self._data:
            return False
        self._seq += 1
        append_record(self.wal_path, "DEL", key, None, self._seq)
        del self._data[key]
        self._tombstones.add(key)
        return True

    def get(self, key: str, default: str | None = None) -> str | None:
        return self._data.get(key, default)

    def keys(self) -> list[str]:
        return sorted(self._data.keys())

    def tombstones(self) -> set[str]:
        return set(self._tombstones)

    def compact(self, *, keep_tombstones: bool = True) -> int:
        tombs = set(self._tombstones) if keep_tombstones else set()
        highest_seq = compact_wal(self.wal_path, self._data, tombs, start_seq=1)
        if not keep_tombstones:
            self._tombstones.clear()
        self._seq = highest_seq
        return highest_seq
