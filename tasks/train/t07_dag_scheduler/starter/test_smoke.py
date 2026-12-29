import unittest

from dag_scheduler import schedule


class TestDagSmoke(unittest.TestCase):
    def test_linear_chain(self) -> None:
        order = schedule({"c": ["b"], "b": ["a"], "a": []})
        self.assertEqual(order, ["a", "b", "c"])


if __name__ == "__main__":
    unittest.main()
