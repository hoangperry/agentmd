import unittest

from log_redactor import redact_text


class TestLogRedactorSmoke(unittest.TestCase):
    def test_sk_key(self) -> None:
        sample = "sk-" + "1234567890abcdef"
        out = redact_text(f"key={sample} ok")
        self.assertNotIn("1234567890abcdef", out)
        self.assertIn("[REDACTED]", out)


if __name__ == "__main__":
    unittest.main()
