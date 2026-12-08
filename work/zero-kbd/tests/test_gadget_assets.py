from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class GadgetAssetTests(unittest.TestCase):
    def test_profile_bind_waits_only_for_expected_hid_nodes(self):
        text = (ROOT / "src" / "zero-kvm-gadget").read_text(encoding="utf-8")
        self.assertIn("for node in $EXPECTED_HID_NODES", text)
        self.assertNotIn('[ ! -c /dev/hidg0 ] || [ ! -c /dev/hidg1 ]', text)

    def test_gadget_has_relative_and_absolute_mouse_contracts(self):
        text = (ROOT / "src" / "zero-kbd-gadget").read_text(encoding="utf-8")
        self.assertIn("functions/hid.usb1/report_length", text)
        self.assertIn("functions/hid.usb2/report_length", text)
        self.assertIn("printf '4' > \"$GADGET/functions/hid.usb1/report_length\"", text)
        self.assertIn("printf '6' > \"$GADGET/functions/hid.usb2/report_length\"", text)
        relative = r"\005\001\011\002\241\001\011\001\241\000\005\011\031\001\051\003\025\000\045\001\225\003\165\001\201\002\225\001\165\005\201\001\005\001\011\060\011\061\011\070\025\201\045\177\165\010\225\003\201\006\300\300"
        absolute = r"\005\001\011\002\241\001\011\001\241\000\005\011\031\001\051\003\025\000\045\001\225\003\165\001\201\002\225\001\165\005\201\001\005\001\011\060\011\061\026\000\000\046\377\177\165\020\225\002\201\002\011\070\025\201\045\177\165\010\225\001\201\006\300\300"
        self.assertIn(relative, text)
        self.assertIn(absolute, text)

    def test_bound_keyboard_only_gadget_is_rebuilt(self):
        text = (ROOT / "src" / "zero-kbd-gadget").read_text(encoding="utf-8")
        self.assertIn("gadget_is_complete()", text)
        self.assertIn("if gadget_is_complete; then", text)
        self.assertIn("existing gadget is incomplete; rebuilding", text)

    def test_composite_device_has_accurate_product_name(self):
        text = (ROOT / "src" / "zero-kbd-gadget").read_text(encoding="utf-8")
        self.assertIn("Zero KVM HID", text)
        self.assertIn("Keyboard + Mouse", text)

    def test_gadget_cleanup_rejects_non_symlink_mouse_entries(self):
        text = (ROOT / "src" / "zero-kbd-gadget").read_text(encoding="utf-8")
        self.assertIn('remove_function_link "hid.usb2"', text)
        self.assertIn('remove_function_link "hid.usb1"', text)
        self.assertIn('remove_function_link "hid.usb0"', text)

    def test_mouse_service_uses_fixed_hid_paths(self):
        text = (ROOT / "systemd" / "zero-mouse.service").read_text(encoding="utf-8")
        self.assertIn("Requires=zero-kvm-gadget.service", text)
        self.assertNotIn("Requires=zero-kbd-gadget.service", text)
        self.assertIn("--relative /dev/hidg1 --absolute /dev/hidg2", text)
        self.assertIn("--group wuxiu", text)

    def test_release_script_uses_local_clients_only(self):
        text = (ROOT / "src" / "kvm-release-all").read_text(encoding="utf-8")
        self.assertIn("/usr/local/bin/kbdctl release-all", text)
        self.assertIn("/usr/local/bin/mousectl release-all", text)
        self.assertNotIn("ssh", text)
        self.assertNotIn("set -e", text)
        self.assertIn("usb_host_is_detached()", text)
        self.assertIn("set -- /sys/class/udc/*/state", text)
        self.assertIn('[ "$#" -eq 1 ]', text)
        self.assertIn('[ "$(cat "$1")" = "not attached" ]', text)
        self.assertIn(
            "if ! usb_host_is_detached && "
            "! /usr/local/bin/kbdctl release-all",
            text,
        )
        self.assertIn(
            "if [ -S /run/zero-mouse.sock ] && "
            "! /usr/local/bin/mousectl release-all",
            text,
        )

    def test_gadget_script_has_boot_keyboard_contract(self):
        path = ROOT / "src" / "zero-kbd-gadget"
        self.assertTrue(path.exists(), "zero-kbd-gadget 尚未实现")
        text = path.read_text(encoding="utf-8")
        self.assertIn("functions/hid.usb0/report_length", text)
        self.assertIn("functions/hid.usb0/report_desc", text)
        self.assertIn("/sys/class/udc", text)
        self.assertIn("zero_kbd", text)
        self.assertIn("printf '500'", text)

    def test_gadget_failure_triggers_strict_cleanup(self):
        path = ROOT / "src" / "zero-kbd-gadget"
        self.assertTrue(path.exists(), "zero-kbd-gadget 尚未实现")
        text = path.read_text(encoding="utf-8")
        self.assertIn("trap 'stop_gadget' EXIT HUP INT TERM", text)
        self.assertIn("printf '\\n' > \"$GADGET/UDC\"", text)
        self.assertIn("failed to unbind UDC", text)
        self.assertNotIn("rmdir \"$GADGET/functions/hid.usb0\" 2>/dev/null || true", text)

    def test_keyboard_service_requires_gadget(self):
        path = ROOT / "systemd" / "zero-kbd.service"
        self.assertTrue(path.exists(), "zero-kbd.service 尚未实现")
        text = path.read_text(encoding="utf-8")
        self.assertIn("Requires=zero-kvm-gadget.service", text)
        self.assertNotIn("Requires=zero-kbd-gadget.service", text)
        self.assertIn("--group wuxiu", text)
        self.assertIn("--delay-ms 40", text)

    def test_module_list_is_minimal(self):
        path = ROOT / "config" / "zero-kbd.modules.conf"
        self.assertTrue(path.exists(), "zero-kbd.modules.conf 尚未实现")
        self.assertEqual(path.read_text(encoding="utf-8"), "dwc2\nlibcomposite\n")


if __name__ == "__main__":
    unittest.main()
