from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class OfflineStartupDiagnosticsTests(unittest.TestCase):
    def _sandbox(self, root: Path):
        server = root / "llama-server"
        model = root / "model.gguf"
        server.write_bytes(b"binary-placeholder")
        model.write_bytes(b"model-placeholder")
        return server, model

    def test_server_exit_is_reported_immediately_with_exit_code(self):
        import offline_ai

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            server, model = self._sandbox(root)
            process = type("Process", (), {"poll": lambda self: 137})()
            with (
                patch.object(offline_ai.Path, "home", return_value=root),
                patch.dict(os.environ, {
                    "KDR_LLAMA_SERVER_BIN": str(server),
                    "KDR_LOCAL_MODEL_PATH": str(model),
                    "KDR_LOCAL_STARTUP_TIMEOUT": "10",
                }),
                patch.object(offline_ai, "_is_server_healthy", side_effect=[False, False, False]),
                patch.object(offline_ai.subprocess, "Popen", return_value=process),
            ):
                with self.assertRaisesRegex(RuntimeError, "mã thoát 137"):
                    offline_ai._ensure_local_server(
                        "http://127.0.0.1:8080/v1/chat/completions",
                        "test-model",
                        60,
                    )

    def test_startup_uses_small_batch_sizes_and_reports_health_success(self):
        import offline_ai

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            server, model = self._sandbox(root)
            with (
                patch.object(offline_ai.Path, "home", return_value=root),
                patch.dict(os.environ, {
                    "KDR_LLAMA_SERVER_BIN": str(server),
                    "KDR_LOCAL_MODEL_PATH": str(model),
                    "KDR_LOCAL_STARTUP_TIMEOUT": "10",
                }),
                patch.object(offline_ai, "_is_server_healthy", side_effect=[False, False, True]),
                patch.object(offline_ai.subprocess, "Popen") as popen,
                patch.object(offline_ai.time, "sleep"),
            ):
                offline_ai._ensure_local_server(
                    "http://127.0.0.1:8080/v1/chat/completions",
                    "test-model",
                    60,
                )
            command = popen.call_args.args[0]
            self.assertEqual(command[command.index("-b") + 1], "128")
            self.assertEqual(command[command.index("-ub") + 1], "64")
            self.assertIn("--parallel", command)
            self.assertEqual(command[command.index("--parallel") + 1], "1")


if __name__ == "__main__":
    unittest.main()
