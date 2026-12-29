import importlib.util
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

    def test_firewall_menu_is_registered(self):
        content = Path(MODULE.__file__).read_text(encoding="utf-8")
        self.assertIn('"7": show_hrb_firewall', content)
        self.assertIn('7. HRB Firewall', content)

if __name__ == "__main__":
    unittest.main()
