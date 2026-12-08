import json
import socket
import stat
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, Mock, call, patch

from pi3_kvm.capture import CaptureError, CaptureService
from pi3_kvm.capture_server import (
    MAX_REQUEST_BYTES,
    dispatch,
    handle_connection,
    handle_request_line,
    serve,
)


class DispatchTests(TestCase):
    def setUp(self):
        self.capture = Mock(spec=CaptureService)

    def test_status(self):
        self.capture.status.return_value = {"signal": False, "device": "/dev/video0"}

        result = dispatch(self.capture, {"command": "status"})

        self.assertEqual(result, {"signal": False, "device": "/dev/video0"})
        self.capture.status.assert_called_once_with()

    def test_still(self):
        self.capture.capture_still.return_value = {"kind": "still"}

        result = dispatch(self.capture, {"command": "still"})

        self.assertEqual(result, {"kind": "still"})
        self.capture.capture_still.assert_called_once_with()

    def test_clip_passes_allowlisted_integer_durations(self):
        self.capture.capture_clip.return_value = {"kind": "clip"}

        for duration in (3, 5, 10):
            with self.subTest(duration=duration):
                dispatch(self.capture, {"command": "clip", "duration": duration})

        self.assertEqual(
            self.capture.capture_clip.call_args_list,
            [call(3), call(5), call(10)],
        )

    def test_clip_rejects_non_integer_duration(self):
        for duration in (True, 3.0, "3", None):
            with self.subTest(duration=duration), self.assertRaisesRegex(
                ValueError, "duration 必须是整数"
            ):
                dispatch(self.capture, {"command": "clip", "duration": duration})

        self.capture.capture_clip.assert_not_called()

    def test_caller_cannot_supply_device_or_artifact_paths(self):
        requests = (
            {"command": "status", "device": "/dev/video1"},
            {"command": "still", "path": "/tmp/frame.png"},
            {"command": "clip", "duration": 3, "root": "/tmp"},
        )
        for request in requests:
            with self.subTest(request=request), self.assertRaisesRegex(
                ValueError, "不允许的字段"
            ):
                dispatch(self.capture, request)

    def test_unknown_command_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "未知命令"):
            dispatch(self.capture, {"command": "shell"})

    def test_non_string_command_is_rejected(self):
        for command in ([], {}):
            with self.subTest(command=command), self.assertRaisesRegex(
                ValueError, "未知命令"
            ):
                dispatch(self.capture, {"command": command})


class RequestLineTests(TestCase):
    def setUp(self):
        self.capture = Mock(spec=CaptureService)
        self.capture.status.return_value = {"signal": False, "device": "/dev/video0"}

    def test_request_must_be_json_object(self):
        response = handle_request_line(self.capture, b'["status"]\n')

        self.assertEqual(response["ok"], False)
        self.assertEqual(response["error"]["code"], "invalid_request")
        self.assertIn("JSON 对象", response["error"]["message"])

    def test_request_must_be_one_complete_line(self):
        response = handle_request_line(self.capture, b'{"command":"status"}')

        self.assertEqual(response["ok"], False)
        self.assertEqual(response["error"]["code"], "invalid_request")
        self.assertIn("单行", response["error"]["message"])

    def test_request_line_at_64_kib_is_accepted(self):
        prefix = b'{"command":"status"}'
        raw = prefix + b" " * (MAX_REQUEST_BYTES - len(prefix) - 1) + b"\n"

        response = handle_request_line(self.capture, raw)

        self.assertEqual(len(raw), 64 * 1024)
        self.assertEqual(response["ok"], True)

    def test_request_line_over_64_kib_is_rejected(self):
        prefix = b'{"command":"status"}'
        raw = prefix + b" " * (MAX_REQUEST_BYTES - len(prefix)) + b"\n"

        response = handle_request_line(self.capture, raw)

        self.assertEqual(len(raw), 64 * 1024 + 1)
        self.assertEqual(response["ok"], False)
        self.assertEqual(response["error"]["code"], "invalid_request")
        self.assertIn("64 KiB", response["error"]["message"])

    def test_capture_error_becomes_structured_error(self):
        self.capture.capture_still.side_effect = CaptureError("没有有效 HDMI 信号")

        response = handle_request_line(self.capture, b'{"command":"still"}\n')

        self.assertEqual(
            response,
            {
                "ok": False,
                "error": {
                    "code": "capture_error",
                    "message": "没有有效 HDMI 信号",
                },
            },
        )

    def test_non_string_command_becomes_structured_invalid_request(self):
        response = handle_request_line(self.capture, b'{"command":[]}\n')

        self.assertEqual(response["ok"], False)
        self.assertEqual(response["error"]["code"], "invalid_request")
        self.assertIn("未知命令", response["error"]["message"])


class SocketServerTests(TestCase):
    def test_connection_read_has_finite_timeout(self):
        server_end, client_end = socket.socketpair()
        self.addCleanup(server_end.close)
        self.addCleanup(client_end.close)
        client_end.settimeout(1)

        handle_connection(server_end, Mock(spec=CaptureService), read_timeout=0.01)

        response = json.loads(client_end.recv(4096))
        self.assertEqual(response["ok"], False)
        self.assertEqual(response["error"]["code"], "read_timeout")

    def test_server_uses_unix_socket_not_tcp(self):
        listener = Mock()
        listener.accept.side_effect = StopIteration
        owned = SimpleNamespace(st_mode=stat.S_IFSOCK, st_dev=1, st_ino=1)
        unix_family = 12345
        with tempfile.TemporaryDirectory() as directory, patch.object(
            socket, "AF_UNIX", unix_family, create=True
        ), patch(
            "pi3_kvm.capture_server.socket.socket", return_value=listener
        ) as socket_factory, patch("pi3_kvm.capture_server.os.chmod"), patch.object(
            Path, "lstat", side_effect=[FileNotFoundError, owned, owned]
        ), patch.object(Path, "unlink"):
            socket_path = Path(directory) / "capture.sock"

            with self.assertRaises(StopIteration):
                serve(socket_path, Mock(spec=CaptureService))

        socket_factory.assert_called_once_with(unix_family, socket.SOCK_STREAM)
        listener.bind.assert_called_once_with(str(socket_path))
        listener.listen.assert_called_once_with(8)
        listener.close.assert_called_once_with()

    def test_disconnected_client_does_not_stop_server(self):
        connection = MagicMock()
        reader = connection.makefile.return_value.__enter__.return_value
        reader.readline.return_value = b'{"command":"status"}\n'
        connection.sendall.side_effect = BrokenPipeError
        listener = Mock()
        listener.accept.side_effect = [(connection, None), StopIteration]
        owned = SimpleNamespace(st_mode=stat.S_IFSOCK, st_dev=1, st_ino=2)
        capture = Mock(spec=CaptureService)
        capture.status.return_value = {"signal": False, "device": "/dev/video0"}
        unix_family = 12345

        with tempfile.TemporaryDirectory() as directory, patch.object(
            socket, "AF_UNIX", unix_family, create=True
        ), patch(
            "pi3_kvm.capture_server.socket.socket", return_value=listener
        ), patch("pi3_kvm.capture_server.os.chmod"), patch.object(
            Path, "lstat", side_effect=[FileNotFoundError, owned, owned]
        ), patch.object(Path, "unlink"):
            with self.assertRaises(StopIteration):
                serve(Path(directory) / "capture.sock", capture)

        self.assertEqual(listener.accept.call_count, 2)

    def test_connection_reset_while_reading_does_not_stop_server(self):
        connection = MagicMock()
        connection.makefile.side_effect = ConnectionResetError
        listener = Mock()
        listener.accept.side_effect = [(connection, None), StopIteration]
        owned = SimpleNamespace(st_mode=stat.S_IFSOCK, st_dev=1, st_ino=3)
        unix_family = 12345

        with tempfile.TemporaryDirectory() as directory, patch.object(
            socket, "AF_UNIX", unix_family, create=True
        ), patch(
            "pi3_kvm.capture_server.socket.socket", return_value=listener
        ), patch("pi3_kvm.capture_server.os.chmod"), patch.object(
            Path, "lstat", side_effect=[FileNotFoundError, owned, owned]
        ), patch.object(Path, "unlink"):
            with self.assertRaises(StopIteration):
                serve(Path(directory) / "capture.sock", Mock(spec=CaptureService))

        self.assertEqual(listener.accept.call_count, 2)

    def test_existing_regular_file_is_not_deleted(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "capture.sock"
            socket_path.write_text("keep", encoding="utf-8")

            with self.assertRaisesRegex(FileExistsError, "不是 Unix 套接字"):
                serve(socket_path, Mock(spec=CaptureService))

            self.assertEqual(socket_path.read_text(encoding="utf-8"), "keep")

    def test_existing_active_socket_is_not_deleted(self):
        socket_path = Path("capture.sock")
        active = SimpleNamespace(st_mode=stat.S_IFSOCK, st_dev=1, st_ino=10)
        probe = Mock()
        unix_family = 12345

        with patch.object(socket, "AF_UNIX", unix_family, create=True), patch(
            "pi3_kvm.capture_server.socket.socket", return_value=probe
        ), patch.object(Path, "lstat", return_value=active), patch.object(
            Path, "unlink"
        ) as unlink:
            with self.assertRaisesRegex(FileExistsError, "正在使用"):
                serve(socket_path, Mock(spec=CaptureService))

        probe.connect.assert_called_once_with(str(socket_path))
        probe.close.assert_called_once_with()
        unlink.assert_not_called()

    def test_bind_failure_does_not_delete_socket_created_by_other_process(self):
        socket_path = Path("capture.sock")
        other = SimpleNamespace(st_mode=stat.S_IFSOCK, st_dev=1, st_ino=20)
        listener = Mock()
        listener.bind.side_effect = OSError("address in use")
        unix_family = 12345

        with patch.object(socket, "AF_UNIX", unix_family, create=True), patch(
            "pi3_kvm.capture_server.socket.socket", return_value=listener
        ), patch.object(
            Path, "lstat", side_effect=[FileNotFoundError, other]
        ), patch.object(Path, "unlink") as unlink:
            with self.assertRaisesRegex(OSError, "address in use"):
                serve(socket_path, Mock(spec=CaptureService))

        listener.close.assert_called_once_with()
        unlink.assert_not_called()

    def test_cleanup_does_not_delete_replaced_socket(self):
        socket_path = Path("capture.sock")
        owned = SimpleNamespace(st_mode=stat.S_IFSOCK, st_dev=1, st_ino=30)
        replacement = SimpleNamespace(st_mode=stat.S_IFSOCK, st_dev=1, st_ino=31)
        listener = Mock()
        listener.accept.side_effect = StopIteration
        unix_family = 12345

        with patch.object(socket, "AF_UNIX", unix_family, create=True), patch(
            "pi3_kvm.capture_server.socket.socket", return_value=listener
        ), patch("pi3_kvm.capture_server.os.chmod"), patch.object(
            Path,
            "lstat",
            side_effect=[FileNotFoundError, owned, replacement],
        ), patch.object(Path, "unlink") as unlink:
            with self.assertRaises(StopIteration):
                serve(socket_path, Mock(spec=CaptureService))

        unlink.assert_not_called()

    def test_cleanup_deletes_socket_still_owned_by_server(self):
        socket_path = Path("capture.sock")
        owned = SimpleNamespace(st_mode=stat.S_IFSOCK, st_dev=1, st_ino=40)
        listener = Mock()
        listener.accept.side_effect = StopIteration
        unix_family = 12345

        with patch.object(socket, "AF_UNIX", unix_family, create=True), patch(
            "pi3_kvm.capture_server.socket.socket", return_value=listener
        ), patch("pi3_kvm.capture_server.os.chmod"), patch.object(
            Path, "lstat", side_effect=[FileNotFoundError, owned, owned]
        ), patch.object(Path, "unlink") as unlink:
            with self.assertRaises(StopIteration):
                serve(socket_path, Mock(spec=CaptureService))

        unlink.assert_called_once_with()
