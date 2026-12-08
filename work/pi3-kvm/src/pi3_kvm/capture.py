from __future__ import annotations

import hashlib
import subprocess
import time
import uuid
from pathlib import Path
from typing import Callable


class CaptureError(RuntimeError):
    pass


Runner = Callable[..., subprocess.CompletedProcess[str]]


class CaptureService:
    def __init__(self, root: Path, device: str, runner: Runner = subprocess.run):
        self.root = root
        self.device = device
        self.runner = runner

    def _run(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        return self.runner(command, capture_output=True, text=True, check=False)

    def status(self) -> dict[str, object]:
        result = self._run(["v4l2-ctl", "-d", self.device, "--query-dv-timings"])
        return {"signal": result.returncode == 0, "device": self.device}

    def new_artifact_path(self, kind: str, suffix: str) -> Path:
        if kind not in {"still", "clip"}:
            raise CaptureError(f"未知产物类型: {kind}")
        if suffix not in {".png", ".mp4"}:
            raise CaptureError(f"未知产物扩展名: {suffix}")
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        return self.root / f"{kind}-{stamp}-{uuid.uuid4().hex[:8]}{suffix}"

    def _prepare(self) -> None:
        if not self.status()["signal"]:
            raise CaptureError("没有有效 HDMI 信号")
        result = self._run(
            ["v4l2-ctl", "-d", self.device, "--set-dv-bt-timings", "query"]
        )
        if result.returncode != 0:
            raise CaptureError(result.stderr.strip() or "设置 DV timings 失败")
        self.root.mkdir(parents=True, exist_ok=True)

    def metadata(self, path: Path, kind: str) -> dict[str, object]:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return {
            "kind": kind,
            "path": str(path),
            "sha256": digest,
            "bytes": path.stat().st_size,
        }

    def _validate_artifact(
        self,
        path: Path,
        result: subprocess.CompletedProcess[str],
        fallback_error: str,
    ) -> None:
        if result.returncode == 0 and path.is_file() and path.stat().st_size > 0:
            return
        path.unlink(missing_ok=True)
        raise CaptureError(result.stderr.strip() or fallback_error)

    def capture_still(self) -> dict[str, object]:
        self._prepare()
        path = self.new_artifact_path("still", ".png")
        result = self._run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "video4linux2",
                "-input_format",
                "uyvy422",
                "-i",
                self.device,
                "-vf",
                "select=gte(n\\,30),setpts=PTS-STARTPTS",
                "-frames:v",
                "1",
                "-y",
                str(path),
            ]
        )
        self._validate_artifact(path, result, "截图失败")
        return self.metadata(path, "still")

    def capture_clip(self, duration: int) -> dict[str, object]:
        if (
            not isinstance(duration, int)
            or isinstance(duration, bool)
            or duration not in {3, 5, 10}
        ):
            raise CaptureError("视频时长只允许 3、5 或 10 秒")
        self._prepare()
        path = self.new_artifact_path("clip", ".mp4")
        result = self._run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "video4linux2",
                "-input_format",
                "uyvy422",
                "-i",
                self.device,
                "-t",
                str(duration),
                "-vf",
                "select=gte(n\\,30),setpts=PTS-STARTPTS,fps=5,scale=1280:-2",
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "-y",
                str(path),
            ]
        )
        self._validate_artifact(path, result, "短视频采集失败")
        result_metadata = self.metadata(path, "clip")
        result_metadata["duration"] = duration
        return result_metadata
