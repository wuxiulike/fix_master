from __future__ import annotations

import errno
import importlib.util
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SERVICE_PATH = SRC / "service.py"
sys.path.insert(0, str(SRC))


def load_service(case: unittest.TestCase):
    case.assertTrue(SERVICE_PATH.exists(), "src/service.py 尚未实现")
    spec = importlib.util.spec_from_file_location("zero_kbd_service", SERVICE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class ServiceTests(unittest.TestCase):
    def test_response_tolerates_client_disconnect(self):
        service = load_service(self)

        class DisconnectedClient:
            def sendall(self, _payload):
                raise BrokenPipeError(errno.EPIPE, "client disconnected")

        with self.assertLogs(level="WARNING") as logs:
            service._send_response(DisconnectedClient(), {"ok": True})
        self.assertIn("client disconnected", "\n".join(logs.output))

    def test_release_all_builds_release_only(self):
        service = load_service(self)
        self.assertEqual(service.build_reports({"command": "release_all"}), [bytes(8)])

    def test_release_all_rejects_extra_fields(self):
        service = load_service(self)
        with self.assertRaisesRegex(ValueError, "不允许的字段"):
            service.build_reports({"command": "release_all", "hid": "/dev/hidg9"})

    def test_press_builds_press_and_release(self):
        service = load_service(self)
        reports = service.build_reports({"command": "press", "keys": ["DEL"]})
        self.assertEqual(reports, [bytes([0, 0, 76, 0, 0, 0, 0, 0]), bytes(8)])

    def test_combo_builds_press_and_release(self):
        service = load_service(self)
        reports = service.build_reports(
            {"command": "combo", "keys": ["CTRL", "ALT", "DELETE"]}
        )
        self.assertEqual(reports, [bytes([5, 0, 76, 0, 0, 0, 0, 0]), bytes(8)])

    def test_type_releases_each_character(self):
        service = load_service(self)
        reports = service.build_reports({"command": "type", "text": "aA"})
        self.assertEqual(
            reports,
            [
                bytes([0, 0, 4, 0, 0, 0, 0, 0]), bytes(8),
                bytes([2, 0, 4, 0, 0, 0, 0, 0]), bytes(8),
            ],
        )

    def test_long_text_is_rejected(self):
        service = load_service(self)
        with self.assertRaisesRegex(ValueError, "1,024"):
            service.build_reports({"command": "type", "text": "a" * 1025})

    def test_non_ascii_text_is_rejected(self):
        service = load_service(self)
        with self.assertRaisesRegex(ValueError, "不支持字符"):
            service.build_reports({"command": "type", "text": "中文"})

    def test_fake_hid_file_ends_released(self):
        service = load_service(self)
        reports = service.build_reports({"command": "press", "keys": ["F2"]})
        with tempfile.TemporaryDirectory() as directory:
            hid_path = Path(directory) / "hidg0"
            hid_path.touch()
            service.write_reports(str(hid_path), reports, delay_seconds=0)
            self.assertEqual(hid_path.read_bytes(), b"".join(reports) + bytes(8))

    def test_write_reports_releases_when_cancelled_between_reports(self):
        service = load_service(self)
        cancelled = threading.Event()
        writes = []

        def write(_fd, report):
            writes.append(report)
            if len(writes) == 1:
                cancelled.set()
            return len(report)

        with (
            patch.object(service.os, "open", return_value=7),
            patch.object(service.os, "write", side_effect=write),
            patch.object(service.os, "close"),
        ):
            with self.assertRaisesRegex(RuntimeError, "操作已取消"):
                service.write_reports(
                    "/dev/fake",
                    [bytes([0, 0, 4, 0, 0, 0, 0, 0]), bytes(8)],
                    0,
                    cancel_event=cancelled,
                )

        self.assertEqual(
            writes,
            [bytes([0, 0, 4, 0, 0, 0, 0, 0]), bytes(8)],
        )

    def test_release_all_preempts_an_active_dispatch(self):
        service = load_service(self)
        type_started = threading.Event()
        release_written = threading.Event()
        errors = []

        def writer(_path, _reports, _delay, cancel_event=None):
            if cancel_event is None:
                release_written.set()
                return
            type_started.set()
            if not cancel_event.wait(1):
                raise AssertionError("release_all 没有设置取消事件")
            raise RuntimeError("操作已取消")

        dispatcher = service.KeyboardDispatcher(
            "/dev/fake", 0, writer=writer
        )

        def type_text():
            try:
                dispatcher.handle({"command": "type", "text": "abc"})
            except RuntimeError as error:
                errors.append(str(error))

        worker = threading.Thread(target=type_text)
        worker.start()
        self.assertTrue(type_started.wait(1))
        dispatcher.handle({"command": "release_all"})
        worker.join(1)

        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, ["操作已取消"])
        self.assertTrue(release_written.is_set())

    def test_release_all_cancels_already_queued_dispatch_before_new_work(self):
        service = load_service(self)
        active_started = threading.Event()
        allow_active_exit = threading.Event()
        queued_started = threading.Event()
        calls = []
        errors = []

        def writer(_path, reports, _delay, cancel_event=None):
            if cancel_event is None:
                calls.append("release")
                return
            if not active_started.is_set():
                calls.append("active")
                active_started.set()
                self.assertTrue(cancel_event.wait(1), "release_all 没有取消活动请求")
                self.assertTrue(allow_active_exit.wait(1))
                raise RuntimeError("操作已取消")
            calls.append("new" if reports[0][2] == 6 else "queued")

        dispatcher = service.KeyboardDispatcher("/dev/fake", 0, writer=writer)

        def dispatch(name, text):
            if name == "queued":
                queued_started.set()
            try:
                dispatcher.handle({"command": "type", "text": text})
            except RuntimeError as error:
                errors.append((name, str(error)))

        active = threading.Thread(target=dispatch, args=("active", "a"))
        queued = threading.Thread(target=dispatch, args=("queued", "b"))
        release = threading.Thread(
            target=dispatcher.handle,
            args=({"command": "release_all"},),
        )
        active.start()
        self.assertTrue(active_started.wait(1))
        queued.start()
        self.assertTrue(queued_started.wait(1))
        release.start()
        self.assertTrue(dispatcher.cancelled.wait(1))
        allow_active_exit.set()

        for worker in (active, queued, release):
            worker.join(1)
            self.assertFalse(worker.is_alive())

        self.assertEqual(calls, ["active", "release"])
        self.assertEqual(
            sorted(errors),
            [("active", "操作已取消"), ("queued", "操作已取消")],
        )

        dispatcher.handle({"command": "type", "text": "c"})
        self.assertEqual(calls, ["active", "release", "new"])

    def test_eagain_is_retried_for_release_report(self):
        service = load_service(self)
        busy = BlockingIOError(errno.EAGAIN, "device busy")
        with (
            patch.object(service.os, "write", side_effect=[busy, 8]) as write,
            patch.object(service.time, "sleep") as sleep,
        ):
            service._write_report(123, bytes(8))
        self.assertEqual(write.call_count, 2)
        sleep.assert_called_once()

    def test_final_release_failure_is_reported(self):
        service = load_service(self)
        with (
            patch.object(service.os, "open", return_value=123),
            patch.object(service.os, "write", side_effect=OSError("release failed")),
            patch.object(service.os, "close"),
        ):
            with self.assertRaisesRegex(OSError, "release failed"):
                service.write_reports("/dev/fake", [], delay_seconds=0)

    def test_incomplete_request_times_out(self):
        service = load_service(self)
        reader, writer = socket.socketpair()
        try:
            reader.settimeout(0.01)
            with self.assertRaisesRegex(ValueError, "请求超时"):
                service._read_request(reader)
        finally:
            reader.close()
            writer.close()

    def test_stop_signal_requests_clean_shutdown(self):
        service = load_service(self)
        with self.assertRaises(service.StopRequested):
            service._request_stop(None, None)

    def test_shutdown_release_allows_disconnected_usb_host(self):
        service = load_service(self)
        disconnected = OSError(errno.ESHUTDOWN, "endpoint shutdown")
        with (
            self.assertLogs(level="WARNING") as logs,
        ):
            dispatcher = service.KeyboardDispatcher(
                "/dev/hidg0", 0, writer=lambda *_args, **_kwargs: (_ for _ in ()).throw(disconnected)
            )
            dispatcher.shutdown()
        self.assertIn("USB host disconnected", "\n".join(logs.output))

    def test_shutdown_release_reports_other_io_errors(self):
        service = load_service(self)
        failure = OSError(errno.EIO, "I/O failure")
        dispatcher = service.KeyboardDispatcher(
            "/dev/hidg0", 0, writer=lambda *_args, **_kwargs: (_ for _ in ()).throw(failure)
        )
        with self.assertRaisesRegex(OSError, "I/O failure"):
            dispatcher.shutdown()

    def test_stop_signal_is_preserved_when_release_also_fails(self):
        service = load_service(self)
        release_failed = OSError(errno.ESHUTDOWN, "endpoint shutdown")
        with (
            patch.object(service.os, "open", return_value=123),
            patch.object(
                service.os,
                "write",
                side_effect=[service.StopRequested(), release_failed],
            ),
            patch.object(service.os, "close"),
            self.assertLogs(level="ERROR") as logs,
        ):
            with self.assertRaises(service.StopRequested):
                service.write_reports("/dev/fake", [bytes(8)], delay_seconds=0)
        self.assertIn("release after interrupted write failed", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
