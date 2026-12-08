from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import tempfile
import threading
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from .media_prepare import image_data_url, verified_image_data_url, video_to_gif
from .plan_validator import validate_analysis
from .capture_server import _remove_server_socket, _remove_stale_socket
from .vision_client import VisionClient


class RepairLoopError(RuntimeError):
    pass


SHA256 = re.compile(r"^[0-9a-f]{64}$")
PLAN_ID = re.compile(r"^[0-9]{4}$")
MAX_RESPONSE_BYTES = 64 * 1024
LOOP_SOCKET = Path("/run/pi3-kvm-repair/repair.sock")
STATE_PATH = Path("/var/lib/pi3-kvm-repair/state.json")
PROMPT_PATH = Path("/etc/pi3-kvm/analysis-prompt.txt")


class _CommandClient:
    def __init__(self, run: Callable[..., Any] = subprocess.run) -> None:
        self.run = run

    def _request(self, argv: list[str], timeout: int) -> dict[str, Any]:
        try:
            completed = self.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RepairLoopError("本地受限命令超时") from None
        except OSError as error:
            raise RepairLoopError(str(error)) from error
        stdout = completed.stdout
        if isinstance(stdout, bytes):
            raw = stdout
        elif isinstance(stdout, str):
            raw = stdout.encode("utf-8")
        else:
            raise RepairLoopError("本地受限命令响应无效")
        if not raw or len(raw) > MAX_RESPONSE_BYTES:
            raise RepairLoopError("本地受限命令响应无效")
        try:
            envelope = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RepairLoopError("本地受限命令响应无效") from None
        if not isinstance(envelope, dict) or not isinstance(envelope.get("ok"), bool):
            raise RepairLoopError("本地受限命令响应无效")
        if completed.returncode != 0 or envelope["ok"] is not True:
            error = envelope.get("error")
            if isinstance(error, dict):
                error = error.get("message")
            if not isinstance(error, str) or not error:
                stderr = completed.stderr
                if isinstance(stderr, bytes):
                    stderr = stderr.decode("utf-8", "replace")
                error = str(stderr).strip() or "本地受限命令失败"
            raise RepairLoopError(error)
        if set(envelope) != {"ok", "result"} or not isinstance(
            envelope["result"], dict
        ):
            raise RepairLoopError("本地受限命令响应无效")
        return envelope["result"]


class CaptureCommandClient(_CommandClient):
    COMMAND = "/usr/local/bin/capturectl"

    def status(self) -> dict[str, Any]:
        return self._request([self.COMMAND, "status"], timeout=20)

    def capture_still(self) -> dict[str, Any]:
        return self._request([self.COMMAND, "still"], timeout=30)

    def capture_clip(self, duration: int) -> dict[str, Any]:
        if (
            not isinstance(duration, int)
            or isinstance(duration, bool)
            or duration not in {3, 5, 10}
        ):
            raise RepairLoopError("短片时长只允许 3、5 或 10 秒")
        return self._request(
            [self.COMMAND, "clip", str(duration)],
            timeout=duration + 60,
        )


class ControllerCommandClient(_CommandClient):
    COMMAND = "/usr/local/bin/repairctl"

    @staticmethod
    def _plan_id(plan_id: object) -> str:
        if not isinstance(plan_id, str) or PLAN_ID.fullmatch(plan_id) is None:
            raise RepairLoopError("计划编号无效")
        return plan_id

    def observe_context(self) -> dict[str, Any]:
        return self._request([self.COMMAND, "observe-context"], timeout=60)

    def create_plan(
        self,
        media_sha256: str,
        state_generation: int,
        actions: list[dict[str, object]],
        goal: str,
        risk: str,
    ) -> dict[str, Any]:
        if not isinstance(media_sha256, str) or SHA256.fullmatch(media_sha256) is None:
            raise RepairLoopError("媒体哈希无效")
        if (
            not isinstance(state_generation, int)
            or isinstance(state_generation, bool)
            or state_generation < 1
        ):
            raise RepairLoopError("Zero generation 无效")
        if not isinstance(actions, list):
            raise RepairLoopError("动作列表无效")
        if not isinstance(goal, str) or not goal or len(goal) > 160:
            raise RepairLoopError("计划目标无效")
        if risk not in {"low", "medium", "high"}:
            raise RepairLoopError("计划风险无效")
        actions_json = json.dumps(
            actions,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return self._request(
            [
                self.COMMAND,
                "create-plan",
                media_sha256,
                str(state_generation),
                goal,
                risk,
                actions_json,
            ],
            timeout=30,
        )

    def status(self, plan_id: str) -> dict[str, Any]:
        return self._request(
            [self.COMMAND, "status", self._plan_id(plan_id)],
            timeout=30,
        )

    def execute(self, plan_id: str) -> dict[str, Any]:
        return self._request(
            [self.COMMAND, "execute", self._plan_id(plan_id)],
            timeout=280,
        )

    def stop(self) -> dict[str, Any]:
        return self._request([self.COMMAND, "stop"], timeout=120)


def perceptual_hash(
    path: Path,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
) -> str:
    result = run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-vf",
            "scale=8:8,format=gray",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-",
        ],
        capture_output=True,
        timeout=15,
        check=False,
    )
    raw = result.stdout
    if result.returncode != 0 or not isinstance(raw, bytes) or len(raw) != 64:
        stderr = result.stderr
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        raise RepairLoopError(str(stderr).strip() or "感知哈希生成失败")
    average = sum(raw) / len(raw)
    bits = 0
    for value in raw:
        bits = (bits << 1) | int(value >= average)
    return f"{bits:016x}"


def clip_data_url(path: Path) -> str:
    with tempfile.TemporaryDirectory(prefix="pi3-kvm-analysis-") as directory:
        destination = Path(directory) / "clip.gif"
        video_to_gif(path, destination)
        return image_data_url(destination)


class RepairLoop:
    DEFAULT_PROMPT = "分析当前目标电脑屏幕，提出达到目标所需的最少受限动作。"

    def __init__(
        self,
        capture: Any,
        vision: Any,
        controller: Any,
        prompt: str = DEFAULT_PROMPT,
        media_encoder: Callable[[Path], str] = image_data_url,
        bound_media_encoder: Callable[[Path, str], str] = verified_image_data_url,
        frame_hash: Callable[[Path], str] = perceptual_hash,
        clip_encoder: Callable[[Path], str] = clip_data_url,
        state_path: Path | None = None,
    ) -> None:
        self.capture = capture
        self.vision = vision
        self.controller = controller
        self.prompt = prompt
        self.media_encoder = media_encoder
        self.bound_media_encoder = bound_media_encoder
        self.frame_hash = frame_hash
        self.clip_encoder = clip_encoder
        self.state = "idle"
        self.stopped = False
        self.verification_failures = 0
        self.pending_plan_id: str | None = None
        self.last_analysis: dict[str, Any] | None = None
        self.last_verification: dict[str, Any] | None = None
        self.baseline_frame_hash: str | None = None
        self.expected_change: str | None = None
        self.verification_pending = False
        self.state_path = state_path
        self.operation_lock = threading.Lock()
        self._load_state()

    def _load_state(self) -> None:
        if self.state_path is None:
            return
        try:
            raw = self.state_path.read_bytes()
        except FileNotFoundError:
            return
        except OSError:
            self.verification_failures = 3
            self.stopped = True
            self.state = "stopped"
            return
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            value = None
        if (
            not isinstance(value, dict)
            or set(value) != {
                "verification_failures",
                "verification_pending",
                "stopped",
            }
            or not isinstance(value["verification_failures"], int)
            or isinstance(value["verification_failures"], bool)
            or not 0 <= value["verification_failures"] <= 3
            or not isinstance(value["verification_pending"], bool)
            or not isinstance(value["stopped"], bool)
        ):
            self.verification_failures = 3
            self.stopped = True
            self.state = "stopped"
            return
        self.verification_failures = value["verification_failures"]
        self.verification_pending = value["verification_pending"]
        self.stopped = value["stopped"]
        if self.verification_pending:
            self.verification_failures = min(3, self.verification_failures + 1)
            self.verification_pending = False
        if self.stopped or self.verification_failures >= 3:
            self.stopped = True
            self.state = "stopped"
        self._persist_state()

    def _persist_state(self) -> bool:
        if self.state_path is None:
            return True
        payload = json.dumps(
            {
                "verification_failures": self.verification_failures,
                "verification_pending": self.verification_pending,
                "stopped": self.stopped,
            },
            separators=(",", ":"),
        ).encode("utf-8")
        temporary: Path | None = None
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(
                prefix=".state-",
                dir=self.state_path.parent,
            )
            temporary = Path(name)
            with os.fdopen(descriptor, "wb") as handle:
                os.fchmod(handle.fileno(), 0o600)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.state_path)
            temporary = None
            return True
        except OSError as error:
            self.verification_failures = 3
            self.verification_pending = False
            self.stopped = True
            self.state = "stopped"
            logging.error("repair-loop state persistence failed: %s", error)
            return False
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _still(result: object) -> tuple[Path, str]:
        if not isinstance(result, dict):
            raise RepairLoopError("截图结果无效")
        path = result.get("path")
        digest = result.get("sha256")
        if (
            not isinstance(path, str)
            or not path
            or not isinstance(digest, str)
            or SHA256.fullmatch(digest) is None
        ):
            raise RepairLoopError("截图结果无效")
        return Path(path), digest

    @staticmethod
    def _clip_path(result: object) -> Path:
        if not isinstance(result, dict) or not isinstance(result.get("path"), str):
            raise RepairLoopError("短片结果无效")
        return Path(result["path"])

    @staticmethod
    def _context_still(result: object) -> tuple[Path, str, str, int]:
        if not isinstance(result, dict) or set(result) != {
            "kind",
            "path",
            "bytes",
            "media_sha256",
            "content_sha256",
            "state_generation",
        }:
            raise RepairLoopError("受信截图上下文无效")
        path = result["path"]
        size = result["bytes"]
        digest = result["media_sha256"]
        content_digest = result["content_sha256"]
        generation = result["state_generation"]
        if (
            result["kind"] != "still"
            or not isinstance(path, str)
            or not PurePosixPath(path).is_absolute()
            or PurePosixPath(path).parts[:5]
            != ("/", "var", "lib", "pi3-kvm-capture", "captures")
            or ".." in PurePosixPath(path).parts
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size < 1
            or not isinstance(digest, str)
            or SHA256.fullmatch(digest) is None
            or not isinstance(content_digest, str)
            or SHA256.fullmatch(content_digest) is None
            or not isinstance(generation, int)
            or isinstance(generation, bool)
            or generation < 1
        ):
            raise RepairLoopError("受信截图上下文无效")
        return Path(path), digest, content_digest, generation

    def _require_idle(self) -> None:
        if self.stopped:
            raise RepairLoopError("修复循环已停止")
        if self.state != "idle":
            raise RepairLoopError(f"当前状态不能观察: {self.state}")

    def snapshot(self) -> dict[str, object]:
        return {
            "state": self.state,
            "stopped": self.stopped,
            "verification_failures": self.verification_failures,
            "verification_pending": self.verification_pending,
            "pending_plan_id": self.pending_plan_id,
            "analysis": self.last_analysis,
            "verification": self.last_verification,
        }

    def screenshot(self) -> str | dict[str, object]:
        status = self.capture.status()
        if not isinstance(status, dict) or status.get("signal") is not True:
            return "no_signal"
        result = self.capture.capture_still()
        self._still(result)
        return result

    def plan_status(self, plan_id: str) -> dict[str, Any]:
        if not isinstance(plan_id, str) or PLAN_ID.fullmatch(plan_id) is None:
            raise RepairLoopError("计划编号无效")
        return self.controller.status(plan_id)

    def observe_dynamic(self, duration: int = 5) -> str | dict[str, object]:
        self._require_idle()
        if duration not in {3, 5, 10}:
            raise RepairLoopError("动态观察时长无效")
        self.state = "observing"
        try:
            status = self.capture.status()
            if not isinstance(status, dict) or status.get("signal") is not True:
                self.state = "idle"
                return "no_signal"
            clip_path = self._clip_path(self.capture.capture_clip(duration))
            analysis = validate_analysis(
                self.vision.analyze(self.prompt, self.clip_encoder(clip_path))
            )
            analysis["actions"] = []
            self.last_analysis = analysis
            self.state = "idle"
            return {"status": "observed", "analysis": analysis}
        except Exception:
            if not self.stopped:
                self.state = "idle"
            raise

    def observe_once(self) -> str | dict[str, object]:
        self._require_idle()
        self.state = "observing"
        try:
            status = self.capture.status()
            if not isinstance(status, dict) or status.get("signal") is not True:
                self.state = "idle"
                return "no_signal"

            (
                first_path,
                _first_digest,
                _first_content_digest,
                generation_before,
            ) = self._context_still(self.controller.observe_context())
            (
                second_path,
                media_digest,
                content_digest,
                generation_after,
            ) = self._context_still(self.controller.observe_context())
            if generation_before != generation_after:
                self.state = "idle"
                return "state_changed"

            first_frame_hash = self.frame_hash(first_path)
            second_frame_hash = self.frame_hash(second_path)
            if first_frame_hash != second_frame_hash:
                clip_path = self._clip_path(self.capture.capture_clip(3))
                diagnostic = self.vision.analyze(
                    self.prompt,
                    self.clip_encoder(clip_path),
                )
                self.last_analysis = validate_analysis(diagnostic)
                self.last_analysis["actions"] = []
                self.state = "idle"
                return "changing"

            raw_analysis = self.vision.analyze(
                self.prompt,
                self.bound_media_encoder(second_path, content_digest),
            )
            analysis = validate_analysis(raw_analysis)
            self.last_analysis = analysis
            actions = analysis["actions"]
            if not actions:
                self.state = "idle"
                return "no_action"
            plan = self.controller.create_plan(
                media_digest,
                generation_before,
                actions,
                analysis["goal"],
                analysis["risk"],
            )
            plan_id = plan.get("plan_id") if isinstance(plan, dict) else None
            if not isinstance(plan_id, str) or re.fullmatch(r"[0-9]{4}", plan_id) is None:
                raise RepairLoopError("控制器返回的计划编号无效")
            self.pending_plan_id = plan_id
            self.baseline_frame_hash = second_frame_hash
            self.expected_change = analysis["expected_change"]
            self.state = "awaiting_approval"
            return plan
        except Exception:
            if not self.stopped:
                self.state = "idle"
            raise

    def execute_approved(self, plan_id: str) -> dict[str, object]:
        if (
            self.state != "awaiting_approval"
            or self.pending_plan_id is None
            or plan_id != self.pending_plan_id
        ):
            raise RepairLoopError("当前没有对应的等待批准计划")
        self.state = "executing"
        self.verification_pending = True
        if not self._persist_state():
            raise RepairLoopError("执行前状态持久化失败")
        try:
            result = self.controller.execute(plan_id)
        except Exception:
            self.stopped = True
            self.state = "stopped"
            self._persist_state()
            raise
        self.state = "verifying"
        return result

    def poll_pending(self) -> str:
        if self.state != "awaiting_approval" or self.pending_plan_id is None:
            raise RepairLoopError("当前没有等待批准的计划")
        plan_id = self.pending_plan_id
        plan = self.controller.status(plan_id)
        if not isinstance(plan, dict) or not isinstance(plan.get("state"), str):
            raise RepairLoopError("控制器计划状态无效")
        state = plan["state"]
        if state == "pending":
            return "waiting"
        if state == "approved":
            self.execute_approved(plan_id)
            return self.verify_once()
        if state in {"rejected", "expired", "failed", "executed"}:
            self.pending_plan_id = None
            self.baseline_frame_hash = None
            self.expected_change = None
            self.state = "idle"
            return state
        raise RepairLoopError(f"控制器计划状态无效: {state}")

    def verify_once(self) -> str:
        if (
            self.state != "verifying"
            or self.baseline_frame_hash is None
            or self.expected_change is None
        ):
            raise RepairLoopError("当前没有等待复核的执行结果")
        try:
            status = self.capture.status()
            if not isinstance(status, dict) or status.get("signal") is not True:
                return self.record_verification(False)
            path, _digest = self._still(self.capture.capture_still())
            if self.frame_hash(path) == self.baseline_frame_hash:
                return self.record_verification(False)
            verification = self.vision.verify(
                self.expected_change,
                self.media_encoder(path),
            )
            if not isinstance(verification, dict):
                raise RepairLoopError("视觉复核结果无效")
            self.last_verification = verification
            achieved = verification.get("achieved") is True
            confidence = verification.get("confidence")
            confident = (
                not isinstance(confidence, bool)
                and isinstance(confidence, (int, float))
                and confidence >= 0.65
            )
            return self.record_verification(achieved and confident)
        except Exception as error:
            self.last_verification = {
                "achieved": False,
                "confidence": 0.0,
                "evidence": [f"verification_error:{type(error).__name__}"],
            }
            return self.record_verification(False)

    def record_verification(self, changed_as_expected: bool) -> str:
        self.verification_pending = False
        if changed_as_expected:
            self.verification_failures = 0
            self.pending_plan_id = None
            self.baseline_frame_hash = None
            self.expected_change = None
            self.state = "idle"
            return "verified" if self._persist_state() else "stopped"
        self.verification_failures += 1
        self.pending_plan_id = None
        if self.verification_failures >= 3:
            self.stopped = True
            self.state = "stopped"
            self.baseline_frame_hash = None
            self.expected_change = None
            self._persist_state()
            return "stopped"
        self.state = "idle"
        return "retry" if self._persist_state() else "stopped"


LOOP_COMMANDS = {"status", "screenshot", "observe", "observe_5s", "plan_status"}


def dispatch_loop_request(
    loop: RepairLoop,
    request: dict[str, object],
) -> object:
    command = request.get("command")
    fields = {
        "status": {"command"},
        "screenshot": {"command"},
        "observe": {"command"},
        "observe_5s": {"command"},
        "plan_status": {"command", "plan_id"},
    }
    if not isinstance(command, str) or command not in LOOP_COMMANDS:
        raise ValueError("repair-loop 请求字段无效")
    if set(request) != fields[command]:
        raise ValueError("repair-loop 请求字段无效")
    if command == "status":
        return loop.snapshot()
    if command == "plan_status":
        plan_id = request["plan_id"]
        if not isinstance(plan_id, str) or PLAN_ID.fullmatch(plan_id) is None:
            raise ValueError("计划编号无效")
        return loop.plan_status(plan_id)
    if not loop.operation_lock.acquire(blocking=False):
        raise RepairLoopError("修复循环正忙")
    try:
        if command == "screenshot":
            return loop.screenshot()
        if command == "observe":
            return loop.observe_once()
        return loop.observe_dynamic(5)
    finally:
        loop.operation_lock.release()


def handle_loop_line(raw: bytes, loop: RepairLoop) -> bytes:
    try:
        if not raw.endswith(b"\n") or raw.count(b"\n") != 1 or len(raw) > 65536:
            raise ValueError("请求必须是单行且不超过 64 KiB")
        request = json.loads(raw)
        if not isinstance(request, dict):
            raise ValueError("请求必须是 JSON 对象")
        response = {"ok": True, "result": dispatch_loop_request(loop, request)}
    except (RepairLoopError, ValueError, json.JSONDecodeError) as error:
        response = {"ok": False, "error": str(error)}
    return (
        json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        + b"\n"
    )


def load_configuration(
    environment: dict[str, str] | os._Environ[str] = os.environ,
    read_text: Callable[[Path], str] | None = None,
) -> tuple[str, str]:
    api_key = environment.get("DEEPSEEK_API_KEY")
    if not isinstance(api_key, str) or not api_key.strip():
        raise RepairLoopError("缺少 DEEPSEEK_API_KEY")
    reader = read_text or (lambda path: path.read_text(encoding="utf-8"))
    try:
        prompt = reader(PROMPT_PATH).strip()
    except OSError as error:
        raise RepairLoopError(str(error)) from error
    if not prompt:
        raise RepairLoopError("视觉分析提示词为空")
    return api_key.strip(), prompt


def _handle_loop_connection(
    connection: socket.socket,
    loop: RepairLoop,
    limiter: threading.BoundedSemaphore | None = None,
) -> None:
    try:
        with connection:
            connection.settimeout(5)
            try:
                with connection.makefile("rb") as reader:
                    raw = reader.readline(65537)
                connection.sendall(handle_loop_line(raw, loop))
            except (BrokenPipeError, ConnectionError, socket.timeout):
                return
    finally:
        if limiter is not None:
            limiter.release()


def _accept_loop_connection(
    server: socket.socket,
    loop: RepairLoop,
    limiter: threading.BoundedSemaphore,
    thread_factory: Callable[..., threading.Thread] = threading.Thread,
) -> bool:
    connection, _ = server.accept()
    if not limiter.acquire(blocking=False):
        connection.close()
        return False
    try:
        worker = thread_factory(
            target=_handle_loop_connection,
            args=(connection, loop, limiter),
            daemon=True,
        )
        worker.start()
    except Exception:
        connection.close()
        limiter.release()
        raise
    return True


def _poll_pending_forever(
    loop: RepairLoop,
    stop_event: threading.Event,
    log: Any,
) -> None:
    while not stop_event.wait(1):
        if loop.state != "awaiting_approval":
            continue
        if not loop.operation_lock.acquire(blocking=False):
            continue
        try:
            loop.poll_pending()
        except Exception as error:
            log.warning("pending plan poll failed: %s", error)
        finally:
            loop.operation_lock.release()


def serve_loop(
    loop: RepairLoop,
    socket_path: Path = LOOP_SOCKET,
    log: Any = logging,
) -> None:
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    _remove_stale_socket(socket_path)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    identity: tuple[int, int] | None = None
    stop_event = threading.Event()
    poller = threading.Thread(
        target=_poll_pending_forever,
        args=(loop, stop_event, log),
        daemon=True,
    )
    limiter = threading.BoundedSemaphore(4)
    try:
        server.bind(str(socket_path))
        info = socket_path.lstat()
        identity = (info.st_dev, info.st_ino)
        os.chmod(socket_path, 0o660)
        server.listen(4)
        server.settimeout(1)
        poller.start()
        while True:
            try:
                _accept_loop_connection(server, loop, limiter)
            except socket.timeout:
                continue
    finally:
        stop_event.set()
        if poller.is_alive():
            poller.join(2)
        server.close()
        if identity is not None:
            _remove_server_socket(socket_path, identity)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    api_key, prompt = load_configuration()
    capture = CaptureCommandClient()
    controller = ControllerCommandClient()
    loop = RepairLoop(
        capture,
        VisionClient(api_key),
        controller,
        prompt=prompt,
        state_path=STATE_PATH,
    )
    serve_loop(loop)


if __name__ == "__main__":
    main()
