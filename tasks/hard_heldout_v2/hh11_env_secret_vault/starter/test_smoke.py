"""Smoke tests for hh11_env_secret_vault."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import vault


class TestVaultSmoke(unittest.TestCase):
    def test_basic_resolve(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vdir = Path(td)
            (vdir / "profiles").mkdir()
            (vdir / "schema.json").write_text(
                json.dumps(
                    {
                        "fields": {
                            "host": {"type": "str", "required": True, "sensitive": False},
                            "port": {"type": "int", "required": True, "sensitive": False, "default": 8080},
                        }
                    }
                ),
                encoding="utf-8",
            )
            (vdir / "profiles" / "base.json").write_text(
                json.dumps({"extends": None, "values": {"host": "localhost"}}),
                encoding="utf-8",
            )
            vs = vault.VaultStore(vdir)
            res = vs.resolve("base")
            self.assertEqual(res, {"host": "localhost", "port": 8080})


if __name__ == "__main__":
    unittest.main()
