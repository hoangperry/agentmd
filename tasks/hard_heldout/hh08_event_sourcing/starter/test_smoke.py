"""Basic smoke test for hh08_event_sourcing."""

from __future__ import annotations

import unittest

from store import EventStore


class TestSmoke(unittest.TestCase):
    def test_append_and_read(self) -> None:
        st = EventStore()
        evs = st.append("ord-1", 0, [{"event_type": "OrderCreated", "payload": {"customer": "alice"}}])
        self.assertEqual(len(evs), 1)
        self.assertEqual(st.stream_version("ord-1"), 1)


if __name__ == "__main__":
    unittest.main()
