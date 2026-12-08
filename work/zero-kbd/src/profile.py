from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any


PROFILES = frozenset(
    {
        "safe",
        "boot_windows",
        "boot_ubuntu",
        "runtime",
        "net_driver",
        "net_windows",
        "net_linux",
    }
)


def parse_request(request: dict[str, Any]) -> str:
    profile = request.get("profile")
    if not isinstance(profile, str) or profile not in PROFILES:
        raise ValueError(f"未知 profile: {profile!r}")
    extra = set(request) - {"profile"}
    if extra:
        raise ValueError(f"不允许的字段: {sorted(extra)}")
    return profile


def load_manifest(path: Path) -> dict[str, str]:
    manifest: dict[str, str] = {}
    for line in path.read_text(encoding="ascii").splitlines():
        if not line.strip():
            continue
        parts = line.split(maxsplit=1)
        if len(parts) != 2 or len(parts[0]) != 64:
            raise ValueError("SHA-256 清单格式无效")
        digest, name = parts[0].lower(), parts[1].strip()
        try:
            int(digest, 16)
        except ValueError as error:
            raise ValueError("SHA-256 清单格式无效") from error
        if not name or name in {".", ".."} or "/" in name or "\\" in name or name in manifest:
            raise ValueError("SHA-256 清单文件名无效或重复")
        manifest[name] = digest
    return manifest


def verify_iso(path: Path, manifest: dict[str, str]) -> str:
    expected = manifest.get(path.name)
    if expected is None:
        raise ValueError(f"ISO 缺少 SHA-256: {path.name}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    actual = digest.hexdigest()
    if actual != expected:
        raise ValueError(f"ISO SHA-256 不匹配: {path.name}")
    return actual


def next_generation(state: dict[str, Any] | None) -> int:
    current = state.get("generation") if isinstance(state, dict) else None
    if not isinstance(current, int) or isinstance(current, bool) or current < 0:
        return 1
    return current + 1
