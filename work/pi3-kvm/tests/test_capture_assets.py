from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import socket
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
CLIENT_PATH = ROOT / "bin" / "capturectl"
SERVICE_PATH = ROOT / "systemd" / "pi3-kvm-capture.service"
EDID_PATH = ROOT / "edid" / "two-lane.edid"


def load_client(case: unittest.TestCase):
    case.assertTrue(CLIENT_PATH.exists(), "bin/capturectl 尚未实现")
    loader = importlib.machinery.SourceFileLoader(
        "pi3_kvm_capture_client", str(CLIENT_PATH)
    )
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class CaptureAssetTests(unittest.TestCase):
    def test_service_is_local_and_hardened(self):
        self.assertTrue(SERVICE_PATH.exists(), "systemd 单元尚未实现")
        text = SERVICE_PATH.read_text(encoding="utf-8")

        for setting in (
            "RuntimeDirectory=pi3-kvm",
            "StateDirectory=pi3-kvm",
            "NoNewPrivileges=yes",
            "ProtectSystem=strict",
            "ProtectHome=yes",
            "ReadWritePaths=/run/pi3-kvm /var/lib/pi3-kvm",
            "RestrictAddressFamilies=AF_UNIX",
            "DevicePolicy=closed",
            "ExecStartPre=/usr/bin/v4l2-ctl -d /dev/v4l-subdev0 --clear-edid 0",
            "ExecStartPre=/usr/bin/v4l2-ctl -d /dev/v4l-subdev0 --set-edid pad=0,file=/usr/local/share/pi3-kvm/two-lane.edid",
            "DeviceAllow=/dev/video0 rw",
            "DeviceAllow=/dev/v4l-subdev0 rw",
        ):
            with self.subTest(setting=setting):
                self.assertIn(setting, text)
        self.assertNotIn("AF_INET", text)
        self.assertNotIn("0.0.0.0", text)
        device_rules = [
            line for line in text.splitlines() if line.startswith("DeviceAllow=")
        ]
        self.assertEqual(
            device_rules,
            [
                "DeviceAllow=/dev/video0 rw",
                "DeviceAllow=/dev/v4l-subdev0 rw",
            ],
        )
        self.assertRegex(text, r"--clear-edid 0[\s\S]*--set-edid")
        self.assertNotIn("type=hdmi", text)
        self.assertNotIn("/dev/media2", text)

    def test_two_lane_edid_is_valid_and_excludes_1080p50_60(self):
        self.assertTrue(EDID_PATH.exists(), "两通道 EDID 尚未实现")
        edid = bytes.fromhex(EDID_PATH.read_text(encoding="ascii"))

        self.assertEqual(len(edid), 256)
        self.assertEqual(edid[:8], b"\x00\xff\xff\xff\xff\xff\xff\x00")
        self.assertEqual(sum(edid[:128]) % 256, 0)
        self.assertEqual(sum(edid[128:]) % 256, 0)
        self.assertEqual(edid[46:54], b"\x01" * 8)
        dtd_720p60 = bytes.fromhex(
            "1a 1d 00 80 51 d0 1c 20 40 80 35 00 e0 0e 11 00 00 1c"
        )
        self.assertEqual(edid[54:72], dtd_720p60)
        self.assertEqual(edid[176:194], dtd_720p60)
        self.assertEqual(edid[194:212], dtd_720p60)
        svds = edid[133:145]
        self.assertEqual(
            svds,
            bytes.fromhex("84 13 22 21 20 05 14 02 11 01 06 15"),
        )
        self.assertNotIn(16, (value & 0x7F for value in svds))
        self.assertNotIn(31, (value & 0x7F for value in svds))

    def test_client_uses_only_fixed_unix_socket(self):
        client = load_client(self)
        unix_socket = Mock()
        unix_socket.__enter__ = Mock(return_value=unix_socket)
        unix_socket.__exit__ = Mock(return_value=False)
        reader = Mock()
        reader.read.return_value = b'{"ok":true,"result":{}}\n'
        reader.readline.return_value = b'{"ok":true,"result":{}}\n'
        unix_socket.makefile.return_value.__enter__ = Mock(return_value=reader)
        unix_socket.makefile.return_value.__exit__ = Mock(return_value=False)

        unix_family = 12345
        with patch.object(
            client.socket, "AF_UNIX", unix_family, create=True
        ), patch.object(client.socket, "socket", return_value=unix_socket) as factory:
            response = client.exchange({"command": "status"})

        self.assertEqual(response, {"ok": True, "result": {}})
        factory.assert_called_once_with(unix_family, socket.SOCK_STREAM)
        unix_socket.connect.assert_called_once_with("/run/pi3-kvm/capture.sock")

    def test_client_rejects_a_second_response_line(self):
        client = load_client(self)
        unix_socket = Mock()
        unix_socket.__enter__ = Mock(return_value=unix_socket)
        unix_socket.__exit__ = Mock(return_value=False)
        reader = Mock()
        reader.read.return_value = b'{"ok":true,"result":{}}\n{"extra":true}\n'
        reader.readline.return_value = b'{"ok":true,"result":{}}\n'
        unix_socket.makefile.return_value.__enter__ = Mock(return_value=reader)
        unix_socket.makefile.return_value.__exit__ = Mock(return_value=False)

        with patch.object(
            client.socket, "AF_UNIX", 12345, create=True
        ), patch.object(client.socket, "socket", return_value=unix_socket):
            with self.assertRaises(ValueError):
                client.exchange({"command": "status"})


class CaptureClientArgumentTests(unittest.TestCase):
    def setUp(self):
        self.client = load_client(self)

    def test_status_and_still_build_commands_without_fields(self):
        for command in ("status", "still"):
            with self.subTest(command=command):
                args = self.client.parse_args([command])
                self.assertEqual(
                    self.client.request_from_args(args), {"command": command}
                )

    def test_clip_requires_allowlisted_integer_duration(self):
        for duration in (3, 5, 10):
            with self.subTest(duration=duration):
                args = self.client.parse_args(["clip", str(duration)])
                self.assertEqual(
                    self.client.request_from_args(args),
                    {"command": "clip", "duration": duration},
                )

    def test_clip_rejects_missing_or_non_allowlisted_duration(self):
        invalid_arguments = (["clip"], ["clip", "4"], ["clip", "3.0"])
        for arguments in invalid_arguments:
            with self.subTest(arguments=arguments), contextlib.redirect_stderr(
                io.StringIO()
            ), self.assertRaises(SystemExit) as raised:
                self.client.parse_args(arguments)
            self.assertEqual(raised.exception.code, 2)

    def test_other_commands_fields_and_socket_paths_are_rejected(self):
        invalid_arguments = (
            ["shell"],
            ["status", "3"],
            ["still", "/tmp/frame.png"],
            ["status", "--socket", "/tmp/foreign.sock"],
        )
        for arguments in invalid_arguments:
            with self.subTest(arguments=arguments), contextlib.redirect_stderr(
                io.StringIO()
            ), self.assertRaises(SystemExit) as raised:
                self.client.parse_args(arguments)
            self.assertEqual(raised.exception.code, 2)

    def test_request_builder_never_assembles_other_commands_or_fields(self):
        invalid_args = (
            SimpleNamespace(command="shell", duration=None),
            SimpleNamespace(command="status", duration=3),
            SimpleNamespace(command="clip", duration=4),
        )
        for args in invalid_args:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.client.request_from_args(args)


class CaptureClientProtocolTests(unittest.TestCase):
    def setUp(self):
        self.client = load_client(self)

    def test_request_is_one_complete_line_within_64_kib(self):
        raw = self.client.encode_request({"command": "status"})

        self.assertTrue(raw.endswith(b"\n"))
        self.assertNotIn(b"\n", raw[:-1])
        self.assertLessEqual(len(raw), 64 * 1024)
        self.assertEqual(json.loads(raw), {"command": "status"})

    def test_response_line_at_64_kib_is_accepted(self):
        prefix = b'{"ok":true}'
        raw = prefix + b" " * (64 * 1024 - len(prefix) - 1) + b"\n"

        self.assertEqual(len(raw), 64 * 1024)
        self.assertEqual(self.client.decode_response(raw), {"ok": True})

    def test_incomplete_or_overlong_response_line_is_rejected(self):
        invalid_lines = (
            b'{"ok":true}',
            b'{"ok":true}' + b" " * (64 * 1024 - 11) + b"\n",
        )
        for raw in invalid_lines:
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                self.client.decode_response(raw)

    def test_invalid_json_and_non_object_response_are_rejected(self):
        for raw in (b"not-json\n", b"[]\n", b'{"ok":true,"result":NaN}\n'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.client.decode_response(raw)

    def test_main_exit_codes_are_stable(self):
        cases = (
            ({"ok": True, "result": {}}, None, 0),
            (
                {
                    "ok": False,
                    "error": {"code": "capture_error", "message": "no signal"},
                },
                None,
                1,
            ),
            (None, OSError("socket unavailable"), 2),
            (None, ValueError("invalid JSON response"), 2),
        )
        for response, error, expected in cases:
            exchange = Mock(side_effect=error) if error else Mock(return_value=response)
            with self.subTest(expected=expected), patch.object(
                self.client, "exchange", exchange
            ), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()
            ):
                self.assertEqual(self.client.main(["status"]), expected)

    def test_malformed_response_envelopes_exit_2(self):
        malformed = (
            {"ok": True},
            {"ok": False},
            {"ok": True, "error": {"code": "x", "message": "bad"}},
            {"ok": False, "error": "not-an-object"},
            {"ok": False, "error": {"code": "x"}},
            {"ok": False, "error": {"code": "x", "message": "bad", "extra": 1}},
        )
        for response in malformed:
            with self.subTest(response=response), patch.object(
                self.client, "exchange", return_value=response
            ), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()
            ):
                self.assertEqual(self.client.main(["status"]), 2)

    def test_response_without_boolean_ok_is_protocol_error(self):
        with patch.object(
            self.client, "exchange", return_value={"result": {}}
        ), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
            io.StringIO()
        ):
            self.assertEqual(self.client.main(["status"]), 2)


if __name__ == "__main__":
    unittest.main()
