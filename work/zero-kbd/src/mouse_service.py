#!/usr/bin/python3
from __future__ import annotations

import argparse
import errno
import json
import logging
import os
import signal
import socket
import stat
import time
from dataclasses import dataclass
from typing import Any

from mouse import absolute_report, relative_report
from service import (
    REQUEST_TIMEOUT_SECONDS,
    WRITE_RETRY_ATTEMPTS,
    WRITE_RETRY_SECONDS,
    StopRequested,
    _read_request,
    _request_stop,
    _send_response,
)

RELATIVE_RELEASE = bytes(4)
ABSOLUTE_RELEASE = bytes(6)


@dataclass
class MouseState:
    absolute_release: bytes = ABSOLUTE_RELEASE


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def build_reports(
    request: dict[str, Any],
    state: MouseState | None = None,
) -> tuple[str, list[bytes]]:
    state = state or MouseState()
    command = request.get("command")
    fields = {
        "move": {"command", "mode", "x", "y"},
        "click": {"command", "button"},
        "scroll": {"command", "amount"},
        "release_all": {"command"},
    }
    if not isinstance(command, str) or command not in fields:
        raise ValueError(f"未知命令: {command!r}")
    extra = set(request) - fields[command]
    if extra:
        raise ValueError(f"不允许的字段: {sorted(extra)}")
    if command == "release_all":
        return "both", [RELATIVE_RELEASE, state.absolute_release]
    if command == "click":
        button = request.get("button")
        if not isinstance(button, str) or button not in {"left", "right", "middle"}:
            raise ValueError("button 无效")
        return "relative", [relative_report([button], 0, 0), RELATIVE_RELEASE]
    if command == "scroll":
        amount = request.get("amount")
        if not _is_int(amount):
            raise ValueError("amount 必须是整数")
        return "relative", [relative_report([], 0, 0, amount), RELATIVE_RELEASE]
    mode = request.get("mode")
    x, y = request.get("x"), request.get("y")
    if not isinstance(mode, str) or mode not in {"relative", "absolute"} or not _is_int(x) or not _is_int(y):
        raise ValueError("move 需要有效 mode、x 和 y")
    if mode == "relative":
        return mode, [relative_report([], x, y), RELATIVE_RELEASE]
    report = absolute_report([], x, y)
    return mode, [report, report]


def update_state_after_write(state: MouseState, target: str, reports: list[bytes]) -> None:
    if target == "absolute":
        state.absolute_release = reports[-1]


def _write_report(fd: int, report: bytes) -> None:
    if len(report) not in {4, 6}:
        raise ValueError("鼠标 HID 报告必须为 4 或 6 字节")
    for attempt in range(WRITE_RETRY_ATTEMPTS):
        try:
            written = os.write(fd, report)
        except BlockingIOError as error:
            if error.errno not in {errno.EAGAIN, errno.EWOULDBLOCK}:
                raise
        except InterruptedError:
            pass
        else:
            if written != len(report):
                raise OSError(f"鼠标 HID 仅写入 {written}/{len(report)} 字节")
            return
        if attempt + 1 < WRITE_RETRY_ATTEMPTS:
            time.sleep(WRITE_RETRY_SECONDS)
    raise BlockingIOError(errno.EAGAIN, "鼠标 HID 写入重试耗尽")


def _write_path(path: str, reports: list[bytes], release: bytes) -> None:
    flags = os.O_WRONLY | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        try:
            for report in reports:
                _write_report(fd, report)
        except BaseException:
            try:
                _write_report(fd, release)
            except OSError as release_error:
                logging.error("mouse release after interrupted write failed: %s", release_error)
            raise
    finally:
        os.close(fd)


def write_target_reports(
    target: str,
    reports: list[bytes],
    relative_path: str,
    absolute_path: str | None,
) -> None:
    if target == "relative":
        _write_path(relative_path, reports, RELATIVE_RELEASE)
        return
    if target == "absolute":
        if absolute_path is None:
            raise RuntimeError("绝对鼠标接口不可用")
        if not reports or len(reports[-1]) != 6:
            raise ValueError("absolute 需要 6 字节目标报告")
        _write_path(absolute_path, reports, reports[-1])
        return
    if target == "both":
        if (
            len(reports) != 2
            or reports[0] != RELATIVE_RELEASE
            or len(reports[1]) != 6
            or reports[1][0] != 0
            or reports[1][5] != 0
        ):
            raise ValueError("both 仅接受联合释放报告")
        first_error: BaseException | None = None
        try:
            _write_path(relative_path, [RELATIVE_RELEASE], RELATIVE_RELEASE)
        except BaseException as error:
            first_error = error
        if absolute_path is not None:
            try:
                _write_path(absolute_path, [reports[1]], reports[1])
            except BaseException as error:
                if first_error is None:
                    first_error = error
        if first_error is not None:
            raise first_error
        return
    raise ValueError(f"未知写入目标: {target!r}")


def _release_on_shutdown(
    relative_path: str,
    absolute_path: str | None,
    absolute_release: bytes = ABSOLUTE_RELEASE,
) -> None:
    try:
        write_target_reports(
            "both",
            [RELATIVE_RELEASE, absolute_release],
            relative_path,
            absolute_path,
        )
    except OSError as error:
        if error.errno in {errno.ENODEV, errno.ESHUTDOWN}:
            logging.warning("final mouse release skipped: USB host disconnected: %s", error)
            return
        raise


def serve(socket_path: str, relative_path: str, absolute_path: str | None, socket_group: str) -> None:
    import grp

    if not os.path.exists(relative_path):
        raise RuntimeError(f"HID 设备不存在: {relative_path}")
    if absolute_path is not None and not os.path.exists(absolute_path):
        absolute_path = None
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
    state = MouseState()

    try:
        while True:
            connection, _ = server.accept()
            with connection:
                connection.settimeout(REQUEST_TIMEOUT_SECONDS)
                try:
                    request = _read_request(connection)
                    target, reports = build_reports(request, state)
                    write_target_reports(target, reports, relative_path, absolute_path)
                    update_state_after_write(state, target, reports)
                    response = {"ok": True}
                except (ValueError, OSError, RuntimeError, json.JSONDecodeError) as error:
                    logging.warning("request failed: %s", error)
                    response = {"ok": False, "error": str(error)}
                _send_response(connection, response)
    except StopRequested:
        logging.info("stop requested")
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            _release_on_shutdown(relative_path, absolute_path, state.absolute_release)
        finally:
            server.close()
            if os.path.exists(socket_path):
                os.unlink(socket_path)
            signal.signal(signal.SIGTERM, previous_sigterm)
            signal.signal(signal.SIGINT, previous_sigint)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Zero local USB HID mouse service")
    parser.add_argument("--socket", default="/run/zero-mouse.sock")
    parser.add_argument("--relative", default="/dev/hidg1")
    parser.add_argument("--absolute", default="/dev/hidg2")
    parser.add_argument("--group", default="wuxiu")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    serve(args.socket, args.relative, args.absolute, args.group)


if __name__ == "__main__":
    main()
