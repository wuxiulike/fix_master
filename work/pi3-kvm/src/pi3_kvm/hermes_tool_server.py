from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class RepairToolError(RuntimeError):
    pass


Runner = Callable[..., subprocess.CompletedProcess[bytes]]
REPAIR_TOOL = "/usr/local/bin/repair-tool"
CAPTURE_ROOT = Path("/var/lib/pi3-kvm-capture/captures")
MAX_RESPONSE_BYTES = 64 * 1024
MAX_IMAGE_BYTES = 4 * 1024 * 1024
PLAN_ID = re.compile(r"[0-9]{4}")
IMAGE_FORMATS = {
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".gif": "gif",
    ".webp": "webp",
}


@dataclass(frozen=True)
class Screenshot:
    metadata: dict[str, object]
    data: bytes
    format: str


class RepairTools:
    def __init__(
        self,
        run: Runner = subprocess.run,
        capture_root: Path = CAPTURE_ROOT,
    ) -> None:
        self.run = run
        self.capture_root = capture_root

    def _call(self, argv: list[str], timeout: int) -> object:
        try:
            completed = self.run(
                argv,
                input=None,
                capture_output=True,
                timeout=timeout,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired:
            raise RepairToolError("KVM 工具调用超时") from None
        except OSError as error:
            raise RepairToolError(str(error)) from error

        raw = completed.stdout
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        if (
            not isinstance(raw, bytes)
            or not raw.endswith(b"\n")
            or len(raw) > MAX_RESPONSE_BYTES
        ):
            raise RepairToolError("KVM 工具响应无效")
        try:
            envelope = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RepairToolError("KVM 工具响应无效") from None
        if not isinstance(envelope, dict) or not isinstance(envelope.get("ok"), bool):
            raise RepairToolError("KVM 工具响应无效")
        if envelope["ok"] is True:
            if completed.returncode != 0 or set(envelope) != {"ok", "result"}:
                raise RepairToolError("KVM 工具响应无效")
            result = envelope["result"]
            if not isinstance(result, (dict, str)):
                raise RepairToolError("KVM 工具响应无效")
            return result
        if (
            completed.returncode == 0
            or set(envelope) != {"ok", "error"}
            or not isinstance(envelope["error"], str)
            or not envelope["error"]
        ):
            raise RepairToolError("KVM 工具响应无效")
        raise RepairToolError(envelope["error"])

    def status(self) -> dict[str, object]:
        result = self._call([REPAIR_TOOL, "status"], 15)
        if not isinstance(result, dict):
            raise RepairToolError("KVM 状态响应无效")
        return result

    def observe(self, dynamic: bool = False) -> str | dict[str, object]:
        if not isinstance(dynamic, bool):
            raise RepairToolError("dynamic 必须是布尔值")
        command = "observe-5s" if dynamic else "observe"
        result = self._call([REPAIR_TOOL, command], 180)
        if not isinstance(result, (dict, str)):
            raise RepairToolError("KVM 观察响应无效")
        return result

    def plan_status(self, plan_id: str) -> dict[str, object]:
        if not isinstance(plan_id, str) or PLAN_ID.fullmatch(plan_id) is None:
            raise RepairToolError("计划编号必须是四位 ASCII 数字")
        result = self._call([REPAIR_TOOL, "plan-status", plan_id], 15)
        if not isinstance(result, dict):
            raise RepairToolError("KVM 计划状态响应无效")
        return result

    def stop(self) -> dict[str, object]:
        result = self._call([REPAIR_TOOL, "stop"], 125)
        if not isinstance(result, dict):
            raise RepairToolError("KVM 急停响应无效")
        return result

    def screenshot(self) -> str | Screenshot:
        result = self._call([REPAIR_TOOL, "screenshot"], 45)
        if result == "no_signal":
            return "no_signal"
        if not isinstance(result, dict) or set(result) != {
            "kind",
            "path",
            "sha256",
            "bytes",
        }:
            raise RepairToolError("截图元数据无效")
        path_value = result["path"]
        digest = result["sha256"]
        size = result["bytes"]
        if (
            result["kind"] != "still"
            or not isinstance(path_value, str)
            or not Path(path_value).is_absolute()
            or not isinstance(digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            or not isinstance(size, int)
            or isinstance(size, bool)
            or not 1 <= size <= MAX_IMAGE_BYTES
        ):
            raise RepairToolError("截图元数据无效")
        path = Path(path_value)
        image_format = IMAGE_FORMATS.get(path.suffix.lower())
        if image_format is None:
            raise RepairToolError("截图格式无效")
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                raise RepairToolError("截图不是普通文件")
            resolved = path.resolve(strict=True)
            resolved.relative_to(self.capture_root.resolve(strict=True))
            flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(resolved, flags)
            try:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or info.st_size != size:
                    raise RepairToolError("截图大小已变化")
                with os.fdopen(descriptor, "rb", closefd=False) as stream:
                    data = stream.read(MAX_IMAGE_BYTES + 1)
            finally:
                os.close(descriptor)
        except (OSError, ValueError) as error:
            raise RepairToolError("截图路径无效") from error
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            raise RepairToolError("截图内容已变化")
        return Screenshot(metadata=result, data=data, format=image_format)


def build_server(tools: RepairTools | None = None) -> Any:
    from mcp.server import MCPServer
    from mcp.server.mcpserver import Image

    broker = tools or RepairTools()
    server = MCPServer(
        "visual-repair",
        instructions=(
            "Only the five fixed KVM observation and emergency tools are available."
        ),
    )

    @server.tool(name="kvm_status", structured_output=True)
    def kvm_status() -> dict[str, object]:
        """Return the constrained visual repair loop state."""
        return broker.status()

    @server.tool(name="kvm_screenshot", structured_output=False)
    def kvm_screenshot():
        """Capture one HDMI still or report no_signal."""
        result = broker.screenshot()
        if isinstance(result, str):
            return result
        return (result.metadata, Image(data=result.data, format=result.format))

    @server.tool(name="kvm_observe", structured_output=False)
    def kvm_observe(dynamic: bool = False):
        """Analyze a still, or a diagnostic five-second clip if dynamic is true."""
        return broker.observe(dynamic)

    @server.tool(name="kvm_plan_status", structured_output=True)
    def kvm_plan_status(plan_id: str) -> dict[str, object]:
        """Return one exact four-digit plan's status without approving it."""
        return broker.plan_status(plan_id)

    @server.tool(name="kvm_stop", structured_output=True)
    def kvm_stop() -> dict[str, object]:
        """Trigger the independent fail-closed emergency stop."""
        return broker.stop()

    return server


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
