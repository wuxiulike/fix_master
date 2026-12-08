from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class PanelAssetsTests(TestCase):
    def test_exact_hat_pins_are_declared(self):
        text = (ROOT / "src" / "panel_service.py").read_text(encoding="utf-8")
        for declaration in (
            "KEY1 = 21",
            "KEY2 = 20",
            "KEY3 = 16",
            "UP = 6",
            "DOWN = 19",
            "LEFT = 5",
            "RIGHT = 26",
            "PRESS = 13",
        ):
            self.assertIn(declaration, text)

    def test_display_pins_are_declared(self):
        text = (ROOT / "src" / "sh1106.py").read_text(encoding="utf-8")
        for declaration in ("DC = 24", "RST = 25", "WIDTH = 128", "HEIGHT = 64"):
            self.assertIn(declaration, text)

    def test_panel_uses_sh1106_spi_settings(self):
        text = (ROOT / "src" / "panel_service.py").read_text(encoding="utf-8")
        self.assertIn("from sh1106 import HEIGHT, WIDTH, SH1106", text)
        self.assertIn("spi.max_speed_hz = 1_000_000", text)
        self.assertIn("spi.mode = 3", text)
        self.assertNotIn("st7789", text.lower())

    def test_managed_checksums_reference_only_the_real_display_driver(self):
        text = (ROOT / "SHA256SUMS").read_text(encoding="utf-8")
        self.assertIn("src/sh1106.py", text)
        self.assertNotIn("src/st7789.py", text)

    def test_emergency_stop_is_local(self):
        text = (ROOT / "src" / "panel_service.py").read_text(encoding="utf-8")
        self.assertIn('"/usr/local/sbin/kvm-release-all"', text)
        self.assertNotIn("ssh", text.lower())

    def test_panel_service_has_hardening_and_local_dependencies(self):
        text = (ROOT / "systemd" / "zero-kvm-panel.service").read_text(encoding="utf-8")
        self.assertIn("After=zero-kvm-gadget.service zero-kbd.service zero-mouse.service", text)
        self.assertIn("NoNewPrivileges=yes", text)
        self.assertNotIn("Network", text)
