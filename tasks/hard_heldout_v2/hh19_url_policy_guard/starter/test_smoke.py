"""Smoke tests for hh19_url_policy_guard."""

from __future__ import annotations

import unittest

from policy import EgressPolicy, PolicyViolationError, validate_url


class TestUrlPolicySmoke(unittest.TestCase):
    def test_basic_public_and_loopback(self) -> None:
        pol = EgressPolicy()
        self.assertEqual(
            validate_url("HTTPS://Example.COM:443/a/../b#frag", pol),
            "https://example.com/b",
        )
        with self.assertRaises(PolicyViolationError):
            validate_url("https://127.0.0.1/", pol)


if __name__ == "__main__":
    unittest.main()
