import subprocess
import unittest
from unittest.mock import patch

import setup_github


class ClipboardTokenInputTests(unittest.TestCase):
    def test_clipboard_mode_reads_token_without_echoing_it(self):
        token = "github_pat_" + ("A" * 40)
        with (
            patch.object(setup_github.subprocess, "run", return_value=subprocess.CompletedProcess(
                ["termux-clipboard-get"], 0, stdout=token, stderr=""
            )) as run,
            patch.object(setup_github, "validate_token", return_value=token) as validate,
            patch.object(setup_github, "save_token") as save,
        ):
            result = setup_github.read_clipboard_token()
        self.assertEqual(result, token)
        run.assert_called_once()
        validate.assert_not_called()
        save.assert_not_called()

    def test_clipboard_mode_fails_with_safe_message_when_api_missing(self):
        with patch.object(setup_github.subprocess, "run", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(RuntimeError, "Termux:API"):
                setup_github.read_clipboard_token()


if __name__ == "__main__":
    unittest.main()
