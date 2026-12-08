from __future__ import annotations

from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.peer_heartbeat import (
    INTERVAL_SECONDS,
    PROBE_TIMEOUT_SECONDS,
    hermes_active,
    internet_available,
    publish_once,
    run_forever,
)
from pi3_kvm.zero_client import PEER_STATUS_TIMEOUT_SECONDS, ZeroClientError


class PeerHeartbeatTests(TestCase):
    def test_interval_is_shorter_than_panel_stale_window(self):
        self.assertLess(INTERVAL_SECONDS, 15)
        self.assertLess(
            2 * PROBE_TIMEOUT_SECONDS + PEER_STATUS_TIMEOUT_SECONDS,
            15,
        )

    def test_publish_once_sends_current_fixed_status(self):
        zero = Mock()
        events = []

        result = publish_once(
            zero,
            hermes_probe=lambda: (events.append("hermes"), True)[1],
            internet_probe=lambda: (events.append("internet"), False)[1],
            now=lambda: (events.append("timestamp"), 1100)[1],
        )

        zero.update_peer_status.assert_called_once_with(True, True, False, 1100)
        self.assertEqual(events, ["hermes", "internet", "timestamp"])
        self.assertIs(result, zero.update_peer_status.return_value)

    def test_loop_recovers_after_one_zero_transport_failure(self):
        zero = Mock()
        zero.update_peer_status.side_effect = [ZeroClientError("offline"), {"ok": True}]
        checks = iter((False, False, True))
        sleep = Mock()
        monotonic = Mock(side_effect=(0.0, 1.0, 6.0))

        run_forever(
            zero,
            hermes_probe=lambda: True,
            internet_probe=lambda: True,
            now=lambda: 1100,
            stop=lambda: next(checks),
            sleep=sleep,
            monotonic=monotonic,
        )

        self.assertEqual(zero.update_peer_status.call_count, 2)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [4.0, 4.0])

    def test_hermes_probe_uses_fixed_systemd_unit(self):
        run = Mock(return_value=Mock(returncode=0))
        self.assertTrue(hermes_active(run=run))
        run.assert_called_once_with(
            [
                "/usr/bin/systemctl",
                "is-active",
                "--quiet",
                "pi3-kvm-hermes-gateway.service",
            ],
            timeout=3.0,
            check=False,
        )

    def test_internet_probe_uses_http_connect_through_fixed_proxy(self):
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        connection.recv.return_value = b"HTTP/1.1 200 Connection established\r\n\r\n"
        connect = Mock(return_value=connection)

        self.assertTrue(
            internet_available(
                environment={"HTTPS_PROXY": "http://192.168.1.11:7897"},
                connect=connect,
            )
        )

        connect.assert_called_once_with(("192.168.1.11", 7897), timeout=3.0)
        self.assertEqual(
            connection.sendall.call_args.args[0],
            b"CONNECT api.deepseek.com:443 HTTP/1.1\r\n"
            b"Host: api.deepseek.com:443\r\nConnection: close\r\n\r\n",
        )
