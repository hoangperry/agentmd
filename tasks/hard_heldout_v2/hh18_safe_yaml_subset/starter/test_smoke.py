"""Smoke tests for hh18_safe_yaml_subset."""

from __future__ import annotations

import unittest

from emitter import dump_canonical_yaml
from parser import safe_load_yaml


class TestSafeYamlSmoke(unittest.TestCase):
    def test_basic_mapping_and_roundtrip(self) -> None:
        doc = "name: demo\ncount: 3\nenabled: true\n"
        parsed = safe_load_yaml(doc)
        self.assertEqual(parsed, {"name": "demo", "count": 3, "enabled": True})
        self.assertEqual(safe_load_yaml(dump_canonical_yaml(parsed)), parsed)


if __name__ == "__main__":
    unittest.main()
