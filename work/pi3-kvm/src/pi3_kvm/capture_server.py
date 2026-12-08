from __future__ import annotations

import argparse
import json
import os
import socket
import stat
from pathlib import Path
from typing import Any

from .capture import CaptureError, CaptureService


MAX_REQUEST_BYTES = 64 * 1024
READ_TIMEOUT_SECONDS = 5.0
SocketIdentity = tuple[int, int]


def dispatch(capture: CaptureService, request: dict[str, Any]) -> dict[str, object]:
    command = request.get("command")
    allowed = {
        "status": {"command"},
        "still": {"command"},
        "clip": {"command", "duration"},
    }
    if not isinstance(command, str) or command not in allowed:
        raise ValueError(f"未知命令: {command!r}")
    extra = set(request) - allowed[command]
    if extra:
        raise ValueError(f"不允许的字段: {sorted(extra)}")
    if command == "status":
        return capture.status()
    if command == "still":
        return capture.capture_still()
    duration = request.get("duration")
    if not isinstance(duration, int) or isinstance(duration, bool):
        raise ValueError("duration 必须是整数")
    return capture.capture_clip(duration)


def _error(code: str, message: str) -> dict[str, object]:
    return {"ok": False, "error": {"code": code, "message": message}}


def handle_request_line(
    capture: CaptureService, raw: bytes
) -> dict[str, object]:
    try:
        if not raw.endswith(b"\n") or len(raw) > MAX_REQUEST_BYTES:
            raise ValueError("请求必须是单行且不超过 64 KiB")
        request = json.loads(raw)
        if not isinstance(request, dict):
            raise ValueError("请求必须是 JSON 对象")
        return {"ok": True, "result": dispatch(capture, request)}
    except CaptureError as error:
        return _error("capture_error", str(error))
    except json.JSONDecodeError as error:
        return _error("invalid_json", str(error))
    except UnicodeDecodeError as error:
        return _error("invalid_json", str(error))
    except ValueError as error:
        return _error("invalid_request", str(error))


def handle_connection(
    connection: socket.socket,
    capture: CaptureService,
    read_timeout: float = READ_TIMEOUT_SECONDS,
) -> None:
    connection.settimeout(read_timeout)
    try:
        with connection.makefile("rb") as reader:
            raw = reader.readline(MAX_REQUEST_BYTES + 1)
        response = handle_request_line(capture, raw)
    except TimeoutError:
        response = _error("read_timeout", "读取请求超时")
    connection.sendall(
        json.dumps(response, ensure_ascii=False).encode("utf-8") + b"\n"
    )


def _remove_stale_socket(socket_path: Path) -> None:
    try:
        info = socket_path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(info.st_mode):
        raise FileExistsError(f"套接字路径已存在且不是 Unix 套接字: {socket_path}")

    identity = (info.st_dev, info.st_ino)
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(READ_TIMEOUT_SECONDS)
    try:
        try:
            probe.connect(str(socket_path))
        except ConnectionRefusedError:
            pass
        except FileNotFoundError:
            return
        except OSError as error:
            raise FileExistsError(
                f"无法确认 Unix 套接字是否陈旧: {socket_path}"
            ) from error
        else:
            raise FileExistsError(f"Unix 套接字正在使用: {socket_path}")
    finally:
        probe.close()

    try:
        current = socket_path.lstat()
    except FileNotFoundError:
        return
    if (
        not stat.S_ISSOCK(current.st_mode)
        or (current.st_dev, current.st_ino) != identity
    ):
        raise FileExistsError(f"套接字路径在检查期间发生变化: {socket_path}")
    socket_path.unlink()


def _remove_server_socket(
    socket_path: Path, expected_identity: SocketIdentity | None
) -> None:
    if expected_identity is None:
        return
    try:
        info = socket_path.lstat()
    except FileNotFoundError:
        return
    if (
        stat.S_ISSOCK(info.st_mode)
        and (info.st_dev, info.st_ino) == expected_identity
    ):
        socket_path.unlink()


def serve(socket_path: Path, capture: CaptureService) -> None:
    _remove_stale_socket(socket_path)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    bound_identity: SocketIdentity | None = None
    try:
        server.bind(str(socket_path))
        info = socket_path.lstat()
        if not stat.S_ISSOCK(info.st_mode):
            raise RuntimeError(f"绑定路径不是 Unix 套接字: {socket_path}")
        bound_identity = (info.st_dev, info.st_ino)
        os.chmod(socket_path, 0o660)
        server.listen(8)
        while True:
            connection, _ = server.accept()
            try:
                with connection:
                    handle_connection(connection, capture)
            except OSError:
                continue
    finally:
        server.close()
        _remove_server_socket(socket_path, bound_identity)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", default="/run/pi3-kvm/capture.sock")
    parser.add_argument("--root", default="/var/lib/pi3-kvm/captures")
    parser.add_argument("--device", default="/dev/video0")
    args = parser.parse_args()
    serve(Path(args.socket), CaptureService(Path(args.root), args.device))


if __name__ == "__main__":
    main()
