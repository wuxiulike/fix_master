#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import struct
import subprocess
import sys
import time
from collections.abc import Callable


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_PNG_BYTES = 8 * 1024 * 1024
CAPTURE_WIDTH = 1280
CAPTURE_HEIGHT = 720


class CaptureError(RuntimeError):
    pass


class CaptureService:
    def __init__(
        self,
        run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    ) -> None:
        self.run = run

    def status(self) -> dict[str, object]:
        result = self._run(
            [
                "/usr/bin/v4l2-ctl",
                "-d",
                "/dev/v4l-subdev0",
                "--query-dv-timings",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        if result.returncode != 0:
            return {"ok": True, "signal": False, "error": "no_signal"}
        return {
            "ok": True,
            "signal": True,
            "timings": str(result.stdout or "").strip()[:1024],
        }

    def still(self) -> tuple[dict[str, object], bytes]:
        if not self.status()["signal"]:
            raise CaptureError("no_signal")

        prepared = self._run(
            [
                "/usr/bin/v4l2-ctl",
                "-d",
                "/dev/video0",
                "--set-dv-bt-timings",
                "query",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        if prepared.returncode != 0:
            raise CaptureError(self._error_detail(prepared.stderr, "设置 DV timings 失败"))

        result = self._run(
            [
                "/usr/bin/ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "video4linux2",
                "-input_format",
                "uyvy422",
                "-video_size",
                "1280x720",
                "-i",
                "/dev/video0",
                "-vf",
                "select=gte(n\\,30)",
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "png",
                "pipe:1",
            ],
            capture_output=True,
            check=False,
            timeout=10,
        )
        payload = bytes(result.stdout or b"")
        if result.returncode != 0:
            raise CaptureError(self._error_detail(result.stderr, "截图失败"))
        width, height = self._validate_png(payload)
        metadata = {
            "ok": True,
            "signal": True,
            "width": width,
            "height": height,
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "captured_at_ns": time.time_ns(),
        }
        return metadata, payload

    def _run(self, command: list[str], **kwargs) -> subprocess.CompletedProcess:
        try:
            return self.run(command, **kwargs)
        except (OSError, subprocess.SubprocessError) as error:
            raise CaptureError(str(error)[:1024] or "采集命令失败") from None

    @staticmethod
    def _error_detail(value: object, fallback: str) -> str:
        if isinstance(value, bytes):
            detail = value.decode("utf-8", "replace")
        else:
            detail = str(value or "")
        return detail.strip()[:1024] or fallback

    @staticmethod
    def _validate_png(payload: bytes) -> tuple[int, int]:
        if (
            len(payload) > MAX_PNG_BYTES
            or len(payload) < 29
            or not payload.startswith(PNG_MAGIC)
            or payload[8:12] != struct.pack(">I", 13)
            or payload[12:16] != b"IHDR"
        ):
            raise CaptureError("截图不是有效的受限 PNG")
        width, height = struct.unpack(">II", payload[16:24])
        if (width, height) != (CAPTURE_WIDTH, CAPTURE_HEIGHT):
            raise CaptureError("截图分辨率必须为 1280x720")
        return width, height


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in {"status", "still"}:
        raise SystemExit("usage: zero_capture.py {status|still}")

    service = CaptureService()
    try:
        if sys.argv[1] == "status":
            print(json.dumps(service.status(), separators=(",", ":")), flush=True)
            return

        metadata, payload = service.still()
        sys.stdout.buffer.write(
            json.dumps(metadata, separators=(",", ":")).encode("utf-8") + b"\n"
        )
        sys.stdout.buffer.write(payload)
        sys.stdout.buffer.flush()
    except CaptureError as error:
        detail = str(error)
        code = "no_signal" if detail == "no_signal" else "capture_error"
        print(
            json.dumps(
                {"ok": False, "error": code, "detail": detail},
                separators=(",", ":"),
            ),
            flush=True,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
