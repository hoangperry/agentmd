"""Basic smoke test for ht02_mini_orm."""

from __future__ import annotations

import unittest

from query import Query
from schema import Column, Table
from session import Session


class TestSmoke(unittest.TestCase):
    def test_insert_and_select(self) -> None:
        users = Table("users", (Column("id", "INTEGER", primary_key=True), Column("name", "TEXT")))
        with Session(":memory:") as sess:
            sess.create_tables([users])
            uid = sess.insert(users, {"name": "alice"})
            rows = sess.fetch_all(Query(users).where("id", "=", uid))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["name"], "alice")


if __name__ == "__main__":
    unittest.main()
