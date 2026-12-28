#!/usr/bin/env python3
"""Offline regression tests for the House 3 bridge; no network or candidate execution."""
import base64
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import importlib.util

SOURCE = Path(__file__).with_name("bridge.py")
SPEC = importlib.util.spec_from_file_location("house3_bridge_under_test", SOURCE)
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)


class DecodeTests(unittest.TestCase):
    def test_decode_file_accepts_wrapped_base64_and_checks_length(self):
        raw = b"hello-house3"
        encoded = base64.b64encode(raw).decode("ascii")
        item = {"type": "file", "size": len(raw), "content": encoded[:5] + "\n" + encoded[5:]}
        self.assertEqual(bridge.decode_file(item, 1024), raw)

    def test_decode_file_rejects_bad_base64_and_length_mismatch(self):
        with self.assertRaises(bridge.BridgeError):
            bridge.decode_file({"type": "file", "size": 3, "content": "%%%="}, 1024)
        with self.assertRaises(bridge.BridgeError):
            bridge.decode_file({"type": "file", "size": 4, "content": base64.b64encode(b"abc").decode()}, 1024)

    def test_decode_file_rejects_non_file_and_oversize(self):
        with self.assertRaises(bridge.BridgeError):
            bridge.decode_file({"type": "dir", "size": 1, "content": "YQ=="}, 10)
        with self.assertRaises(bridge.BridgeError):
            bridge.decode_file({"type": "file", "size": 11, "content": "YQ=="}, 10)


class ManifestTests(unittest.TestCase):
    def valid_manifest(self):
        return {
            "protocol": "kaitun-draco-bridge",
            "version": 1,
            "proposal_id": "test-proposal",
            "created_at_utc": "2026-12-28T00:00:00Z",
            "source_branch": "bridge/proposals/test-proposal",
            "target_files": ["chiuluonrb.kaitun-draco.lua"],
            "change_summary": "offline manifest validation test"
        }

    def remote_manifest(self, manifest):
        raw = json.dumps(manifest).encode("utf-8")
        return {
            "type": "file",
            "size": len(raw),
            "content": base64.b64encode(raw).decode("ascii"),
            "sha": "a" * 40
        }

    def test_manifest_accepts_valid_utc_and_returns_blob_sha(self):
        manifest = self.valid_manifest()
        with mock.patch.object(bridge, "api", return_value=self.remote_manifest(manifest)):
            self.assertEqual(
                bridge.manifest_for("test-proposal"),
                (manifest, "a" * 40)
            )

    def test_manifest_rejects_naive_timestamp_and_bad_target_type(self):
        manifest = self.valid_manifest()
        manifest["created_at_utc"] = "2026-12-28T00:00:00"
        with mock.patch.object(bridge, "api", return_value=self.remote_manifest(manifest)):
            with self.assertRaises(bridge.BridgeError):
                bridge.manifest_for("test-proposal")
        manifest = self.valid_manifest()
        manifest["target_files"] = [["chiuluonrb.kaitun-draco.lua"]]
        with mock.patch.object(bridge, "api", return_value=self.remote_manifest(manifest)):
            with self.assertRaises(bridge.BridgeError):
                bridge.manifest_for("test-proposal")


class FilesystemTests(unittest.TestCase):
    def test_local_directory_creation_and_atomic_write(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "root"
            root.mkdir()
            nested = bridge.ensure_local_dir(root / "a" / "b", root)
            target = nested / "state.json"
            bridge.atomic_local_write(target, b'{"ok":true}', root)
            self.assertEqual(target.read_bytes(), b'{"ok":true}')
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_local_directory_rejects_symlink_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "root"
            outside = Path(temp) / "outside"
            root.mkdir()
            outside.mkdir()
            (root / "link").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(bridge.BridgeError):
                bridge.ensure_local_dir(root / "link" / "child", root)


class ProcessingTests(unittest.TestCase):
    def test_payload_fetch_is_pinned_and_changed_manifest_is_reprocessed(self):
        commit = "1" * 40
        manifest = ManifestTests().valid_manifest()
        payload = b"return 7\n"
        remote_payload = {
            "type": "file",
            "size": len(payload),
            "content": base64.b64encode(payload).decode("ascii"),
            "sha": "c" * 40
        }
        calls = []
        state = {
            "processed": {
                "test-proposal": {
                    "source_commit": commit,
                    "manifest_blob_sha": "b" * 40,
                    "result": "passed"
                }
            }
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "root"
            stage = root / "staging"
            reports = root / "reports"
            root.mkdir()
            stage.mkdir()
            reports.mkdir()
            with (
                mock.patch.object(bridge, "ROOT", root),
                mock.patch.object(bridge, "STAGE", stage),
                mock.patch.object(bridge, "REPORTS", reports),
                mock.patch.object(bridge, "manifest_for", return_value=(manifest, "a" * 40)),
                mock.patch.object(bridge, "branch_sha", return_value=commit),
                mock.patch.object(bridge, "api", side_effect=lambda url: calls.append(url) or remote_payload),
                mock.patch.object(bridge, "static_check", return_value=("passed", ["Luau static compilation passed"])),
                mock.patch.object(bridge, "report_upload", return_value="bridge/outbox/test-proposal.json"),
                mock.patch.object(bridge, "state_save"),
                contextlib.redirect_stdout(io.StringIO())
            ):
                result = bridge.process("test-proposal", state, retry=False)
            self.assertEqual(result, "passed")
            self.assertEqual(len(calls), 1)
            self.assertIn(commit, calls[0])
            self.assertEqual(state["processed"]["test-proposal"]["manifest_blob_sha"], "a" * 40)

    def test_health_report_fails_when_any_proposal_fails(self):
        captured = {}
        def record_write(path, raw, base, mode=0o600):
            if Path(path).name == "house3-health.json":
                captured.update(json.loads(raw.decode("utf-8")))
        listing = [{"type": "dir", "name": "test-proposal"}]
        with (
            mock.patch.object(bridge, "protocol_check"),
            mock.patch.object(bridge, "api", return_value=listing),
            mock.patch.object(bridge, "state_load", return_value={"processed": {}}),
            mock.patch.object(bridge, "process", return_value="failed"),
            mock.patch.object(bridge, "atomic_local_write", side_effect=record_write),
            mock.patch.object(bridge, "health_upload_due", return_value=True),
            mock.patch.object(bridge, "health_report_upload", return_value="bridge/outbox/house3-health.json"),
            mock.patch.object(bridge, "save_health_upload_time"),
            contextlib.redirect_stdout(io.StringIO())
        ):
            with self.assertRaises(bridge.BridgeError):
                bridge.scan()
        self.assertEqual(captured["scan_result"], "failed")
        self.assertEqual(captured["proposal_results"]["failed"], 1)
        self.assertFalse(captured["execution_performed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
