from __future__ import annotations

import json
import subprocess
from collections.abc import Callable


class ZeroClientError(RuntimeError):
    pass


Runner = Callable[..., subprocess.CompletedProcess[bytes]]
STATUS_TIMEOUT_SECONDS = 10
EXECUTE_TIMEOUT_SECONDS = 125
EMERGENCY_TIMEOUT_SECONDS = 100
LOCAL_SYNC_TIMEOUT_SECONDS = 10
PEER_STATUS_TIMEOUT_SECONDS = 4


class ZeroClient:
    def __init__(self, identity: str, run: Runner = subprocess.run):
        self.identity = identity
        self.run = run

    def _request(
        self, envelope: dict[str, object], timeout_seconds: int
    ) -> dict[str, object]:
        argv = [
            "/usr/bin/ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "UserKnownHostsFile=/var/lib/pi3-kvm/keys/known_hosts",
            "-o",
            "PasswordAuthentication=no",
            "-o",
            "KbdInteractiveAuthentication=no",
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "ClearAllForwardings=yes",
            "-i",
            self.identity,
            "zero-kvm@192.168.1.134",
            "request",
        ]
        payload = (
            json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
            + b"\n"
        )
        if len(payload) > 65536:
            raise ZeroClientError("Zero 请求超过 64 KiB")
        try:
            result = self.run(
                argv,
                input=payload,
                capture_output=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ZeroClientError("Zero 请求超时") from None
        except OSError as error:
            raise ZeroClientError(str(error)) from error

        stdout = result.stdout.encode("utf-8") if isinstance(result.stdout, str) else result.stdout
        if (
            not isinstance(stdout, bytes)
            or not stdout.endswith(b"\n")
            or len(stdout) > 65536
            or stdout.count(b"\n") != 1
        ):
            raise ZeroClientError("Zero 响应无效")
        try:
            response = json.loads(stdout)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ZeroClientError("Zero 响应无效") from None
        if not isinstance(response, dict) or not isinstance(response.get("ok"), bool):
            raise ZeroClientError("Zero 响应无效")
        if result.returncode != 0 or not response["ok"]:
            error = response.get("error")
            if isinstance(error, str) and error:
                raise ZeroClientError(error)
            stderr = result.stderr
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", "replace")
            raise ZeroClientError(str(stderr).strip() or "Zero 请求失败")
        return response

    def execute(self, plan: dict[str, object]) -> dict[str, object]:
        if not isinstance(plan, dict):
            raise ZeroClientError("plan 必须是对象")
        return self._request(
            {"operation": "execute", "plan": plan},
            timeout_seconds=EXECUTE_TIMEOUT_SECONDS,
        )

    def emergency_release(self) -> dict[str, object]:
        return self._request(
            {"operation": "emergency_release"},
            timeout_seconds=EMERGENCY_TIMEOUT_SECONDS,
        )

    def status(self) -> dict[str, object]:
        return self._request(
            {"operation": "status"}, timeout_seconds=STATUS_TIMEOUT_SECONDS
        )

    def announce(self, summary: dict[str, object]) -> dict[str, object]:
        if not isinstance(summary, dict):
            raise ZeroClientError("summary 必须是对象")
        return self._request(
            {"operation": "announce", "summary": summary},
            timeout_seconds=LOCAL_SYNC_TIMEOUT_SECONDS,
        )

    def poll_local_approval(self) -> dict[str, object]:
        return self._request(
            {"operation": "poll_local_approval"},
            timeout_seconds=LOCAL_SYNC_TIMEOUT_SECONDS,
        )

    def update_peer_status(
        self,
        pi3: bool,
        hermes: bool,
        internet: bool,
        timestamp: int,
    ) -> dict[str, object]:
        return self._request(
            {
                "operation": "update_peer_status",
                "pi3": pi3,
                "hermes": hermes,
                "internet": internet,
                "timestamp": timestamp,
            },
            timeout_seconds=PEER_STATUS_TIMEOUT_SECONDS,
        )
