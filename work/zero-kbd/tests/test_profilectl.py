import importlib.machinery
import importlib.util
import socket
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

CLIENT_PATH = Path(__file__).resolve().parents[1] / "src" / "profilectl"


def load_client(case: TestCase):
    case.assertTrue(CLIENT_PATH.exists(), "src/profilectl 尚未实现")
    loader = importlib.machinery.SourceFileLoader("zero_profile_client", str(CLIENT_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ProfileClientTests(TestCase):
    def test_default_timeout_covers_worst_case_profile_switch(self):
        client = load_client(self)
        self.assertGreaterEqual(client.SOCKET_TIMEOUT_SECONDS, 75.0)

    def test_cli_commands_map_to_fixed_profiles(self):
        client = load_client(self)
        self.assertTrue(hasattr(client, "request_for"), "request_for 尚未实现")
        expected = {
            "safe": "safe",
            "boot-windows": "boot_windows",
            "boot-ubuntu": "boot_ubuntu",
            "runtime": "runtime",
            "net-driver": "net_driver",
            "net-windows": "net_windows",
            "net-linux": "net_linux",
        }
        for command, profile in expected.items():
            with self.subTest(command=command):
                self.assertEqual(client.request_for(command), {"profile": profile})

    def test_status_remains_read_only_command(self):
        client = load_client(self)
        self.assertEqual(client.request_from_args(client.parse_args(["status"])), {"command": "status"})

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
                client.call_service("/run/test.sock", {"command": "status"}, timeout_seconds=0.25)
        self.assertEqual(hung.timeout, 0.25)
