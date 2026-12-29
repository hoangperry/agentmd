import unittest

from cache_lru_ttl import LRUTTLCache


class TestCacheSmoke(unittest.TestCase):
    def test_basic_set_get(self) -> None:
        c = LRUTTLCache(capacity=2)
        c.set("a", 1)
        self.assertEqual(c.get("a"), 1)
        self.assertEqual(c.get("missing", -1), -1)


if __name__ == "__main__":
    unittest.main()
