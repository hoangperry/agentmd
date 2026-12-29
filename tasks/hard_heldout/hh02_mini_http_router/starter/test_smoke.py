"""Basic smoke test for hh02_mini_http_router."""

from __future__ import annotations

import unittest

from request import Response
from server_sim import MiniApp


class TestSmoke(unittest.TestCase):
    def test_static_route(self) -> None:
        app = MiniApp()
        app.add_route("GET", "/health", lambda req: Response(200, "ok"))
        res = app.handle("GET", "/health")
        self.assertEqual(res.status, 200)
        self.assertEqual(res.body, "ok")


if __name__ == "__main__":
    unittest.main()
