#!/usr/bin/env python3
"""Offline regression tests for strict House 3 updater downloads."""
import base64
import importlib.util
from pathlib import Path
from unittest import TestCase, main, mock

SOURCE = Path(__file__).with_name("update_manager.py")
SPEC = importlib.util.spec_from_file_location("house3_update_manager_under_test", SOURCE)
updater = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(updater)


class RemoteFileTests(TestCase):
    def response(self, raw, **overrides):
        item = {
            "type": "file",
            "size": len(raw),
            "content": base64.b64encode(raw).decode("ascii")
        }
        item.update(overrides)
        return item

    def read(self, item):
        with mock.patch.object(updater, "api", return_value=item):
            return updater.get_file("test/file.json", 1024)

    def test_accepts_wrapped_base64_and_exact_size(self):
        raw = b"house3-updater"
        item = self.response(raw, content=base64.b64encode(raw).decode("ascii")[:4] + "\n" +
                             base64.b64encode(raw).decode("ascii")[4:])
        self.assertEqual(self.read(item), raw)

    def test_rejects_invalid_base64_instead_of_silently_discarding(self):
        with self.assertRaises(updater.UpdateError):
            self.read(self.response(b"abc", content="Y!WJj"))

    def test_rejects_declared_length_mismatch(self):
        with self.assertRaises(updater.UpdateError):
            self.read(self.response(b"abc", size=4))

    def test_rejects_boolean_and_oversized_lengths(self):
        with self.assertRaises(updater.UpdateError):
            self.read(self.response(b"a", size=True))
        with self.assertRaises(updater.UpdateError):
            self.read(self.response(b"abc", size=1025))

    def test_rejects_non_file_and_missing_content(self):
        with self.assertRaises(updater.UpdateError):
            self.read(self.response(b"a", type="dir"))
        with self.assertRaises(updater.UpdateError):
            self.read(self.response(b"a", content=None))


if __name__ == "__main__":
    main(verbosity=2)
