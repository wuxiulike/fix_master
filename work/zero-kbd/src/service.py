from __future__ import annotations

import argparse
import errno
import json
import logging
import os
import signal
import socket
import stat
import threading
import time
from typing import Any

from keymap import char_to_report, keys_to_report

RELEASE_REPORT = bytes(8)
MAX_TYPE_LENGTH = 1024
MAX_REQUEST_BYTES = 65536
REQUEST_TIMEOUT_SECONDS = 2.0
WRITE_RETRY_ATTEMPTS = 5
WRITE_RETRY_SECONDS = 0.01


class StopRequested(Exception):
    pass


def _request_stop(_signum: int | None, _frame: Any) -> None:
    raise StopRequested


def build_reports(request: dict[str, Any]) -> list[bytes]:
    command = request.get("command")
    if command == "release_all":
        extra = set(request) - {"command"}
        if extra:
            raise ValueError(f"不允许的字段: {sorted(extra)}")
        return [RELEASE_REPORT]
    if command in {"press", "combo"}:
        keys = request.get("keys")
        if not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys):
            raise ValueError("keys 必须是非空字符串列表")
        if command == "press" and len(keys) != 1:
            raise ValueError("press 只接受一个按键")
        return [keys_to_report(keys), RELEASE_REPORT]
    if command == "type":
        text = request.get("text")
        if not isinstance(text, str):
            raise ValueError("text 必须是字符串")
        if len(text) > MAX_TYPE_LENGTH:
            raise ValueError("type 单次最多 1,024 个字符")
        reports: list[bytes] = []
        for character in text:
            reports.extend([char_to_report(character), RELEASE_REPORT])
        return reports
    raise ValueError(f"未知命令: {command!r}")


def _write_report(fd: int, report: bytes) -> None:
    if len(report) != 8:
        raise ValueError("HID 报告必须为 8 字节")
    for attempt in range(WRITE_RETRY_ATTEMPTS):
        try:
            written = os.write(fd, report)
        except BlockingIOError as error:
            if error.errno not in {errno.EAGAIN, errno.EWOULDBLOCK}:
                raise
        except InterruptedError:
            pass
        else:
            if written != 8:
                raise OSError(f"HID 仅写入 {written}/8 字节")
            return
        if attempt + 1 < WRITE_RETRY_ATTEMPTS:
            time.sleep(WRITE_RETRY_SECONDS)
    raise BlockingIOError(errno.EAGAIN, "HID 写入重试耗尽")


def write_reports(
    hid_path: str,
    reports: list[bytes],
    delay_seconds: float,
    cancel_event: threading.Event | None = None,
) -> None:
    flags = os.O_WRONLY | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(hid_path, flags)
    try:
        try:
            for report in reports:
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("操作已取消")
                _write_report(fd, report)
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("操作已取消")
                if delay_seconds and cancel_event is not None:
                    if cancel_event.wait(delay_seconds):
                        raise RuntimeError("操作已取消")
                elif delay_seconds:
                    time.sleep(delay_seconds)
        except BaseException:
            try:
                _write_report(fd, RELEASE_REPORT)
            except OSError as release_error:
                logging.error("release after interrupted write failed: %s", release_error)
            raise
        else:
            _write_report(fd, RELEASE_REPORT)
    finally:
        os.close(fd)


class KeyboardDispatcher:
    def __init__(
        self,
        hid_path: str,
        delay_seconds: float,
        writer: Any = write_reports,
    ) -> None:
        self.hid_path = hid_path
        self.delay_seconds = delay_seconds
        self.writer = writer
        self.cancelled = threading.Event()
        self.stopped = threading.Event()
        self.write_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.cancel_epoch = 0
        self.emergency_pending = 0

    def _begin_emergency(self) -> None:
        with self.state_lock:
            self.cancel_epoch += 1
            self.emergency_pending += 1
            self.cancelled.set()

    def _end_emergency(self) -> None:
        with self.state_lock:
            self.emergency_pending -= 1
            if self.emergency_pending == 0 and not self.stopped.is_set():
                self.cancelled.clear()

    def handle(self, request: dict[str, Any]) -> None:
        reports = build_reports(request)
        is_release = request.get("command") == "release_all"
        if is_release:
            self._begin_emergency()
            try:
                with self.write_lock:
                    self.writer(
                        self.hid_path,
                        reports,
                        self.delay_seconds,
                        cancel_event=None,
                    )
            finally:
                self._end_emergency()
            return

        with self.state_lock:
            if self.stopped.is_set():
                raise RuntimeError("服务正在停止")
            request_epoch = self.cancel_epoch
            if self.emergency_pending:
                raise RuntimeError("操作已取消")
        with self.write_lock:
            with self.state_lock:
                if self.stopped.is_set():
                    raise RuntimeError("服务正在停止")
                if request_epoch != self.cancel_epoch or self.emergency_pending:
                    raise RuntimeError("操作已取消")
                self.cancelled.clear()
            self.writer(
                self.hid_path,
                reports,
                self.delay_seconds,
                cancel_event=self.cancelled,
            )

    def shutdown(self) -> None:
        self.stopped.set()
        self._begin_emergency()
        try:
            with self.write_lock:
                try:
                    self.writer(
                        self.hid_path,
                        [RELEASE_REPORT],
                        0,
                        cancel_event=None,
                    )
                except OSError as error:
                    if error.errno in {errno.ENODEV, errno.ESHUTDOWN}:
                        logging.warning(
                            "final release skipped: USB host disconnected: %s", error
                        )
                    else:
                        raise
        finally:
            self._end_emergency()


def _read_request(connection: socket.socket) -> dict[str, Any]:
    data = bytearray()
    while b"\n" not in data:
        try:
            chunk = connection.recv(4096)
        except socket.timeout as error:
            raise ValueError("请求超时") from error
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > MAX_REQUEST_BYTES:
            raise ValueError("请求过长")
    line = bytes(data).split(b"\n", 1)[0]
    request = json.loads(line.decode("utf-8"))
    if not isinstance(request, dict):
        raise ValueError("请求必须是 JSON 对象")
    return request


def _send_response(connection: socket.socket, response: dict[str, Any]) -> None:
    payload = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
    try:
        connection.sendall(payload.encode("utf-8") + b"\n")
    except (BrokenPipeError, ConnectionResetError) as error:
        logging.warning("client disconnected before response: %s", error)


def _handle_connection(
    connection: socket.socket, dispatcher: KeyboardDispatcher
) -> None:
    with connection:
        connection.settimeout(REQUEST_TIMEOUT_SECONDS)
        try:
            request = _read_request(connection)
            dispatcher.handle(request)
            response = {"ok": True}
        except (ValueError, OSError, RuntimeError, json.JSONDecodeError) as error:
            logging.warning("request failed: %s", error)
            response = {"ok": False, "error": str(error)}
        _send_response(connection, response)


def serve(socket_path: str, hid_path: str, socket_group: str, delay_seconds: float) -> None:
    import grp

    if not os.path.exists(hid_path):
        raise RuntimeError(f"HID 设备不存在: {hid_path}")
    if os.path.exists(socket_path):
        mode = os.stat(socket_path).st_mode
        if not stat.S_ISSOCK(mode):
            raise RuntimeError(f"Socket 路径已被普通文件占用: {socket_path}")
        os.unlink(socket_path)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(socket_path)
    group_id = grp.getgrnam(socket_group).gr_gid
    os.chown(socket_path, 0, group_id)
    os.chmod(socket_path, 0o660)
    server.listen(8)
    logging.info("listening on %s", socket_path)
    previous_sigterm = signal.signal(signal.SIGTERM, _request_stop)
    previous_sigint = signal.signal(signal.SIGINT, _request_stop)
    dispatcher = KeyboardDispatcher(hid_path, delay_seconds)

    try:
        while True:
            connection, _ = server.accept()
            threading.Thread(
                target=_handle_connection,
                args=(connection, dispatcher),
                daemon=True,
            ).start()
    except StopRequested:
        logging.info("stop requested")
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            dispatcher.shutdown()
        finally:
            server.close()
            if os.path.exists(socket_path):
                os.unlink(socket_path)
            signal.signal(signal.SIGTERM, previous_sigterm)
            signal.signal(signal.SIGINT, previous_sigint)


def main() -> int:
    parser = argparse.ArgumentParser(description="Zero USB HID keyboard service")
    parser.add_argument("--socket", default="/run/zero-kbd.sock")
    parser.add_argument("--hid", default="/dev/hidg0")
    parser.add_argument("--group", default="wuxiu")
    parser.add_argument("--delay-ms", type=int, default=20)
    args = parser.parse_args()
    if args.delay_ms < 0 or args.delay_ms > 1000:
        parser.error("--delay-ms 必须在 0..1000")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    serve(args.socket, args.hid, args.group, args.delay_ms / 1000)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
