import json
import unittest

from safe_html_json import dumps_for_script, render_script_tag


class TestSafeHtmlJsonSmoke(unittest.TestCase):
    def test_basic_dict(self) -> None:
        out = dumps_for_script({"user": "alice", "count": 3})
        self.assertEqual(json.loads(out), {"user": "alice", "count": 3})

    def test_script_tag_wrapper(self) -> None:
        tag = render_script_tag({"ok": True}, element_id="init-data")
        self.assertIn('id="init-data"', tag)


if __name__ == "__main__":
    unittest.main()
