from __future__ import annotations

import json
import subprocess
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.zero_client import ZeroClient, ZeroClientError


class ZeroClientTests(TestCase):
    def make_client(self, response: bytes | str | None = None) -> tuple[ZeroClient, Mock]:
        if response is None:
            response = b'{"ok":true,"result":{"profile":"safe"}}\n'
        run = Mock(return_value=Mock(returncode=0, stdout=response, stderr=b""))
        return ZeroClient("/var/lib/pi3-kvm/keys/zero_executor", run), run

    def test_ssh_target_command_identity_and_host_key_are_fixed(self):
        client, run = self.make_client()

        client.status()

        argv = run.call_args.args[0]
        self.assertEqual(argv[-2:], ["zero-kvm@192.168.1.134", "request"])
        self.assertIn("/var/lib/pi3-kvm/keys/zero_executor", argv)
        self.assertIn(
            "UserKnownHostsFile=/var/lib/pi3-kvm/keys/known_hosts", argv
        )
        for option in (
            "BatchMode=yes",
            "StrictHostKeyChecking=yes",
            "PasswordAuthentication=no",
            "KbdInteractiveAuthentication=no",
            "IdentitiesOnly=yes",
            "ClearAllForwardings=yes",
        ):
            self.assertIn(option, argv)
        self.assertNotIn("shell=True", repr(run.call_args))

    def test_fixed_methods_build_one_complete_json_line(self):
        client, run = self.make_client()
        cases = [
            (
                lambda: client.execute({"version": 1}),
                {"operation": "execute", "plan": {"version": 1}},
                125,
            ),
            (client.emergency_release, {"operation": "emergency_release"}, 100),
            (client.status, {"operation": "status"}, 10),
            (
                lambda: client.announce(
                    {
                        "plan_id": "4821",
                        "expires_at": 1220,
                        "goal": "进入启动菜单",
                        "risk": "medium",
                    }
                ),
                {
                    "operation": "announce",
                    "summary": {
                        "plan_id": "4821",
                        "expires_at": 1220,
                        "goal": "进入启动菜单",
                        "risk": "medium",
                    },
                },
                10,
            ),
            (
                client.poll_local_approval,
                {"operation": "poll_local_approval"},
                10,
            ),
            (
                lambda: client.update_peer_status(True, False, True, 1100),
                {
                    "operation": "update_peer_status",
                    "pi3": True,
                    "hermes": False,
                    "internet": True,
                    "timestamp": 1100,
                },
                4,
            ),
        ]
        for invoke, expected, timeout in cases:
            with self.subTest(expected=expected):
                run.reset_mock()
                invoke()
                payload = run.call_args.kwargs["input"]
                self.assertTrue(payload.endswith(b"\n"))
                self.assertEqual(payload.count(b"\n"), 1)
                self.assertEqual(json.loads(payload), expected)
                self.assertEqual(run.call_args.kwargs["timeout"], timeout)

    def test_response_must_be_one_bounded_json_object_with_boolean_ok(self):
        invalid = [
            b"{}",
            b"[]\n",
            b'{"ok":"yes"}\n',
            b'{"ok":true}\n{}\n',
            b"x" * 65536 + b"\n",
        ]
        for response in invalid:
            with self.subTest(length=len(response)):
                client, _ = self.make_client(response)
                with self.assertRaisesRegex(ZeroClientError, "响应"):
                    client.status()

    def test_structured_remote_error_is_reported(self):
        client, run = self.make_client(b'{"ok":false,"error":"plan expired"}\n')
        run.return_value.returncode = 1

        with self.assertRaisesRegex(ZeroClientError, "plan expired"):
            client.status()

    def test_timeout_is_wrapped_without_retry(self):
        run = Mock(side_effect=subprocess.TimeoutExpired(["ssh"], 140))
        client = ZeroClient("/var/lib/pi3-kvm/keys/zero_executor", run)

        with self.assertRaisesRegex(ZeroClientError, "超时"):
            client.status()

        run.assert_called_once()
