import unittest

from json_patch_cli import apply_patch


class TestJsonPatchSmoke(unittest.TestCase):
    def test_add_and_replace(self) -> None:
        doc = {"a": 1}
        out = apply_patch(doc, [{"op": "add", "path": "/b", "value": 2}, {"op": "replace", "path": "/a", "value": 10}])
        self.assertEqual(out, {"a": 10, "b": 2})


if __name__ == "__main__":
    unittest.main()
