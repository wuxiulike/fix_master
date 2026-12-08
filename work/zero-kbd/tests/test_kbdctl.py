from __future__ import annotations

import importlib.machinery
import importlib.util
import socket
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CLIENT_PATH = ROOT / "src" / "kbdctl"


def load_client(case: unittest.TestCase):
    case.assertTrue(CLIENT_PATH.exists(), "src/kbdctl 尚未实现")
    loader = importlib.machinery.SourceFileLoader("zero_kbd_client", str(CLIENT_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ClientTests(unittest.TestCase):
    def test_default_timeout_covers_maximum_type_request(self):
        client = load_client(self)
        maximum_report_delay = 1024 * 2 * 0.040
        self.assertGreater(client.SOCKET_TIMEOUT_SECONDS, maximum_report_delay)

    def test_service_call_sets_socket_timeout(self):
        client = load_client(self)

        class HungSocket:
            timeout = None

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def settimeout(self, value):
                self.timeout = value

            def connect(self, _path):
                pass

            def sendall(self, _payload):
                pass

            def recv(self, _size):
                raise socket.timeout("timed out")

        hung = HungSocket()
        with (
            patch.object(client.socket, "AF_UNIX", 1, create=True),
            patch.object(client.socket, "socket", return_value=hung),
        ):
            with self.assertRaises(socket.timeout):
                client.call_service("/run/test.sock", {"command": "release_all"}, timeout_seconds=0.25)
        self.assertEqual(hung.timeout, 0.25)

    def test_release_all_request(self):
        client = load_client(self)
        args = client.parse_args(["release-all"])
        self.assertEqual(client.request_from_args(args), {"command": "release_all"})

    def test_press_request(self):
        client = load_client(self)
        args = client.parse_args(["press", "DEL"])
        self.assertEqual(client.request_from_args(args), {"command": "press", "keys": ["DEL"]})

    def test_combo_request(self):
        client = load_client(self)
        args = client.parse_args(["combo", "CTRL", "ALT", "DELETE"])
        self.assertEqual(
            client.request_from_args(args),
            {"command": "combo", "keys": ["CTRL", "ALT", "DELETE"]},
        )

    def test_type_request(self):
        client = load_client(self)
        args = client.parse_args(["type", "hello world"])
        self.assertEqual(client.request_from_args(args), {"command": "type", "text": "hello world"})


if __name__ == "__main__":
    unittest.main()
