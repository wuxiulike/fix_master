from __future__ import annotations

import re
import json
import os
import socket
import sqlite3
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any


class ExecutionError(RuntimeError):
    pass


Runner = Callable[..., subprocess.CompletedProcess[str]]
PENDING_PLAN_PATH = Path("/run/zero-kvm/pending-plan.json")
LOCAL_APPROVAL_PATH = Path("/run/zero-kvm/local-approval.json")
CONSUMED_APPROVAL_PATH = Path("/run/zero-kvm/consumed-local-approval.json")
PEER_STATUS_PATH = Path("/run/zero-kvm/peer-status.json")
LOCAL_RECORD_LIMIT = 4096
LOCAL_SYNC_LOCK = threading.Lock()
MOUSE_KINDS = frozenset({"mouse_move", "mouse_click", "mouse_scroll"})
RELATIVE_MOUSE_PROFILES = frozenset(
    {"runtime", "net_driver", "net_windows", "net_linux"}
)
PROFILE_KINDS = frozenset(
    {
        "select_windows_iso",
        "select_ubuntu_iso",
        "activate_runtime",
        "select_network_driver",
        "activate_windows_network",
        "activate_linux_network",
        "activate_safe_keyboard",
    }
)


class ExecutedPlanStore:
    RETENTION_SECONDS = 30 * 24 * 60 * 60

    def __init__(self, path: Path, now: Callable[[], int] | None = None):
        self.path = path
        self.now = now or (lambda: int(time.time()))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS executed_plan (
                  plan_id TEXT PRIMARY KEY,
                  executed_at INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS control_state (
                  singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                  stopped_at INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO control_state(singleton, stopped_at)
                VALUES (1, 0)
                """
            )
            connection.commit()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def was_used(self, plan_id: str) -> bool:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT 1 FROM executed_plan WHERE plan_id = ?", (plan_id,)
            ).fetchone()
        return row is not None

    def claim(self, plan_id: str, executed_at: int | None = None) -> None:
        timestamp = self.now() if executed_at is None else executed_at
        try:
            with closing(self._connect()) as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    "INSERT INTO executed_plan(plan_id, executed_at) VALUES (?, ?)",
                    (plan_id, timestamp),
                )
                connection.commit()
        except sqlite3.IntegrityError:
            raise ExecutionError("计划已执行") from None

    def cleanup(self) -> None:
        cutoff = self.now() - self.RETENTION_SECONDS
        with closing(self._connect()) as connection:
            connection.execute(
                "DELETE FROM executed_plan WHERE executed_at < ?", (cutoff,)
            )
            connection.commit()

    def stopped_at(self) -> int:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT stopped_at FROM control_state WHERE singleton = 1"
            ).fetchone()
        if row is None:
            raise ExecutionError("停止状态缺失")
        return int(row[0])

    def mark_stopped(self, stopped_at: int) -> None:
        if not isinstance(stopped_at, int) or isinstance(stopped_at, bool):
            raise ExecutionError("停止时间无效")
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                UPDATE control_state
                SET stopped_at = MAX(stopped_at, ?)
                WHERE singleton = 1
                """,
                (stopped_at,),
            )
            connection.commit()


class Executor:
    MAX_PLAN_ACTION_SECONDS = 110

    def __init__(
        self,
        run: Runner = subprocess.run,
        generation: Callable[[], int] | None = None,
        was_used: Callable[[str], bool] | None = None,
        mark_used: Callable[[str], None] | None = None,
        now: Callable[[], int] | None = None,
        stopped_at: Callable[[], int] | None = None,
        mark_stopped: Callable[[int], None] | None = None,
        profile_status: Callable[[], dict[str, object]] | None = None,
        switching_path: Path = Path("/run/zero-kvm/switching"),
    ):
        self.run = run
        self.generation = generation or (lambda: 1)
        self.was_used = was_used or (lambda _: False)
        self.mark_used = mark_used or (lambda _: None)
        self.now = now or (lambda: int(time.time()))
        self.stopped_at = stopped_at or (lambda: 0)
        self.mark_stopped = mark_stopped or (lambda _: None)
        self.profile_status = profile_status or read_status
        self.switching_path = switching_path
        self.cancelled = threading.Event()
        self.cancel_lock = threading.Lock()
        self.execution_lock = threading.Lock()

    def cancel(self) -> None:
        with self.cancel_lock:
            self.cancelled.set()
            self.mark_stopped(self.now())

    @staticmethod
    def _integer(value: object, minimum: int, maximum: int) -> bool:
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and minimum <= value <= maximum
        )

    def _command(self, action: dict[str, object]) -> tuple[list[str], int]:
        kind = action.get("kind")
        fields = {
            "press": {"kind", "keys"},
            "combo": {"kind", "keys"},
            "type": {"kind", "text"},
            "mouse_move": {"kind", "mode", "x", "y"},
            "mouse_click": {"kind", "button"},
            "mouse_scroll": {"kind", "amount"},
            "select_windows_iso": {"kind"},
            "select_ubuntu_iso": {"kind"},
            "activate_runtime": {"kind"},
            "select_network_driver": {"kind"},
            "activate_windows_network": {"kind"},
            "activate_linux_network": {"kind"},
            "activate_safe_keyboard": {"kind"},
            "release_all": {"kind"},
        }
        if kind not in fields:
            raise ExecutionError(f"未知动作: {kind!r}")
        extra = set(action) - fields[kind]
        if extra:
            raise ExecutionError(f"不允许的动作字段: {sorted(extra)}")

        if kind == "press":
            keys = action.get("keys")
            if (
                not isinstance(keys, list)
                or len(keys) != 1
                or not isinstance(keys[0], str)
                or len(keys[0]) > 24
            ):
                raise ExecutionError("press 参数无效")
            return ["/usr/local/bin/kbdctl", "press", keys[0]], 10

        if kind == "combo":
            keys = action.get("keys")
            if (
                not isinstance(keys, list)
                or not 1 <= len(keys) <= 6
                or not all(isinstance(key, str) and len(key) <= 24 for key in keys)
            ):
                raise ExecutionError("combo 参数无效")
            return ["/usr/local/bin/kbdctl", "combo", *keys], 10

        if kind == "type":
            text = action.get("text")
            if not isinstance(text, str) or len(text) > 1024:
                raise ExecutionError("type 参数无效")
            return ["/usr/local/bin/kbdctl", "type", text], 100

        if kind == "mouse_move":
            mode = action.get("mode")
            x = action.get("x")
            y = action.get("y")
            if (
                mode not in {"relative", "absolute"}
                or not self._integer(x, -32767, 32767)
                or not self._integer(y, -32767, 32767)
            ):
                raise ExecutionError("mouse_move 参数无效")
            return ["/usr/local/bin/mousectl", "move", str(mode), str(x), str(y)], 10

        if kind == "mouse_click":
            button = action.get("button")
            if button not in {"left", "right", "middle"}:
                raise ExecutionError("mouse_click 参数无效")
            return ["/usr/local/bin/mousectl", "click", str(button)], 10

        if kind == "mouse_scroll":
            amount = action.get("amount")
            if not self._integer(amount, -127, 127):
                raise ExecutionError("mouse_scroll 参数无效")
            return ["/usr/local/bin/mousectl", "scroll", str(amount)], 10

        profiles = {
            "select_windows_iso": ["/usr/local/bin/profilectl", "boot-windows"],
            "select_ubuntu_iso": ["/usr/local/bin/profilectl", "boot-ubuntu"],
            "activate_runtime": ["/usr/local/bin/profilectl", "runtime"],
            "select_network_driver": ["/usr/local/bin/profilectl", "net-driver"],
            "activate_windows_network": [
                "/usr/local/bin/profilectl",
                "net-windows",
            ],
            "activate_linux_network": ["/usr/local/bin/profilectl", "net-linux"],
            "activate_safe_keyboard": ["/usr/local/bin/profilectl", "safe"],
        }
        if kind in profiles:
            return profiles[kind], 80

        return ["/usr/local/sbin/kvm-release-all"], 10

    def validate_capabilities(self, actions: list[dict[str, object]]) -> None:
        if self.switching_path.exists():
            raise ExecutionError("USB Profile 正在切换")
        profile = self.profile_status().get("profile")
        if any(action.get("kind") in MOUSE_KINDS for action in actions):
            if profile not in RELATIVE_MOUSE_PROFILES:
                raise ExecutionError("当前 USB Profile 不支持鼠标")
        if any(
            action.get("kind") == "mouse_move"
            and action.get("mode") == "absolute"
            for action in actions
        ) and profile != "runtime":
            raise ExecutionError("当前 USB Profile 不支持绝对鼠标")
        if (
            any(action.get("kind") in PROFILE_KINDS for action in actions)
            and len(actions) != 1
        ):
            raise ExecutionError("Profile 切换必须单独执行")

    def _release_all(self) -> None:
        try:
            self.run(
                ["/usr/local/sbin/kvm-release-all"],
                timeout=10,
                capture_output=True,
                text=True,
                check=False,
            )
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass

    def _ensure_not_cancelled(self) -> None:
        if self.cancelled.is_set():
            raise ExecutionError("计划已取消")

    def execute(self, plan: dict[str, object]) -> None:
        plan_fields = {
            "version",
            "plan_id",
            "created_at",
            "expires_at",
            "media_sha256",
            "state_generation",
            "actions",
        }
        if set(plan) != plan_fields or plan.get("version") != 1:
            raise ExecutionError("计划版本或字段无效")

        plan_id = plan.get("plan_id")
        if not isinstance(plan_id, str) or re.fullmatch(r"[0-9]{4}", plan_id) is None:
            raise ExecutionError("plan_id 无效")

        created_at = plan.get("created_at")
        expires_at = plan.get("expires_at")
        if not self._integer(created_at, 0, 2**63 - 1) or not self._integer(
            expires_at, 0, 2**63 - 1
        ):
            raise ExecutionError("计划时间无效")

        media_sha256 = plan.get("media_sha256")
        if (
            not isinstance(media_sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", media_sha256) is None
        ):
            raise ExecutionError("media_sha256 无效")

        state_generation = plan.get("state_generation")
        if not self._integer(state_generation, 1, 2**63 - 1):
            raise ExecutionError("state_generation 无效")

        actions = plan.get("actions")
        if not isinstance(actions, list) or not 1 <= len(actions) <= 32:
            raise ExecutionError("actions 无效")
        if not all(isinstance(action, dict) for action in actions):
            raise ExecutionError("动作必须是对象")
        commands = [self._command(action) for action in actions]
        self.validate_capabilities(actions)
        if sum(timeout for _argv, timeout in commands) > self.MAX_PLAN_ACTION_SECONDS:
            raise ExecutionError("计划执行预算超过 110 秒")

        if not self.execution_lock.acquire(blocking=False):
            raise ExecutionError("已有计划执行中")
        try:
            with self.cancel_lock:
                if created_at <= self.stopped_at():
                    raise ExecutionError("计划早于最近停止时间")
                self.cancelled.clear()

            if self.was_used(plan_id):
                raise ExecutionError("计划已执行")
            if expires_at <= self.now():
                raise ExecutionError("计划已过期")
            if state_generation != self.generation():
                raise ExecutionError("设备状态已变化")

            self.mark_used(plan_id)
            try:
                for argv, timeout in commands:
                    self._ensure_not_cancelled()
                    try:
                        result = self.run(
                            argv,
                            timeout=timeout,
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                    except subprocess.TimeoutExpired:
                        raise ExecutionError("动作执行超时") from None
                    except (OSError, ValueError) as error:
                        raise ExecutionError(str(error)) from error
                    if result.returncode != 0:
                        raise ExecutionError(
                            result.stderr.strip() or "动作执行失败"
                        )
                    self._ensure_not_cancelled()
            except ExecutionError:
                self._release_all()
                raise
        finally:
            self.execution_lock.release()


def _atomic_json(path: Path, value: dict[str, object]) -> None:
    payload = (
        json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        + b"\n"
    )
    if len(payload) > LOCAL_RECORD_LIMIT:
        raise ValueError("本地同步记录过大")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb", closefd=False) as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.close(descriptor)
        descriptor = -1
        os.replace(temporary_path, path)
        os.chmod(path, 0o600)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temporary_path.unlink(missing_ok=True)


def _read_local_record(path: Path) -> tuple[dict[str, object], os.stat_result]:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > LOCAL_RECORD_LIMIT:
        raise ValueError("本地同步记录无效")
    raw = path.read_bytes()
    if len(raw) > LOCAL_RECORD_LIMIT:
        raise ValueError("本地同步记录无效")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("本地同步记录无效")
    return value, info


def _announce_plan_unlocked(
    summary: object,
    *,
    pending_path: Path = PENDING_PLAN_PATH,
    approval_path: Path = LOCAL_APPROVAL_PATH,
    now: Callable[[], int] | None = None,
) -> dict[str, object]:
    current = int(time.time()) if now is None else now()
    if not isinstance(summary, dict) or set(summary) != {
        "plan_id",
        "expires_at",
        "goal",
        "risk",
    }:
        raise ValueError("计划摘要字段无效")
    plan_id = summary["plan_id"]
    expires_at = summary["expires_at"]
    goal = summary["goal"]
    risk = summary["risk"]
    if not isinstance(plan_id, str) or re.fullmatch(r"[0-9]{4}", plan_id) is None:
        raise ValueError("plan_id 无效")
    if (
        not isinstance(expires_at, int)
        or isinstance(expires_at, bool)
        or expires_at <= current
    ):
        raise ValueError("计划已过期")
    if (
        not isinstance(goal, str)
        or not goal.strip()
        or len(goal) > 160
        or "\n" in goal
        or "\r" in goal
    ):
        raise ValueError("计划目标无效")
    if not isinstance(risk, str) or risk not in {"low", "medium", "high"}:
        raise ValueError("计划风险无效")
    normalized = {
        "plan_id": plan_id,
        "expires_at": expires_at,
        "goal": goal,
        "risk": risk,
    }
    approval_path.unlink(missing_ok=True)
    _atomic_json(pending_path, normalized)
    return normalized


def announce_plan(
    summary: object,
    *,
    pending_path: Path = PENDING_PLAN_PATH,
    approval_path: Path = LOCAL_APPROVAL_PATH,
    now: Callable[[], int] | None = None,
) -> dict[str, object]:
    with LOCAL_SYNC_LOCK:
        return _announce_plan_unlocked(
            summary,
            pending_path=pending_path,
            approval_path=approval_path,
            now=now,
        )


def _unlink_same_file(path: Path, expected: os.stat_result) -> None:
    try:
        current = path.lstat()
    except FileNotFoundError:
        return
    if (current.st_dev, current.st_ino) == (expected.st_dev, expected.st_ino):
        path.unlink()


def _consume_local_approval_unlocked(
    approval_path: Path = LOCAL_APPROVAL_PATH,
    consumed_path: Path = CONSUMED_APPROVAL_PATH,
    pending_path: Path = PENDING_PLAN_PATH,
) -> dict[str, object] | None:
    try:
        approval, _approval_info = _read_local_record(approval_path)
    except FileNotFoundError:
        return None
    if set(approval) != {"plan_id", "approved_at"}:
        raise ValueError("本地批准字段无效")
    plan_id = approval["plan_id"]
    approved_at = approval["approved_at"]
    if not isinstance(plan_id, str) or re.fullmatch(r"[0-9]{4}", plan_id) is None:
        raise ValueError("本地批准 plan_id 无效")
    if (
        not isinstance(approved_at, int)
        or isinstance(approved_at, bool)
        or approved_at < 0
    ):
        raise ValueError("本地批准时间无效")
    os.replace(approval_path, consumed_path)
    try:
        pending, pending_info = _read_local_record(pending_path)
    except FileNotFoundError:
        return None
    if pending.get("plan_id") != plan_id:
        return None
    _unlink_same_file(pending_path, pending_info)
    return {"plan_id": plan_id, "approved_at": approved_at}


def consume_local_approval(
    approval_path: Path = LOCAL_APPROVAL_PATH,
    consumed_path: Path = CONSUMED_APPROVAL_PATH,
    pending_path: Path = PENDING_PLAN_PATH,
) -> dict[str, object] | None:
    with LOCAL_SYNC_LOCK:
        return _consume_local_approval_unlocked(
            approval_path,
            consumed_path,
            pending_path,
        )


def update_peer_status(
    pi3: object,
    hermes: object,
    internet: object,
    timestamp: object,
    path: Path = PEER_STATUS_PATH,
) -> dict[str, object]:
    if not all(isinstance(value, bool) for value in (pi3, hermes, internet)):
        raise ValueError("peer 状态必须是布尔值")
    if not isinstance(timestamp, int) or isinstance(timestamp, bool) or timestamp < 0:
        raise ValueError("peer 时间戳无效")
    value = {
        "pi3": pi3,
        "hermes": hermes,
        "internet": internet,
        "timestamp": timestamp,
    }
    with LOCAL_SYNC_LOCK:
        try:
            current, _info = _read_local_record(path)
        except FileNotFoundError:
            current = None
        if current is not None:
            if set(current) != {"pi3", "hermes", "internet", "timestamp"}:
                raise ValueError("peer 状态文件无效")
            current_timestamp = current["timestamp"]
            if (
                not isinstance(current_timestamp, int)
                or isinstance(current_timestamp, bool)
                or current_timestamp < 0
            ):
                raise ValueError("peer 状态文件时间无效")
            if current_timestamp > timestamp:
                return current
        _atomic_json(path, value)
        return value


def read_status(path: Path = Path("/run/zero-kvm/status.json")) -> dict[str, object]:
    status = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(status, dict):
        raise ExecutionError("设备状态无效")
    return status


def _fixed_run(run: Runner, argv: list[str], timeout: int) -> str | None:
    try:
        result = run(
            argv,
            timeout=timeout,
            capture_output=True,
            text=True,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return f"{argv[-1]} 超时"
    except OSError as error:
        return str(error)
    if result.returncode == 0:
        return None
    return result.stderr.strip() or f"{argv[-1]} 失败"


def dispatch(
    executor: Executor,
    request: dict[str, Any],
    status_reader: Callable[[], dict[str, object]] = read_status,
    run: Runner = subprocess.run,
    now: Callable[[], int] | None = None,
    pending_plan_path: Path = PENDING_PLAN_PATH,
    local_approval_path: Path = LOCAL_APPROVAL_PATH,
    consumed_approval_path: Path = CONSUMED_APPROVAL_PATH,
    peer_status_path: Path = PEER_STATUS_PATH,
) -> dict[str, object]:
    operation = request.get("operation")
    fields = {
        "execute": {"operation", "plan"},
        "emergency_release": {"operation"},
        "status": {"operation"},
        "announce": {"operation", "summary"},
        "poll_local_approval": {"operation"},
        "update_peer_status": {
            "operation",
            "pi3",
            "hermes",
            "internet",
            "timestamp",
        },
    }
    if operation not in fields:
        raise ValueError(f"未知 operation: {operation!r}")
    if set(request) != fields[operation]:
        raise ValueError("请求字段无效")

    if operation == "status":
        return status_reader()

    if operation == "announce":
        summary = announce_plan(
            request["summary"],
            pending_path=pending_plan_path,
            approval_path=local_approval_path,
            now=now,
        )
        return {"announced": summary}

    if operation == "poll_local_approval":
        approval = consume_local_approval(
            local_approval_path,
            consumed_approval_path,
            pending_plan_path,
        )
        return {"approval": approval}

    if operation == "update_peer_status":
        updated = update_peer_status(
            request["pi3"],
            request["hermes"],
            request["internet"],
            request["timestamp"],
            peer_status_path,
        )
        return {
            "updated": updated["timestamp"] == request["timestamp"],
            "status": updated,
        }

    if operation == "execute":
        plan = request.get("plan")
        if not isinstance(plan, dict):
            raise ValueError("plan 必须是对象")
        executor.execute(plan)
        return {"executed": True, "plan_id": str(plan["plan_id"])}

    errors = []
    try:
        executor.cancel()
    except (ExecutionError, OSError, sqlite3.Error) as error:
        errors.append(str(error))
    for argv, timeout in (
        (["/usr/local/sbin/kvm-release-all"], 10),
        (["/usr/local/bin/profilectl", "safe"], 80),
    ):
        error = _fixed_run(run, argv, timeout)
        if error:
            errors.append(error)
    pending_plan_path.unlink(missing_ok=True)
    local_approval_path.unlink(missing_ok=True)
    if errors:
        raise ExecutionError("; ".join(errors))
    return {"released": True, "profile": "safe"}


def handle_line(
    raw: bytes,
    executor: Executor,
    status_reader: Callable[[], dict[str, object]] = read_status,
    run: Runner = subprocess.run,
) -> bytes:
    try:
        if not raw.endswith(b"\n") or len(raw) > 65536:
            raise ValueError("请求必须是单行且不超过 64 KiB")
        request = json.loads(raw)
        if not isinstance(request, dict):
            raise ValueError("请求必须是 JSON 对象")
        response = {
            "ok": True,
            "result": dispatch(executor, request, status_reader=status_reader, run=run),
        }
    except (
        ExecutionError,
        ValueError,
        json.JSONDecodeError,
        OSError,
        sqlite3.Error,
    ) as error:
        response = {"ok": False, "error": str(error)}
    return (
        json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        + b"\n"
    )


SocketIdentity = tuple[int, int]


def _remove_stale_socket(socket_path: Path) -> None:
    try:
        info = socket_path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(info.st_mode):
        raise FileExistsError(f"套接字路径已存在且不是 Unix 套接字: {socket_path}")

    identity = (info.st_dev, info.st_ino)
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(5)
    try:
        try:
            probe.connect(str(socket_path))
        except ConnectionRefusedError:
            pass
        except FileNotFoundError:
            return
        except OSError as error:
            raise FileExistsError(f"无法确认 Unix 套接字是否陈旧: {socket_path}") from error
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


def _handle_connection(connection: socket.socket, executor: Executor) -> None:
    with connection:
        connection.settimeout(5)
        try:
            raw = connection.makefile("rb").readline(65537)
            response = handle_line(raw, executor)
            connection.sendall(response)
        except (BrokenPipeError, ConnectionError, socket.timeout):
            return


def serve(
    socket_path: Path,
    executor: Executor,
    socket_group: str = "zero-kvm-remote",
) -> None:
    import grp

    _remove_stale_socket(socket_path)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    bound_identity: SocketIdentity | None = None
    try:
        server.bind(str(socket_path))
        bound_stat = socket_path.lstat()
        if not stat.S_ISSOCK(bound_stat.st_mode):
            raise RuntimeError(f"绑定路径不是 Unix 套接字: {socket_path}")
        bound_identity = (bound_stat.st_dev, bound_stat.st_ino)
        os.chown(socket_path, -1, grp.getgrnam(socket_group).gr_gid)
        os.chmod(socket_path, 0o660)
        server.listen(8)
        while True:
            connection, _ = server.accept()
            threading.Thread(
                target=_handle_connection,
                args=(connection, executor),
                daemon=True,
            ).start()
    finally:
        server.close()
        _remove_server_socket(socket_path, bound_identity)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    if not args.serve:
        parser.error("必须指定 --serve")

    store = ExecutedPlanStore(Path("/var/lib/zero-kvm/executed.sqlite3"))
    store.cleanup()
    status_reader = read_status
    executor = Executor(
        generation=lambda: int(status_reader().get("generation", -1)),
        was_used=store.was_used,
        mark_used=store.claim,
        stopped_at=store.stopped_at,
        mark_stopped=store.mark_stopped,
        profile_status=status_reader,
    )
    serve(Path("/run/zero-kvm-executor/executor.sock"), executor)


if __name__ == "__main__":
    main()
