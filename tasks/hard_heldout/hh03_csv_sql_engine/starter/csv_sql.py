"""Mini SQL query engine over CSV files (incomplete starter)."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any


def execute_sql(query: str, tables: dict[str, Path | str]) -> list[dict[str, Any]]:
    # BUG: minimal stub that only handles `SELECT * FROM <table>`
    parts = query.strip().rstrip(";").split()
    if len(parts) == 4 and parts[0].upper() == "SELECT" and parts[1] == "*" and parts[2].upper() == "FROM":
        tname = parts[3]
        if tname not in tables:
            raise ValueError(f"Unknown table: {tname}")
        with Path(tables[tname]).open("r", encoding="utf-8", newline="") as fh:
            return list(csv.DictReader(fh))
    raise NotImplementedError("Full SQL execution not implemented")
