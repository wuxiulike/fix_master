import importlib.machinery
import importlib.util
import socket
import unittest
from pathlib import Path
from unittest.mock import patch

CLIENT_PATH = Path(__file__).resolve().parents[1] / "src" / "mousectl"


def load_client(case: unittest.TestCase):
    case.assertTrue(CLIENT_PATH.exists(), "src/mousectl 尚未实现")
    loader = importlib.machinery.SourceFileLoader("zero_mouse_client", str(CLIENT_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class MouseClientTests(unittest.TestCase):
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

    def test_relative_move_request(self):
        client = load_client(self)
        args = client.parse_args(["move", "relative", "5", "-3"])
        self.assertEqual(
            client.request_from_args(args),
            {"command": "move", "mode": "relative", "x": 5, "y": -3},
        )

    def test_absolute_move_request(self):
        client = load_client(self)
        args = client.parse_args(["move", "absolute", "120", "240"])
        self.assertEqual(
            client.request_from_args(args),
            {"command": "move", "mode": "absolute", "x": 120, "y": 240},
        )

    def test_click_scroll_and_release_requests(self):
        client = load_client(self)
        self.assertEqual(
            client.request_from_args(client.parse_args(["click", "right"])),
            {"command": "click", "button": "right"},
        )
        self.assertEqual(
            client.request_from_args(client.parse_args(["scroll", "-2"])),
            {"command": "scroll", "amount": -2},
        )
        self.assertEqual(
            client.request_from_args(client.parse_args(["release-all"])),
            {"command": "release_all"},
        )
