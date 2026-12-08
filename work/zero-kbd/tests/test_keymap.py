from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "src" / "keymap.py"


def load_keymap(case: unittest.TestCase):
    case.assertTrue(MODULE_PATH.exists(), "src/keymap.py 尚未实现")
    spec = importlib.util.spec_from_file_location("zero_kbd_keymap", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class KeymapTests(unittest.TestCase):
    def test_lowercase_a(self):
        keymap = load_keymap(self)
        self.assertEqual(keymap.char_to_report("a"), bytes([0, 0, 4, 0, 0, 0, 0, 0]))

    def test_uppercase_a_uses_shift(self):
        keymap = load_keymap(self)
        self.assertEqual(keymap.char_to_report("A"), bytes([2, 0, 4, 0, 0, 0, 0, 0]))

    def test_shifted_symbol(self):
        keymap = load_keymap(self)
        self.assertEqual(keymap.char_to_report("!"), bytes([2, 0, 30, 0, 0, 0, 0, 0]))

    def test_ctrl_alt_delete(self):
        keymap = load_keymap(self)
        self.assertEqual(
            keymap.keys_to_report(["CTRL", "ALT", "DELETE"]),
            bytes([5, 0, 76, 0, 0, 0, 0, 0]),
        )

    def test_del_alias(self):
        keymap = load_keymap(self)
        self.assertEqual(
            keymap.keys_to_report(["DEL"]),
            bytes([0, 0, 76, 0, 0, 0, 0, 0]),
        )

    def test_unknown_key_is_rejected(self):
        keymap = load_keymap(self)
        with self.assertRaisesRegex(ValueError, "未知按键"):
            keymap.keys_to_report(["NOT_A_KEY"])

    def test_non_ascii_character_is_rejected(self):
        keymap = load_keymap(self)
        with self.assertRaisesRegex(ValueError, "不支持字符"):
            keymap.char_to_report("中")


if __name__ == "__main__":
    unittest.main()
