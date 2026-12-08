from __future__ import annotations

import argparse
import json
import logging
import os
import selectors
import socket
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .approval import ApprovalError, ApprovalStore
from .capture_server import _remove_server_socket, _remove_stale_socket
from .context_observer import ContextObserver, ContextObserverError
from .zero_client import ZeroClient, ZeroClientError


class ControllerError(RuntimeError):
    pass


PLANNER_COMMANDS = {"observe_context", "create_plan", "execute", "status", "stop"}
APPROVER_COMMANDS = {"approve", "reject", "status", "stop"}
EMERGENCY_COMMANDS = {"stop"}
COMMANDS_BY_ROLE = {
    "planner": PLANNER_COMMANDS,
    "approver": APPROVER_COMMANDS,
    "emergency": EMERGENCY_COMMANDS,
}


class Controller:
    SOURCES = {"feishu", "weixin", "local_key2", "repairctl"}
    PLAN_LIFETIME_SECONDS = 120

    def __init__(
        self,
        store: ApprovalStore,
        zero: ZeroClient,
        observer: ContextObserver | None = None,
        now: Callable[[], int] | None = None,
        id_start: Callable[[], int] | None = None,
        monotonic: Callable[[], float] | None = None,
    ):
        self.store = store
        self.zero = zero
        self.observer = observer or ContextObserver(zero)
        self.now = now or (lambda: int(time.time()))
        self.id_start = id_start or (lambda: int.from_bytes(os.urandom(2), "big") % 10000)
        self.monotonic = monotonic or time.monotonic
        self.execution_lock = threading.Lock()
        self.local_poll_lock = threading.Lock()
        self.last_local_poll = float("-inf")
        self.emergency_stopped = False

    def _require_planner_open(self) -> None:
        if self.emergency_stopped:
            raise ControllerError("急停已锁定规划入口，需重启受信控制器后恢复")

    @classmethod
    def _source(cls, source: object) -> str:
        if not isinstance(source, str) or source not in cls.SOURCES:
            raise ControllerError("审批来源无效")
        return source

    def create_plan(
        self,
        media_sha256: str,
        state_generation: int,
        actions: list[dict[str, object]],
        goal: str,
        risk: str,
    ) -> dict[str, object]:
        self._require_planner_open()
        if (
            not isinstance(goal, str)
            or not goal.strip()
            or len(goal) > 160
            or "\n" in goal
            or "\r" in goal
        ):
            raise ControllerError("计划目标无效")
        if not isinstance(risk, str) or risk not in {"low", "medium", "high"}:
            raise ControllerError("计划风险无效")
        start = self.id_start()
        if not isinstance(start, int) or isinstance(start, bool) or not 0 <= start <= 9999:
            raise ControllerError("计划编号生成器无效")
        for offset in range(10000):
            plan_id = f"{(start + offset) % 10000:04d}"
            if not self.store.exists(plan_id):
                try:
                    expires_at = self.now() + self.PLAN_LIFETIME_SECONDS
                    plan = self.store.create(
                        plan_id,
                        media_sha256,
                        state_generation,
                        actions,
                        expires_at=expires_at,
                    )
                    summary = {
                        "plan_id": plan_id,
                        "expires_at": expires_at,
                        "goal": goal,
                        "risk": risk,
                    }
                    try:
                        announced = self.zero.announce(summary)
                        if (
                            not isinstance(announced, dict)
                            or announced.get("result") != {"announced": summary}
                        ):
                            raise ZeroClientError("Zero 计划公告响应无效")
                    except ZeroClientError as error:
                        try:
                            self.store.reject(plan_id, "announce_failed")
                        except ApprovalError as reject_error:
                            raise ControllerError(
                                f"{error}; 无法关闭未公告计划: {reject_error}"
                            ) from error
                        raise ControllerError(str(error)) from error
                    return plan
                except ApprovalError:
                    if self.store.exists(plan_id):
                        continue
                    raise
        raise ControllerError("没有可用的四位计划编号")

    def observe_context(self) -> dict[str, object]:
        self._require_planner_open()
        try:
            return self.observer.observe()
        except ContextObserverError as error:
            raise ControllerError(str(error)) from error

    def approve(self, plan_id: str, source: str) -> dict[str, object]:
        return self.store.approve(plan_id, self._source(source))

    def reject(self, plan_id: str, source: str) -> dict[str, object]:
        return self.store.reject(plan_id, self._source(source))

    def execute(self, plan_id: str) -> dict[str, object]:
        self._require_planner_open()
        if not self.execution_lock.acquire(blocking=False):
            raise ControllerError("已有计划执行中")
        try:
            try:
                context = self.observer.observe()
            except ContextObserverError as error:
                raise ControllerError(str(error)) from error
            claimed = self.store.claim_for_execution(
                plan_id,
                str(context["media_sha256"]),
                int(context["state_generation"]),
            )
            protocol_fields = (
                "version",
                "plan_id",
                "created_at",
                "expires_at",
                "media_sha256",
                "state_generation",
                "actions",
            )
            plan = {field: claimed[field] for field in protocol_fields}
            try:
                response = self.zero.execute(plan)
            except ZeroClientError as error:
                result = {"error": str(error)}
                try:
                    self.zero.emergency_release()
                except ZeroClientError as release_error:
                    result["emergency_error"] = str(release_error)
                self.store.finish(plan_id, False, result)
                raise ControllerError(str(error)) from error
            return self.store.finish(plan_id, True, response)
        finally:
            self.execution_lock.release()

    def _sync_local_approval(self, expected_plan_id: str) -> None:
        with self.local_poll_lock:
            current = self.monotonic()
            if current - self.last_local_poll < 1.0:
                return
            self.last_local_poll = current
            try:
                response = self.zero.poll_local_approval()
            except ZeroClientError as error:
                logging.warning("Zero local approval poll failed: %s", error)
                return
        result = response.get("result") if isinstance(response, dict) else None
        if not isinstance(result, dict) or set(result) != {"approval"}:
            logging.warning("Zero local approval response invalid")
            return
        approval = result["approval"]
        if approval is None:
            return
        if (
            not isinstance(approval, dict)
            or set(approval) != {"plan_id", "approved_at"}
            or not isinstance(approval.get("plan_id"), str)
            or not isinstance(approval.get("approved_at"), int)
            or isinstance(approval.get("approved_at"), bool)
        ):
            logging.warning("Zero local approval record invalid")
            return
        approved_plan_id = str(approval["plan_id"])
        if approved_plan_id != expected_plan_id:
            logging.info(
                "Zero local approval belongs to plan %s, not queried plan %s",
                approved_plan_id,
                expected_plan_id,
            )
        try:
            self.store.approve(approved_plan_id, "local_key2")
        except ApprovalError as error:
            logging.warning("Zero local approval ignored: %s", error)

    def status(self, plan_id: str) -> dict[str, object]:
        plan = self.store.get(plan_id)
        if plan.get("status") == "pending":
            self._sync_local_approval(plan_id)
            plan = self.store.get(plan_id)
        result = dict(plan)
        result["state"] = result["status"]
        return result

    def stop(self) -> dict[str, object]:
        self.emergency_stopped = True
        rejected = self.store.reject_all("stop")
        error: ZeroClientError | None = None
        response: dict[str, object] | None = None
        try:
            response = self.zero.emergency_release()
        except ZeroClientError as caught:
            error = caught
        if error is not None:
            raise ControllerError(str(error)) from error
        return {"zero": response, "rejected_plans": rejected}


def dispatch(
    controller: Controller,
    request: dict[str, Any],
    role: str = "planner",
    approval_source: str | None = None,
) -> dict[str, object]:
    command = request.get("command")
    fields = {
        "observe_context": {"command"},
        "create_plan": {
            "command",
            "media_sha256",
            "state_generation",
            "actions",
            "goal",
            "risk",
        },
        "approve": {"command", "plan_id"},
        "reject": {"command", "plan_id"},
        "execute": {"command", "plan_id"},
        "status": {"command", "plan_id"},
        "stop": {"command"},
    }
    if not isinstance(command, str) or command not in fields:
        raise ValueError(f"未知 command: {command!r}")
    allowed = COMMANDS_BY_ROLE.get(role)
    if allowed is None or command not in allowed:
        raise ValueError("command 不允许从此入口调用")
    if set(request) != fields[command]:
        raise ValueError("请求字段无效")

    if command == "observe_context":
        return controller.observe_context()
    if command == "create_plan":
        return controller.create_plan(
            request["media_sha256"],
            request["state_generation"],
            request["actions"],
            request["goal"],
            request["risk"],
        )
    if command == "approve":
        if approval_source is None:
            raise ValueError("审批入口缺少固定来源")
        return controller.approve(request["plan_id"], approval_source)
    if command == "reject":
        if approval_source is None:
            raise ValueError("审批入口缺少固定来源")
        return controller.reject(request["plan_id"], approval_source)
    if command == "execute":
        return controller.execute(request["plan_id"])
    if command == "status":
        return controller.status(request["plan_id"])
    return controller.stop()


def handle_line(
    raw: bytes,
    controller: Controller,
    role: str = "planner",
    approval_source: str | None = None,
) -> bytes:
    try:
        if not raw.endswith(b"\n") or len(raw) > 65536:
            raise ValueError("请求必须是单行且不超过 64 KiB")
        request = json.loads(raw)
        if not isinstance(request, dict):
            raise ValueError("请求必须是 JSON 对象")
        response = {
            "ok": True,
            "result": dispatch(
                controller,
                request,
                role=role,
                approval_source=approval_source,
            ),
        }
    except (
        ApprovalError,
        ControllerError,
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


def _handle_connection(
    connection: socket.socket,
    controller: Controller,
    role: str,
    approval_source: str | None,
    limiter: threading.BoundedSemaphore,
) -> None:
    try:
        with connection:
            connection.settimeout(5)
            try:
                raw = connection.makefile("rb").readline(65537)
                connection.sendall(
                    handle_line(
                        raw,
                        controller,
                        role=role,
                        approval_source=approval_source,
                    )
                )
            except (BrokenPipeError, ConnectionError, socket.timeout):
                return
    finally:
        limiter.release()


def _accept_connection(
    server: socket.socket,
    controller: Controller,
    role: str,
    approval_source: str | None,
    limiter: threading.BoundedSemaphore,
    thread_factory: Callable[..., threading.Thread] = threading.Thread,
) -> bool:
    connection, _ = server.accept()
    if not limiter.acquire(blocking=False):
        connection.close()
        return False
    try:
        worker = thread_factory(
            target=_handle_connection,
            args=(connection, controller, role, approval_source, limiter),
            daemon=True,
        )
        worker.start()
    except Exception:
        connection.close()
        limiter.release()
        raise
    return True


def _connection_limiters() -> dict[str, threading.BoundedSemaphore]:
    return {
        "planner": threading.BoundedSemaphore(8),
        "approver": threading.BoundedSemaphore(8),
        "emergency": threading.BoundedSemaphore(2),
    }


def _group_id(name: str) -> int:
    import grp

    return int(grp.getgrnam(name).gr_gid)


def _bind_server(
    socket_path: Path,
    group_name: str,
    group_id: Callable[[str], int],
) -> tuple[socket.socket, tuple[int, int]]:
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    gid = group_id(group_name)
    os.chown(socket_path.parent, -1, gid)
    os.chmod(socket_path.parent, 0o750)
    _remove_stale_socket(socket_path)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(str(socket_path))
        info = socket_path.lstat()
        identity = (info.st_dev, info.st_ino)
        os.chown(socket_path, -1, gid)
        os.chmod(socket_path, 0o660)
        server.listen(8)
        server.setblocking(False)
        return server, identity
    except Exception:
        server.close()
        raise


def serve(
    planner_path: Path,
    approval_path: Path,
    emergency_path: Path,
    controller: Controller,
    group_id: Callable[[str], int] = _group_id,
) -> None:
    selector = selectors.DefaultSelector()
    bound: list[tuple[socket.socket, Path, tuple[int, int]]] = []
    limiters = _connection_limiters()
    try:
        endpoints = (
            (planner_path, "pi3-kvm-planner", "planner", None),
            (approval_path, "pi3-kvm-approver", "approver", "repairctl"),
            (emergency_path, "pi3-kvm-emergency", "emergency", None),
        )
        for path, group_name, role, source in endpoints:
            server, identity = _bind_server(path, group_name, group_id)
            bound.append((server, path, identity))
            selector.register(server, selectors.EVENT_READ, (role, source))
        while True:
            for key, _events in selector.select():
                role, source = key.data
                try:
                    _accept_connection(
                        key.fileobj,
                        controller,
                        role,
                        source,
                        limiters[role],
                    )
                except BlockingIOError:
                    continue
    finally:
        selector.close()
        for server, path, identity in bound:
            server.close()
            _remove_server_socket(path, identity)


def recover_startup(
    store: ApprovalStore,
    zero: ZeroClient,
    log: Any = logging,
) -> int:
    store.cleanup()
    rejected = store.reject_all("controller_restart")
    try:
        zero.emergency_release()
    except ZeroClientError as error:
        log.warning("Zero startup release failed: %s", error)
    return rejected


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--identity", default="/var/lib/pi3-kvm/keys/zero_executor"
    )
    args = parser.parse_args()
    store = ApprovalStore(Path("/var/lib/pi3-kvm/approval.sqlite3"))
    zero = ZeroClient(args.identity)
    controller = Controller(store, zero, ContextObserver(zero))
    recover_startup(store, zero)
    serve(
        Path("/run/pi3-kvm-controller/control.sock"),
        Path("/run/pi3-kvm-approval/approval.sock"),
        Path("/run/pi3-kvm-emergency/stop.sock"),
        controller,
    )


if __name__ == "__main__":
    main()
