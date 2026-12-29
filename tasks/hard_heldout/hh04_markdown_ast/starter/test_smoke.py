"""Basic smoke test for hh04_markdown_ast."""

from __future__ import annotations

import unittest

from markdown_ast import render_markdown


class TestSmoke(unittest.TestCase):
    def test_heading_and_paragraph(self) -> None:
        html = render_markdown("# Hello\n\nThis is *em* and **strong**.")
        self.assertIn("<h1>Hello</h1>", html)
        self.assertIn("<em>em</em>", html)
        self.assertIn("<strong>strong</strong>", html)


if __name__ == "__main__":
    unittest.main()
