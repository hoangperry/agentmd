"""Smoke tests for hh20_tar_extract_guard."""

from __future__ import annotations

import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from extractor import safe_extract_tar


class TestTarExtractSmoke(unittest.TestCase):
    def test_basic_clean_archive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "ok.tar"
            with tarfile.open(archive, "w") as tf:
                data = b"hello tar\n"
                info = tarfile.TarInfo("dir/hello.txt")
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            dest = root / "out"
            res = safe_extract_tar(archive, dest)
            self.assertEqual(res["file_count"], 1)
            self.assertEqual((dest / "dir" / "hello.txt").read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
