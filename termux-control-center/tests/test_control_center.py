import importlib.util
import io
import tarfile
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "control_center.py"
SPEC = importlib.util.spec_from_file_location("hrb_control_center", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


class ControlCenterTests(unittest.TestCase):
    def test_human_bytes(self):
        self.assertEqual(MODULE.human_bytes(None), "không rõ")
        self.assertEqual(MODULE.human_bytes(0), "0.0 B")
        self.assertEqual(MODULE.human_bytes(1024), "1.0 KB")
        self.assertEqual(MODULE.human_bytes(1024 ** 2), "1.0 MB")

    def test_meminfo_returns_mapping(self):
        data = MODULE.read_meminfo()
        self.assertIsInstance(data, dict)
        for key, value in data.items():
            self.assertIsInstance(key, str)
            self.assertIsInstance(value, int)
            self.assertGreaterEqual(value, 0)


    def test_firewall_workspace_is_created_without_overwriting_readme(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            workspace = home / "hrb-firewall"
            workspace.mkdir()
            readme = workspace / "README.md"
            readme.write_text("user data", encoding="utf-8")
            with patch.object(MODULE, "HOME", home), patch("builtins.input", side_effect=["2", "1", "0"]), patch("builtins.print"):
                MODULE.show_hrb_firewall()
            self.assertEqual(readme.read_text(encoding="utf-8"), "user data")
            for name in ("android", "ios", "server", "dashboard", "docs"):
                self.assertTrue((workspace / name).is_dir())


    def test_firewall_sync_extracts_only_safe_project_files(self):
        archive_buffer = io.BytesIO()
        with tarfile.open(fileobj=archive_buffer, mode="w:gz") as archive:
            entries = {
                "repo-123/hrb-firewall/server/app.py": b"print('safe')",
                "repo-123/hrb-firewall/server/.env": b"should not overwrite",
                "repo-123/hrb-firewall/server/cache.db": b"database",
                "repo-123/hrb-firewall/../outside.txt": b"escape",
            }
            for name, payload in entries.items():
                info = tarfile.TarInfo(name)
                info.size = len(payload)
                archive.addfile(info, io.BytesIO(payload))

        with TemporaryDirectory() as temp:
            workspace = Path(temp) / "hrb-firewall"
            (workspace / "server").mkdir(parents=True)
            (workspace / "server" / ".env").write_text("local secret", encoding="utf-8")
            (workspace / "server" / "cache.db").write_bytes(b"local database")
            count = MODULE.extract_hrb_firewall_archive(archive_buffer.getvalue(), workspace)
            self.assertEqual(count, 1)
            self.assertEqual((workspace / "server" / "app.py").read_bytes(), b"print('safe')")
            self.assertEqual((workspace / "server" / ".env").read_text(encoding="utf-8"), "local secret")
            self.assertEqual((workspace / "server" / "cache.db").read_bytes(), b"local database")
            self.assertFalse((Path(temp) / "outside.txt").exists())

    def test_firewall_menu_is_registered(self):
        content = Path(MODULE.__file__).read_text(encoding="utf-8")
        self.assertIn('"7": show_hrb_firewall', content)
        self.assertIn('7. HRB Firewall', content)
        self.assertIn('5. Tải/cập nhật mã nguồn từ GitHub', content)

if __name__ == "__main__":
    unittest.main()
