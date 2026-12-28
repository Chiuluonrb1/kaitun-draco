from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import setup_github


class ClipboardTokenInputTests(unittest.TestCase):
    def test_clipboard_mode_reads_token_and_clears_clipboard(self):
        token = "github_pat_" + ("A" * 40)
        calls = [
            subprocess.CompletedProcess(["termux-clipboard-get"], 0, stdout=token, stderr=""),
            subprocess.CompletedProcess(["termux-clipboard-set", ""], 0, stdout="", stderr=""),
        ]
        with patch.object(setup_github.subprocess, "run", side_effect=calls) as run:
            result = setup_github.read_clipboard_token()
        self.assertEqual(result, token)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[1].args[0], ["termux-clipboard-set", ""])

    def test_clipboard_mode_fails_safely_when_api_missing(self):
        with patch.object(setup_github.subprocess, "run", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(RuntimeError, "Termux:API"):
                setup_github.read_clipboard_token()


if __name__ == "__main__":
    unittest.main()
