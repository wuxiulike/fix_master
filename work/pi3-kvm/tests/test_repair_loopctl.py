import io
import runpy
from contextlib import redirect_stderr
from pathlib import Path
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[1]


class RepairLoopctlTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = runpy.run_path(
            str(ROOT / "bin/repair-loopctl"),
            run_name="repair_loopctl_test",
        )

    def test_fixed_commands_map_to_exact_protocol_requests(self):
        parser = self.module["parser"]()
        expected = {
            "status": {"command": "status"},
            "screenshot": {"command": "screenshot"},
            "observe": {"command": "observe"},
            "observe-5s": {"command": "observe_5s"},
        }

        for command, request in expected.items():
            with self.subTest(command=command):
                args = parser.parse_args([command])
                self.assertEqual(self.module["build_request"](args), request)

        args = parser.parse_args(["plan-status", "4821"])
        self.assertEqual(
            self.module["build_request"](args),
            {"command": "plan_status", "plan_id": "4821"},
        )
        with self.assertRaises(ValueError):
            self.module["build_request"](
                parser.parse_args(["plan-status", "48;21"])
            )

    def test_socket_path_and_timeout_cannot_be_overridden(self):
        parser = self.module["parser"]()

        self.assertEqual(
            self.module["SOCKET_PATH"],
            "/run/pi3-kvm-repair/repair.sock",
        )
        self.assertGreaterEqual(self.module["CLIENT_TIMEOUT_SECONDS"], 180)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["status", "--socket", "/tmp/evil.sock"])

    def test_client_has_bounded_single_line_protocol(self):
        text = (ROOT / "bin/repair-loopctl").read_text(encoding="utf-8")

        self.assertIn("65537", text)
        self.assertIn("response.count(b\"\\n\") != 1", text)
        self.assertNotIn("shell=True", text)
        self.assertNotIn("eval", text)

    def test_response_envelope_is_exact(self):
        validate = self.module["validate_response"]

        self.assertEqual(
            validate(b'{"ok":true,"result":{"state":"idle"}}\n'),
            {"ok": True, "result": {"state": "idle"}},
        )
        self.assertEqual(
            validate(b'{"ok":false,"error":"denied"}\n'),
            {"ok": False, "error": "denied"},
        )
        self.assertEqual(
            validate(b'{"ok":true,"result":"no_signal"}\n'),
            {"ok": True, "result": "no_signal"},
        )
        self.assertEqual(
            validate(b'{"ok":true,"result":"state_changed"}\n'),
            {"ok": True, "result": "state_changed"},
        )
        invalid = (
            b'{"ok":true}\n',
            b'{"ok":true,"result":{},"extra":1}\n',
            b'{"ok":false,"error":""}\n',
            b'{"ok":false,"error":"x","result":{}}\n',
            b'{"ok":true,"result":[]}\n',
            b'{"ok":true,"result":{}}\n{}\n',
            b'x' * 65537 + b'\n',
        )
        for response in invalid:
            with self.subTest(response=response[:50]), self.assertRaises(ValueError):
                validate(response)
