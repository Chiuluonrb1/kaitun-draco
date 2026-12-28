from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import setup_github


class TokenFileInputTests(unittest.TestCase):
    def test_reads_single_line_token_file_and_strips_whitespace(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "token.txt"
            path.write_text("  local-test-token  \n", encoding="utf-8")
            self.assertEqual(
                setup_github.read_token_file(path),
                "local-test-token",
            )

    def test_rejects_empty_token_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "token.txt"
            path.write_text(" \n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "dang trong"):
                setup_github.read_token_file(path)

    def test_rejects_multiline_token_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "token.txt"
            path.write_text("first-line\nsecond-line\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "mot dong"):
                setup_github.read_token_file(path)

    def test_rejects_oversized_token_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "token.txt"
            path.write_text("x" * 8193, encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "qua lon"):
                setup_github.read_token_file(path)

    def test_rejects_symbolic_link_token_file(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "real.txt"
            link = Path(temp) / "token.txt"
            target.write_text("local-test-token", encoding="utf-8")
            link.symlink_to(target)
            with self.assertRaisesRegex(RuntimeError, "khong hop le"):
                setup_github.read_token_file(link)


if __name__ == "__main__":
    unittest.main()
