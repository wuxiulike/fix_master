from __future__ import annotations

import base64
import hashlib
import subprocess
from pathlib import Path
from typing import Callable


class MediaError(RuntimeError):
    pass


MAGIC = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"GIF87a": "image/gif",
    b"GIF89a": "image/gif",
    b"RIFF": "image/webp",
}
MAX_IMAGE_BYTES = 32 * 1024 * 1024


def _image_data_url(data: bytes) -> str:
    if len(data) > MAX_IMAGE_BYTES:
        raise MediaError("图片超过 32 MiB")
    mime = next((value for magic, value in MAGIC.items() if data.startswith(magic)), None)
    if mime is None or (mime == "image/webp" and data[8:12] != b"WEBP"):
        raise MediaError("不支持的媒体格式")
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def image_data_url(path: Path) -> str:
    return _image_data_url(path.read_bytes())


def verified_image_data_url(path: Path, expected_sha256: str) -> str:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise MediaError("图片 SHA-256 与受信截图摘要不一致")
    return _image_data_url(data)


def video_to_gif(
    source: Path,
    destination: Path,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> Path:
    argv = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-t",
        "10",
        "-i",
        str(source),
        "-vf",
        "fps=2,scale=800:-2",
        "-loop",
        "0",
        "-y",
        str(destination),
    ]
    result = run(argv, capture_output=True, text=True, timeout=45, check=False)
    if result.returncode != 0:
        raise MediaError(result.stderr.strip() or "动态片段转换失败")
    return destination
