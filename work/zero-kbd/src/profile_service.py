#!/usr/bin/python3
from __future__ import annotations

import json
import hashlib
import logging
import os
import signal
import socket
import stat
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from profile import load_manifest, next_generation, parse_request

GADGET_COMMAND = "/usr/local/sbin/zero-kvm-gadget"
SYSTEMCTL_COMMAND = "/usr/bin/systemctl"
NETWORK_SERVICE = "zero-kvm-network.service"
MOUSE_SERVICE = "zero-mouse.service"
MOUSE_PROFILES = frozenset({"runtime", "net_driver", "net_windows", "net_linux"})
NETWORK_PROFILES = frozenset({"net_windows", "net_linux"})
MAX_REQUEST_BYTES = 65536
REQUEST_TIMEOUT_SECONDS = 2.0


class StopRequested(Exception):
    pass


class ProfileSwitchError(RuntimeError):
    pass


def _request_stop(_signum: int, _frame: Any) -> None:
    raise StopRequested


def load_config(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("配置必须是 JSON 对象")
    required = {"images", "sha256_file", "status_file", "switching_file"}
    optional = {"windows_media_type"}
    if not required <= set(data) or set(data) - required - optional:
        raise ValueError(f"配置字段必须包含: {sorted(required)}；可选: {sorted(optional)}")
    if data.get("windows_media_type", "cdrom") not in ("cdrom", "disk"):
        raise ValueError("windows_media_type 必须为 cdrom 或 disk")
    images = data["images"]
    image_profiles = {"boot_windows", "boot_ubuntu", "net_driver"}
    if not isinstance(images, dict) or set(images) != image_profiles:
        raise ValueError(f"镜像字段必须为: {sorted(image_profiles)}")
    paths = {**images, **{name: data[name] for name in required - {"images"}}}
    for name, value in paths.items():
        if not isinstance(value, str) or not PurePosixPath(value).is_absolute():
            raise ValueError(f"配置字段 {name} 必须是绝对路径")
    return data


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
    if not line:
        raise ValueError("请求为空")
    request = json.loads(line.decode("utf-8"))
    if not isinstance(request, dict):
        raise ValueError("请求必须是 JSON 对象")
    return request


def _send_response(connection: socket.socket, response: dict[str, Any]) -> None:
    payload = json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    connection.sendall(payload)


def atomic_write_status(path: Path, state: dict[str, Any]) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(state, stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        if hasattr(os, "O_DIRECTORY"):
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _default_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _identity_from_stat(details: os.stat_result) -> tuple[int, int, int, int, int]:
    mtime_ns = details.st_mtime_ns
    ctime_ns = details.st_ctime_ns
    if os.name == "nt":
        mtime_ns //= 10_000_000
        ctime_ns //= 10_000_000
    return (details.st_dev, details.st_ino, details.st_size, mtime_ns, ctime_ns)


def _file_identity(path: Path) -> tuple[int, int, int, int, int]:
    return _identity_from_stat(path.stat())


def _verify_open_iso(path: Path, expected: str) -> tuple[str, tuple[int, int, int, int, int]]:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        before = _identity_from_stat(os.fstat(stream.fileno()))
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        after = _identity_from_stat(os.fstat(stream.fileno()))
    if after != before:
        raise ValueError(f"ISO 校验期间已变更: {path.name}")
    actual = digest.hexdigest()
    if actual != expected:
        raise ValueError(f"ISO SHA-256 不匹配: {path.name}")
    return actual, after


class IsoVerificationCache:
    PROFILES = ("boot_windows", "boot_ubuntu", "net_driver")

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._results: dict[str, tuple[str, tuple[int, int, int, int, int]] | str | None] = {
            profile: None for profile in self.PROFILES
        }
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self.verify_all, name="zero-kvm-iso-verifier", daemon=True)
        self._thread.start()

    def _image(self, profile: str) -> Path:
        return Path(str(self.config["images"][profile]))

    def verify_all(self) -> None:
        try:
            manifest = load_manifest(Path(str(self.config["sha256_file"])))
        except (OSError, ValueError) as error:
            with self._lock:
                for profile in self.PROFILES:
                    self._results[profile] = str(error)
            return
        for profile in self.PROFILES:
            image = self._image(profile)
            try:
                expected = manifest.get(image.name)
                if expected is None:
                    raise ValueError(f"ISO 缺少 SHA-256: {image.name}")
                result: tuple[str, tuple[int, int, int, int, int]] | str = _verify_open_iso(image, expected)
            except (OSError, ValueError) as error:
                result = str(error)
            with self._lock:
                self._results[profile] = result

    def digest_for(self, profile: str) -> str:
        if profile not in self.PROFILES:
            raise ValueError(f"未知 ISO profile: {profile}")
        with self._lock:
            result = self._results[profile]
        if result is None:
            raise ValueError(f"ISO 后台校验尚未完成: {profile}")
        if isinstance(result, str):
            raise ValueError(result)
        digest, verified_identity = result
        image = self._image(profile)
        try:
            manifest = load_manifest(Path(str(self.config["sha256_file"])))
            current_identity = _file_identity(image)
        except (OSError, ValueError) as error:
            raise ValueError(str(error)) from error
        if manifest.get(image.name) != digest:
            raise ValueError(f"ISO SHA-256 清单已变更: {image.name}")
        if current_identity != verified_identity:
            raise ValueError(f"ISO 在校验后已变更: {image.name}")
        return digest


class ProfileManager:
    def __init__(
        self,
        config: dict[str, Any],
        run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        now: Callable[[], str] = _default_now,
        write_status: Callable[[Path, dict[str, Any]], None] = atomic_write_status,
        iso_verifier: IsoVerificationCache | None = None,
    ) -> None:
        self.config = config
        self.run = run
        self.now = now
        self.write_status = write_status
        self.iso_verifier = iso_verifier
        self.status_path = Path(str(config["status_file"]))
        self._initialize_switching_path()
        self.state = self._load_status()
        generation = self.state.get("generation")
        if not isinstance(generation, int) or isinstance(generation, bool) or generation < 1:
            self._write_state("safe", None)

    def _load_status(self) -> dict[str, Any]:
        default = {"profile": "safe", "target": None, "generation": 0, "usb_profile": "SAFE"}
        try:
            data = json.loads(self.status_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError, json.JSONDecodeError):
            return default
        if not isinstance(data, dict):
            return default
        profile = data.get("profile")
        target = data.get("target")
        generation = data.get("generation")
        changed_at = data.get("changed_at")
        labels = {
            "safe": "SAFE",
            "boot_windows": "WIN BOOT",
            "boot_ubuntu": "UBU BOOT",
            "runtime": "RUNTIME",
            "net_driver": "NET DRIVER",
            "net_windows": "NET WIN",
            "net_linux": "NET LINUX",
            "unknown": "UNKNOWN",
        }
        if (
            profile not in labels
            or not isinstance(generation, int)
            or isinstance(generation, bool)
            or generation < 1
            or not isinstance(changed_at, str)
            or not changed_at
            or data.get("usb_profile") != labels[profile]
            or target is not None
        ):
            return default
        return data

    def status(self) -> dict[str, Any]:
        return dict(self.state)

    def _command(self, argv: list[str], timeout: float) -> None:
        try:
            completed = self.run(
                argv,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"命令超时: {argv[-1]}") from error
        except OSError as error:
            raise RuntimeError(str(error)) from error
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or f"exit {completed.returncode}").strip()
            raise RuntimeError(detail[:512])

    def _write_state(
        self,
        profile: str,
        target: str | None,
        *,
        iso_sha256: str | None = None,
        last_error: str | None = None,
        recovery_error: str | None = None,
    ) -> dict[str, Any]:
        labels = {
            "safe": "SAFE",
            "boot_windows": "WIN BOOT",
            "boot_ubuntu": "UBU BOOT",
            "runtime": "RUNTIME",
            "net_driver": "NET DRIVER",
            "net_windows": "NET WIN",
            "net_linux": "NET LINUX",
            "unknown": "UNKNOWN",
        }
        state: dict[str, Any] = {
            "profile": profile,
            "target": target,
            "generation": next_generation(self.state),
            "changed_at": self.now(),
            "usb_profile": labels[profile],
        }
        if iso_sha256 is not None:
            state["iso_sha256"] = iso_sha256
        if last_error is not None:
            state["last_error"] = last_error[:512]
        if recovery_error is not None:
            state["recovery_error"] = recovery_error[:512]
        self.write_status(self.status_path, state)
        self.state = state
        return dict(state)

    def _initialize_switching_path(self) -> None:
        self.switching_path = Path(str(self.config["switching_file"]))
        try:
            self.switching_path.unlink()
        except FileNotFoundError:
            pass

    def _set_switching(self, active: bool) -> None:
        if active:
            descriptor = os.open(self.switching_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o640)
            os.close(descriptor)
        else:
            try:
                self.switching_path.unlink()
            except FileNotFoundError:
                pass

    def _recover_safe(self, original_error: Exception) -> None:
        recovery_errors = []
        try:
            self._command([SYSTEMCTL_COMMAND, "stop", NETWORK_SERVICE], timeout=10)
        except RuntimeError as error:
            recovery_errors.append(str(error))
        try:
            self._command([SYSTEMCTL_COMMAND, "stop", MOUSE_SERVICE], timeout=10)
        except RuntimeError as error:
            recovery_errors.append(str(error))
        try:
            self._command([GADGET_COMMAND, "safe"], timeout=20)
            recovered_profile = "safe"
        except RuntimeError as error:
            recovery_errors.append(str(error))
            recovered_profile = "unknown"
        self._write_state(
            recovered_profile,
            None,
            last_error=str(original_error),
            recovery_error="; ".join(recovery_errors) if recovery_errors else None,
        )

    def apply(self, request: dict[str, Any]) -> dict[str, Any]:
        profile = parse_request(request)
        iso_sha256 = None
        self._set_switching(True)
        try:
            if profile in {"boot_windows", "boot_ubuntu", "net_driver"}:
                if self.iso_verifier is None:
                    raise ValueError("ISO 后台校验器未配置")
                iso_sha256 = self.iso_verifier.digest_for(profile)
            self._command([SYSTEMCTL_COMMAND, "stop", NETWORK_SERVICE], timeout=10)
            self._command([SYSTEMCTL_COMMAND, "stop", MOUSE_SERVICE], timeout=10)
            self._command([GADGET_COMMAND, profile], timeout=20)
            if profile in MOUSE_PROFILES:
                self._command([SYSTEMCTL_COMMAND, "start", MOUSE_SERVICE], timeout=10)
            if profile in NETWORK_PROFILES:
                self._command([SYSTEMCTL_COMMAND, "start", NETWORK_SERVICE], timeout=10)
            return self._write_state(profile, None, iso_sha256=iso_sha256)
        except (OSError, ValueError, RuntimeError) as error:
            self._recover_safe(error)
            raise ProfileSwitchError(str(error)) from error
        finally:
            self._set_switching(False)

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        if request == {"command": "status"}:
            return {"ok": True, "status": self.status()}
        try:
            state = self.apply(request)
        except (ValueError, ProfileSwitchError, OSError) as error:
            return {"ok": False, "error": str(error), "status": self.status()}
        return {"ok": True, "status": state}


def _remove_socket_if_owned(socket_path: str, bound: os.stat_result) -> None:
    try:
        current = os.stat(socket_path)
    except FileNotFoundError:
        return
    if (current.st_dev, current.st_ino) == (bound.st_dev, bound.st_ino) and stat.S_ISSOCK(current.st_mode):
        os.unlink(socket_path)


def serve(
    config_path: Path = Path("/etc/zero-kvm/config.json"),
    socket_path: str = "/run/zero-kvm/profile.sock",
    socket_group: str = "zero-kvm-admin",
) -> None:
    import grp

    config = load_config(config_path)
    iso_verifier = IsoVerificationCache(config)
    iso_verifier.start()
    manager = ProfileManager(config, iso_verifier=iso_verifier)
    group_id = grp.getgrnam(socket_group).gr_gid
    if os.path.exists(socket_path):
        mode = os.stat(socket_path).st_mode
        if not stat.S_ISSOCK(mode):
            raise RuntimeError(f"Socket 路径已被普通文件占用: {socket_path}")
        os.unlink(socket_path)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    bound = None
    previous_sigterm = None
    previous_sigint = None
    try:
        server.bind(socket_path)
        bound = os.stat(socket_path)
        os.chown(socket_path, 0, group_id)
        os.chmod(socket_path, 0o660)
        server.listen(8)
        logging.info("listening on %s", socket_path)
        previous_sigterm = signal.signal(signal.SIGTERM, _request_stop)
        previous_sigint = signal.signal(signal.SIGINT, _request_stop)
        try:
            while True:
                connection, _ = server.accept()
                with connection:
                    connection.settimeout(REQUEST_TIMEOUT_SECONDS)
                    try:
                        request = _read_request(connection)
                        response = manager.handle(request)
                    except (ValueError, OSError, RuntimeError, json.JSONDecodeError) as error:
                        logging.warning("request failed: %s", error)
                        response = {"ok": False, "error": str(error), "status": manager.status()}
                    try:
                        _send_response(connection, response)
                    except OSError as error:
                        logging.warning("response failed: %s", error)
        except StopRequested:
            logging.info("stop requested")
    finally:
        if previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)
        if previous_sigint is not None:
            signal.signal(signal.SIGINT, previous_sigint)
        server.close()
        if bound is not None:
            _remove_socket_if_owned(socket_path, bound)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    serve()


if __name__ == "__main__":
    main()
