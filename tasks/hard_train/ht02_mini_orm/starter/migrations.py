"""Schema migrations runner (incomplete starter)."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass

from session import Session


class ChecksumDriftError(ValueError):
    pass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.strip().encode("utf-8")).hexdigest()


class MigrationRunner:
    def __init__(self, session: Session) -> None:
        self.session = session

    def applied_versions(self) -> list[int]:
        raise NotImplementedError("applied_versions not implemented")

    def apply(self, migrations: Sequence[Migration]) -> list[int]:
        raise NotImplementedError("apply not implemented")
