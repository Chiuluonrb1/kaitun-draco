import importlib.util
import unittest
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


if __name__ == "__main__":
    unittest.main()
