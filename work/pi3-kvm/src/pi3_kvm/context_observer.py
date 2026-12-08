from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable

from .zero_client import ZeroClient, ZeroClientError


class ContextObserverError(RuntimeError):
    pass


Runner = Callable[..., subprocess.CompletedProcess[bytes]]
SHA256 = re.compile(r"^[0-9a-f]{64}$")
CAPTURE_TIMEOUT_SECONDS = 20
FINGERPRINT_TIMEOUT_SECONDS = 10
FINGERPRINT_WIDTH = 17
FINGERPRINT_HEIGHT = 16


class ContextObserver:
    def __init__(self, zero: ZeroClient, run: Runner = subprocess.run):
        self.zero = zero
        self.run = run

    @staticmethod
    def _generation(response: dict[str, object]) -> int:
        result = response.get("result")
        if response.get("ok") is not True or not isinstance(result, dict):
            raise ContextObserverError("Zero 状态无效")
        generation = result.get("generation")
        if (
            not isinstance(generation, int)
            or isinstance(generation, bool)
            or generation < 1
        ):
            raise ContextObserverError("Zero 状态无效")
        return generation

    @staticmethod
    def _capture_result(stdout: object) -> dict[str, object]:
        if isinstance(stdout, str):
            raw = stdout.encode("utf-8")
        elif isinstance(stdout, bytes):
            raw = stdout
        else:
            raise ContextObserverError("截图响应无效")
        if not raw or len(raw) > 65536:
            raise ContextObserverError("截图响应无效")
        try:
            response = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ContextObserverError("截图响应无效") from None
        if (
            not isinstance(response, dict)
            or set(response) != {"ok", "result"}
            or response.get("ok") is not True
        ):
            raise ContextObserverError("截图响应无效")
        result = response.get("result")
        if not isinstance(result, dict) or set(result) != {
            "kind",
            "path",
            "sha256",
            "bytes",
        }:
            raise ContextObserverError("截图响应无效")
        if (
            result.get("kind") != "still"
            or not isinstance(result.get("path"), str)
            or not isinstance(result.get("bytes"), int)
            or isinstance(result.get("bytes"), bool)
            or result["bytes"] < 1
            or not isinstance(result.get("sha256"), str)
            or SHA256.fullmatch(result["sha256"]) is None
        ):
            raise ContextObserverError("截图响应无效")
        return result

    @staticmethod
    def _pack_visual_fingerprint(frame: bytes) -> str:
        if len(frame) != FINGERPRINT_WIDTH * FINGERPRINT_HEIGHT:
            raise ContextObserverError("截图视觉指纹无效")
        bits: list[bool] = []
        for row in range(FINGERPRINT_HEIGHT):
            offset = row * FINGERPRINT_WIDTH
            for column in range(12):
                bits.append(frame[offset + column + 1] > frame[offset + column])
        for row in range(0, FINGERPRINT_HEIGHT, 2):
            offset = row * FINGERPRINT_WIDTH
            for column in range(0, 16, 2):
                bits.append(frame[offset + column] >= 128)
        packed = bytearray()
        for start in range(0, len(bits), 8):
            value = 0
            for bit in bits[start : start + 8]:
                value = (value << 1) | int(bit)
            packed.append(value)
        return bytes(packed).hex()

    def _visual_fingerprint(self, path: str) -> str:
        try:
            completed = self.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    path,
                    "-vf",
                    "scale=17:16,format=gray",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "gray",
                    "-",
                ],
                capture_output=True,
                timeout=FINGERPRINT_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ContextObserverError("截图视觉指纹超时") from None
        except OSError as error:
            raise ContextObserverError(str(error)) from error
        stdout = completed.stdout
        if completed.returncode != 0 or not isinstance(stdout, bytes):
            raise ContextObserverError("截图视觉指纹无效")
        return self._pack_visual_fingerprint(stdout)

    def _status_generation(self) -> int:
        try:
            return self._generation(self.zero.status())
        except ZeroClientError as error:
            raise ContextObserverError(str(error)) from error

    def observe(self) -> dict[str, object]:
        before = self._status_generation()
        try:
            completed = self.run(
                ["/usr/local/bin/capturectl", "still"],
                capture_output=True,
                timeout=CAPTURE_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ContextObserverError("截图超时") from None
        except OSError as error:
            raise ContextObserverError(str(error)) from error
        if completed.returncode != 0:
            stderr = completed.stderr
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", "replace")
            raise ContextObserverError(str(stderr).strip() or "截图失败")
        capture = self._capture_result(completed.stdout)
        fingerprint = self._visual_fingerprint(str(capture["path"]))
        after = self._status_generation()
        if before != after:
            raise ContextObserverError("截图期间 Zero 状态已变化")
        return {
            "kind": capture["kind"],
            "path": capture["path"],
            "bytes": capture["bytes"],
            "media_sha256": fingerprint,
            "content_sha256": capture["sha256"],
            "state_generation": before,
        }
