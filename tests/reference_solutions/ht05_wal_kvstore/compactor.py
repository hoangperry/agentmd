"""Reference implementation: atomic WAL compactor preserving latest values and tombstones."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from wal import encode_record


def compact_wal(
    wal_path: Path,
    live_items: dict[str, str],
    tombstones: set[str],
    start_seq: int = 1,
) -> int:
    target = Path(wal_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".wal_rewrite_", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    seq = start_seq - 1
    try:
        with os.fdopen(fd, "wb") as fh:
            for k in sorted(live_items):
                seq += 1
                fh.write(encode_record("PUT", k, live_items[k], seq))
            for k in sorted(tombstones - set(live_items.keys())):
                seq += 1
                fh.write(encode_record("DEL", k, None, seq))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return seq
