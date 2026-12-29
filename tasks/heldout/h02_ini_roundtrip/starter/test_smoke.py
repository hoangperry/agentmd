import unittest

from ini_roundtrip import IniDocument


class TestIniSmoke(unittest.TestCase):
    def test_basic_get_set(self) -> None:
        doc = IniDocument.loads("[server]\nport = 8080\nenabled = true\n")
        self.assertEqual(doc.get_int("server", "port"), 8080)
        self.assertTrue(doc.get_bool("server", "enabled"))


if __name__ == "__main__":
    unittest.main()
