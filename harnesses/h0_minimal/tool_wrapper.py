"""Minimal no-op verification wrapper seed (h0_minimal)."""

from __future__ import annotations

import os
from pathlib import Path


def main() -> int:
    marker = os.environ.get("RSILAB_WRAPPER_MARKER")
    if marker:
        Path(marker).write_text("invoked\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
