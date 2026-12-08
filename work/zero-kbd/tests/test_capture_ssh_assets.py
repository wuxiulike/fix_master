from __future__ import annotations

import hashlib
import re
from pathlib import Path
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[1]


class CaptureSshAssetTests(TestCase):
    def test_capture_ready_loads_only_fixed_edid_after_bounded_device_wait(self):
        service = (ROOT / "systemd/zero-kvm-capture-ready.service").read_text(
            encoding="utf-8"
        )
        self.assertIn("ExecStart=/usr/local/sbin/zero-kvm-capture-setup", service)
        self.assertIn("RemainAfterExit=yes", service)

        setup = (ROOT / "src/zero-kvm-capture-setup").read_text(encoding="utf-8")
        self.assertIn("[ ! -c /dev/v4l-subdev0 ]", setup)
        self.assertIn("[ ! -c /dev/video0 ]", setup)
        self.assertIn('[ "$attempt" -lt 100 ]', setup)
        self.assertIn("--clear-edid 0", setup)
        self.assertIn(
            "--set-edid pad=0,file=/usr/local/share/zero-kvm/two-lane.edid",
            setup,
        )
        self.assertNotIn("$@", setup)

    def test_capture_setup_owns_three_bounded_attempts_without_unit_restart(self):
        service = (ROOT / "systemd/zero-kvm-capture-ready.service").read_text(
            encoding="utf-8"
        )
        setup = (ROOT / "src/zero-kvm-capture-setup").read_text(encoding="utf-8")

        self.assertIn("Type=oneshot", service)
        self.assertIn("TimeoutStartSec=40", service)
        self.assertNotIn("Restart", service)
        self.assertNotIn("StartLimit", service)
        self.assertIn("DevicePolicy=closed", service)
        allows = [line for line in service.splitlines() if line.startswith("DeviceAllow=")]
        self.assertEqual(allows, ["DeviceAllow=/dev/v4l-subdev0 rw"])
        self.assertIn('while [ "$tries" -lt 3 ]; do', setup)
        self.assertIn('[ "$attempt" -lt 100 ]', setup)
        self.assertEqual(setup.count("sleep 2"), 1)
        self.assertRegex(setup, r'\[ "\$tries" -lt 3 \].*\|\|.*exit 1')

    def test_manifest_reuses_verified_two_lane_edid(self):
        manifest = (ROOT / "SHA256SUMS").read_text(encoding="utf-8")
        expected = (
            "b172661a1618bfeb0425347de2f8a407b15d97d27e45c2a1f6579d3e3247086e"
            "  ../pi3-kvm/edid/two-lane.edid"
        )
        self.assertIn(expected, manifest.splitlines())

        edids = list((ROOT.parent / "pi3-kvm").rglob("two-lane.edid"))
        self.assertEqual(edids, [ROOT.parent / "pi3-kvm/edid/two-lane.edid"])
        self.assertFalse((ROOT / "edid/two-lane.edid").exists())
        self.assertEqual(
            hashlib.sha256(edids[0].read_bytes()).hexdigest(),
            expected.split("  ", 1)[0],
        )

    def test_remote_config_enables_tc358743_and_preserves_peripheral_dwc2(self):
        text = (ROOT / "remote-config.txt").read_text(encoding="utf-8")

        self.assertEqual(text.count("dtoverlay=tc358743"), 1)
        self.assertIn("dtoverlay=dwc2,dr_mode=peripheral", text)
        all_section = text.split("[all]", 1)[1]
        self.assertIn("dtoverlay=tc358743", all_section)

    def test_forced_command_allows_only_two_exact_commands(self):
        text = (ROOT / "src/kvm-capture-ssh").read_text(encoding="utf-8")

        allowed = set(re.findall(r'^\s*"(kvm-capture [^"]+)"\) action=', text, re.MULTILINE))
        self.assertEqual(allowed, {"kvm-capture status", "kvm-capture still"})
        self.assertEqual(text.count("SSH_ORIGINAL_COMMAND"), 1)
        self.assertIn("*) echo 'command not allowed' >&2; exit 2 ;;", text)

    def test_capture_command_has_fixed_lock_program_and_only_allowlisted_action(self):
        text = (ROOT / "src/kvm-capture-ssh").read_text(encoding="utf-8")

        self.assertIn(
            "/usr/bin/flock -n -E 75 /var/lib/zero-kvm-capture/capture.lock \\\n"
            '    /usr/bin/python3 /usr/local/lib/zero-kbd/zero_capture.py "$action"',
            text,
        )
        for forbidden in ("sh -c", "eval", "sftp", "$@", '"$1"', '"$2"'):
            self.assertNotIn(forbidden, text.lower())

    def test_lock_contention_becomes_structured_capture_busy(self):
        text = (ROOT / "src/kvm-capture-ssh").read_text(encoding="utf-8")

        self.assertIn('if [ "$status" -eq 75 ]; then', text)
        self.assertIn(
            "echo '{\"ok\":false,\"error\":\"capture_error\",\"detail\":\"capture_busy\"}'",
            text,
        )
        self.assertRegex(text, r"capture_busy.*\n\s*exit 1")

    def test_runtime_assets_are_covered_by_real_manifest_hashes(self):
        entries = {}
        for line in (ROOT / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, relative = line.split("  ", 1)
            entries[relative] = digest

        for relative in ("src/zero_capture.py", "src/kvm-capture-ssh"):
            path = ROOT / relative
            self.assertIn(relative, entries)
            self.assertEqual(entries[relative], hashlib.sha256(path.read_bytes()).hexdigest())
