import unittest

from url_canonicalizer import canonicalize_url


class TestUrlSmoke(unittest.TestCase):
    def test_lowercase_host(self) -> None:
        self.assertEqual(canonicalize_url("HTTPS://Example.COM/path"), "https://example.com/path")


if __name__ == "__main__":
    unittest.main()
