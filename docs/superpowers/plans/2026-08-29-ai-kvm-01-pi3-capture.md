# Pi 3 HDMI Capture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 Pi 3 上提供只接受固定命令的本地 HDMI 采集服务，能够报告信号状态并生成带 SHA-256 的截图和 3/5/10 秒短视频。

**Architecture:** Python 服务通过本地 Unix socket 接收 `status`、`still` 和 `clip`，实际采集调用 `v4l2-ctl` 与 FFmpeg。调用方不能指定文件路径，所有产物由服务写入固定目录；无 HDMI 信号返回结构化状态而不是反复重启。

**Tech Stack:** Python 3 标准库、`unittest`、V4L2、FFmpeg、Unix socket、systemd

---

## 文件结构

- Create: `work/pi3-kvm/src/pi3_kvm/__init__.py` — 包入口。
- Create: `work/pi3-kvm/src/pi3_kvm/capture.py` — 信号查询、采集和哈希。
- Create: `work/pi3-kvm/src/pi3_kvm/capture_server.py` — 本地 JSON socket 服务。
- Create: `work/pi3-kvm/bin/capturectl` — 人工诊断客户端。
- Create: `work/pi3-kvm/systemd/pi3-kvm-capture.service` — 常驻服务。
- Create: `work/pi3-kvm/tests/test_capture.py` — 采集逻辑测试。
- Create: `work/pi3-kvm/tests/test_capture_server.py` — 协议测试。
- Create: `work/pi3-kvm/tests/test_capture_assets.py` — 部署资产测试。

### Task 1: 信号查询与固定产物路径

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/__init__.py`
- Create: `work/pi3-kvm/src/pi3_kvm/capture.py`
- Create: `work/pi3-kvm/tests/test_capture.py`

- [ ] **Step 1: 写信号状态与路径测试**

```python
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.capture import CaptureError, CaptureService


class CaptureServiceTests(TestCase):
    def test_status_reports_no_signal_without_throwing(self):
        runner = Mock(return_value=Mock(returncode=1, stdout="", stderr="Link has been severed"))
        service = CaptureService(Path("captures"), "/dev/video0", runner)
        self.assertEqual(service.status(), {"signal": False, "device": "/dev/video0"})

    def test_artifact_path_is_generated_below_capture_root(self):
        service = CaptureService(Path("captures"), "/dev/video0", Mock())
        path = service.new_artifact_path("still", ".png")
        self.assertEqual(path.parent, Path("captures"))
        self.assertTrue(path.name.startswith("still-"))
        self.assertEqual(path.suffix, ".png")

    def test_unknown_artifact_kind_is_rejected(self):
        service = CaptureService(Path("captures"), "/dev/video0", Mock())
        with self.assertRaisesRegex(CaptureError, "未知产物类型"):
            service.new_artifact_path("../../tmp/x", ".png")
```

- [ ] **Step 2: 运行测试并确认失败**

Run:

```powershell
$env:PYTHONPATH='work/pi3-kvm/src'
python -m unittest work/pi3-kvm/tests/test_capture.py -v
```

Expected: `ModuleNotFoundError: No module named 'pi3_kvm'`。

- [ ] **Step 3: 写最小信号查询实现**

```python
# work/pi3-kvm/src/pi3_kvm/capture.py
from __future__ import annotations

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
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        return self.root / f"{kind}-{stamp}-{uuid.uuid4().hex[:8]}{suffix}"
```

```python
# work/pi3-kvm/src/pi3_kvm/__init__.py
"""Pi 3 visual KVM services."""
```

- [ ] **Step 4: 运行测试并确认通过**

Run: `python -m unittest work/pi3-kvm/tests/test_capture.py -v`

Expected: 3 tests，`OK`。

- [ ] **Step 5: 提交**

```bash
git add work/pi3-kvm/src/pi3_kvm/__init__.py work/pi3-kvm/src/pi3_kvm/capture.py work/pi3-kvm/tests/test_capture.py
git commit -m "feat: add Pi 3 HDMI signal probe"
```

### Task 2: 截图、短视频与哈希

**Files:**
- Modify: `work/pi3-kvm/src/pi3_kvm/capture.py`
- Modify: `work/pi3-kvm/tests/test_capture.py`

- [ ] **Step 1: 写截图、视频时长和哈希测试**

在测试文件加入：

```python
    def test_still_requires_signal(self):
        runner = Mock(return_value=Mock(returncode=1, stdout="", stderr="no signal"))
        service = CaptureService(Path("captures"), "/dev/video0", runner)
        with self.assertRaisesRegex(CaptureError, "没有有效 HDMI 信号"):
            service.capture_still()

    def test_clip_duration_is_allowlisted(self):
        service = CaptureService(Path("captures"), "/dev/video0", Mock())
        with self.assertRaisesRegex(CaptureError, "视频时长"):
            service.capture_clip(4)

    def test_metadata_contains_sha256(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.png"
            path.write_bytes(b"frame")
            service = CaptureService(Path(directory), "/dev/video0", Mock())
            metadata = service.metadata(path, "still")
            self.assertEqual(metadata["sha256"], "9dff50df08c635815f4b19da10f756605a34a79a48d4ba48712782502975a70e")
            self.assertEqual(metadata["bytes"], 5)
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `python -m unittest work/pi3-kvm/tests/test_capture.py -v`

Expected: `capture_still`、`capture_clip` 和 `metadata` 尚不存在。

- [ ] **Step 3: 加入最小采集实现**

在 `capture.py` 加入导入：

```python
import hashlib
```

在 `CaptureService` 中加入：

```python
    def _prepare(self) -> None:
        if not self.status()["signal"]:
            raise CaptureError("没有有效 HDMI 信号")
        result = self._run(["v4l2-ctl", "-d", self.device, "--set-dv-bt-timings", "query"])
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
        result = self._run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "video4linux2",
            "-i", self.device, "-frames:v", "1", "-y", str(path),
        ])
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
        result = self._run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "video4linux2",
            "-i", self.device, "-t", str(duration), "-vf", "fps=5,scale=1280:-2",
            "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", "-y", str(path),
        ])
        self._validate_artifact(path, result, "短视频采集失败")
        result_metadata = self.metadata(path, "clip")
        result_metadata["duration"] = duration
        return result_metadata
```

- [ ] **Step 4: 运行测试并确认通过**

Run: `python -m unittest work/pi3-kvm/tests/test_capture.py -v`

Expected: 6 tests，`OK`。

- [ ] **Step 5: 提交**

```bash
git add work/pi3-kvm/src/pi3_kvm/capture.py work/pi3-kvm/tests/test_capture.py
git commit -m "feat: capture stills and short HDMI clips"
```

### Task 3: 本地白名单 JSON 服务

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/capture_server.py`
- Create: `work/pi3-kvm/tests/test_capture_server.py`

- [ ] **Step 1: 写协议测试**

```python
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.capture import CaptureService
from pi3_kvm.capture_server import dispatch


class DispatchTests(TestCase):
    def setUp(self):
        self.capture = Mock(spec=CaptureService)

    def test_status(self):
        self.capture.status.return_value = {"signal": False, "device": "/dev/video0"}
        self.assertEqual(dispatch(self.capture, {"command": "status"})["signal"], False)

    def test_clip_passes_integer_duration(self):
        self.capture.capture_clip.return_value = {"kind": "clip"}
        dispatch(self.capture, {"command": "clip", "duration": 5})
        self.capture.capture_clip.assert_called_once_with(5)

    def test_paths_and_unknown_commands_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "不允许的字段"):
            dispatch(self.capture, {"command": "still", "path": "/tmp/x"})
        with self.assertRaisesRegex(ValueError, "未知命令"):
            dispatch(self.capture, {"command": "shell"})
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `python -m unittest work/pi3-kvm/tests/test_capture_server.py -v`

Expected: `pi3_kvm.capture_server` 尚不存在。

- [ ] **Step 3: 实现严格分发与逐行 JSON 服务**

```python
from __future__ import annotations

import argparse
import json
import os
import socket
from pathlib import Path
from typing import Any

from .capture import CaptureError, CaptureService


def dispatch(capture: CaptureService, request: dict[str, Any]) -> dict[str, object]:
    command = request.get("command")
    allowed = {"status": {"command"}, "still": {"command"}, "clip": {"command", "duration"}}
    if command not in allowed:
        raise ValueError(f"未知命令: {command!r}")
    extra = set(request) - allowed[command]
    if extra:
        raise ValueError(f"不允许的字段: {sorted(extra)}")
    if command == "status":
        return capture.status()
    if command == "still":
        return capture.capture_still()
    duration = request.get("duration")
    if not isinstance(duration, int) or isinstance(duration, bool):
        raise ValueError("duration 必须是整数")
    return capture.capture_clip(duration)


def serve(socket_path: Path, capture: CaptureService) -> None:
    if socket_path.exists():
        socket_path.unlink()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(socket_path))
    os.chmod(socket_path, 0o660)
    server.listen(8)
    try:
        while True:
            connection, _ = server.accept()
            with connection:
                try:
                    raw = connection.makefile("rb").readline(65537)
                    if not raw.endswith(b"\n") or len(raw) > 65536:
                        raise ValueError("请求必须是单行且不超过 64 KiB")
                    request = json.loads(raw)
                    if not isinstance(request, dict):
                        raise ValueError("请求必须是 JSON 对象")
                    response = {"ok": True, "result": dispatch(capture, request)}
                except (ValueError, CaptureError, json.JSONDecodeError) as error:
                    response = {"ok": False, "error": str(error)}
                connection.sendall(json.dumps(response, ensure_ascii=False).encode("utf-8") + b"\n")
    finally:
        server.close()
        socket_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", default="/run/pi3-kvm/capture.sock")
    parser.add_argument("--root", default="/var/lib/pi3-kvm/captures")
    parser.add_argument("--device", default="/dev/video0")
    args = parser.parse_args()
    serve(Path(args.socket), CaptureService(Path(args.root), args.device))


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 运行测试并确认通过**

Run: `python -m unittest work/pi3-kvm/tests/test_capture_server.py -v`

Expected: 3 tests，`OK`。

- [ ] **Step 5: 提交**

```bash
git add work/pi3-kvm/src/pi3_kvm/capture_server.py work/pi3-kvm/tests/test_capture_server.py
git commit -m "feat: expose capture over a local allowlisted socket"
```

### Task 4: 客户端与部署资产

**Files:**
- Create: `work/pi3-kvm/bin/capturectl`
- Create: `work/pi3-kvm/systemd/pi3-kvm-capture.service`
- Create: `work/pi3-kvm/tests/test_capture_assets.py`

- [ ] **Step 1: 写资产约束测试**

```python
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class CaptureAssetTests(TestCase):
    def test_service_is_local_and_hardened(self):
        text = (ROOT / "systemd/pi3-kvm-capture.service").read_text(encoding="utf-8")
        self.assertIn("RuntimeDirectory=pi3-kvm", text)
        self.assertIn("StateDirectory=pi3-kvm", text)
        self.assertIn("NoNewPrivileges=yes", text)
        self.assertNotIn("0.0.0.0", text)

    def test_client_has_only_three_commands(self):
        text = (ROOT / "bin/capturectl").read_text(encoding="utf-8")
        self.assertIn('choices=["status", "still", "clip"]', text)
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `python -m unittest work/pi3-kvm/tests/test_capture_assets.py -v`

Expected: 两个目标文件尚不存在。

- [ ] **Step 3: 创建最小客户端**

```python
#!/usr/bin/python3
import argparse
import json
import socket
import sys

parser = argparse.ArgumentParser(prog="capturectl")
parser.add_argument("command", choices=["status", "still", "clip"])
parser.add_argument("duration", nargs="?", type=int)
parser.add_argument("--socket", default="/run/pi3-kvm/capture.sock")
args = parser.parse_args()
request = {"command": args.command}
if args.command == "clip":
    request["duration"] = args.duration
elif args.duration is not None:
    parser.error("只有 clip 接受 duration")
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
    client.connect(args.socket)
    client.sendall(json.dumps(request).encode("utf-8") + b"\n")
    response = client.makefile("rb").readline(65537)
print(json.dumps(json.loads(response), ensure_ascii=False, indent=2))
sys.exit(0 if json.loads(response).get("ok") else 1)
```

- [ ] **Step 4: 创建 systemd 单元**

```ini
[Unit]
Description=Pi 3 HDMI capture service
After=local-fs.target

[Service]
Type=simple
User=pi3-kvm
Group=video
RuntimeDirectory=pi3-kvm
StateDirectory=pi3-kvm
UMask=0007
Environment=PYTHONPATH=/usr/local/lib/pi3-kvm
ExecStart=/usr/bin/python3 -m pi3_kvm.capture_server
Restart=on-failure
RestartSec=2
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=/run/pi3-kvm /var/lib/pi3-kvm

[Install]
WantedBy=multi-user.target
```

- [ ] **Step 5: 运行全部 Phase 1 测试**

Run:

```powershell
$env:PYTHONPATH='work/pi3-kvm/src'
python -m unittest discover -s work/pi3-kvm/tests -p "test_*.py" -v
```

Expected: 全部测试 `OK`。

- [ ] **Step 6: 提交**

```bash
git add work/pi3-kvm/bin/capturectl work/pi3-kvm/systemd/pi3-kvm-capture.service work/pi3-kvm/tests/test_capture_assets.py
git commit -m "feat: package Pi 3 capture service"
```

### Task 5: 部署与实机验收

**Files:**
- Deploy: `/usr/local/lib/pi3-kvm/pi3_kvm/`
- Deploy: `/usr/local/bin/capturectl`
- Deploy: `/etc/systemd/system/pi3-kvm-capture.service`

- [ ] **Step 1: 安装运行依赖**

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg v4l-utils
```

Expected: `ffmpeg -version` 和 `v4l2-ctl --version` 均成功。

- [ ] **Step 2: 创建受限账户和目录并部署**

```bash
sudo useradd --system --home /nonexistent --shell /usr/sbin/nologin --groups video pi3-kvm 2>/dev/null || true
sudo install -d -o root -g root -m 0755 /usr/local/lib/pi3-kvm/pi3_kvm
sudo install -o root -g root -m 0644 work/pi3-kvm/src/pi3_kvm/*.py /usr/local/lib/pi3-kvm/pi3_kvm/
sudo install -o root -g root -m 0755 work/pi3-kvm/bin/capturectl /usr/local/bin/capturectl
sudo install -o root -g root -m 0644 work/pi3-kvm/systemd/pi3-kvm-capture.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pi3-kvm-capture.service
```

Expected: `pi3-kvm-capture.service` 为 `active (running)`。

- [ ] **Step 3: 验证当前无信号状态**

```bash
sudo -u pi3-kvm /usr/local/bin/capturectl status
sudo -u pi3-kvm /usr/local/bin/capturectl still
```

Expected: `status` 返回 `signal: false`；`still` 返回“没有有效 HDMI 信号”，服务保持 active 且不产生空文件。

- [ ] **Step 4: HDMI 接入后验证真实截图和视频**

```bash
sudo -u pi3-kvm /usr/local/bin/capturectl still
sudo -u pi3-kvm /usr/local/bin/capturectl clip 3
find /var/lib/pi3-kvm/captures -maxdepth 1 -type f -printf '%f %s bytes\n'
```

Expected: 返回两个成功 JSON，PNG 和 MP4 非空，JSON 中 SHA-256 与 `sha256sum` 一致；图片文字可读，视频可播放。

- [ ] **Step 5: 记录验收并提交**

在 `docs/hardware/pi3-tc358743-status.md` 追加实际分辨率、格式、截图/视频结果与未通过项，不提交捕获媒体。

```bash
git add docs/hardware/pi3-tc358743-status.md
git commit -m "docs: record Pi 3 capture acceptance"
```
