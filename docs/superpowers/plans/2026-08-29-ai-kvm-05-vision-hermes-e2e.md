# Vision, Hermes, and End-to-End Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 Pi 3 HDMI 画面转换为受限动作计划，通过 Hermes 的飞书/微信或 Zero KEY2 获得批准，并形成观察—批准—执行—复核闭环。

**Architecture:** 视觉适配器只向模型发送截图或从 3/5/10 秒片段提取的有序帧/动画 GIF，要求 JSON 输出并再次本地校验。Hermes 只调用 Pi 3 本地 `repairctl`，不能直接访问 Zero；控制器执行后重新采集画面，最多连续失败三次。

**Tech Stack:** Python 3、DeepSeek OpenAI-compatible Chat Completions、`deepseek-v4-flash-vision-exp`、FFmpeg、Hermes、飞书/微信、systemd、`unittest`

---

## 已核验的模型接口边界

- 官方模型名：`deepseek-v4-flash-vision-exp`。
- 官方 Chat Completions 基址：`https://api.deepseek.com`。
- 图片使用用户消息中的 `image_url`，本地文件可使用 base64 `data:` URL。
- 官方文档明确列出的媒体格式为 JPEG、PNG、GIF、WebP，单图最高 32 MiB，请求体最高 48 MiB。
- 当前官方接口文档没有给出直接 MP4 的请求字段。因此首版保留本地 MP4，同时把动态片段转成有序 JPEG 帧或动画 GIF 送入模型；以后只有通过真实 API 合约测试后才增加直接视频上传。

参考：`https://api-docs.deepseek.com/guides/vision/`。

## 文件结构

- Create: `work/pi3-kvm/config/analysis-prompt.txt` — 视觉系统提示词。
- Create: `work/pi3-kvm/config/deepseek.env.example` — 仅变量名，无 key。
- Create: `work/pi3-kvm/src/pi3_kvm/media_prepare.py` — 截图/短片转模型媒体。
- Create: `work/pi3-kvm/src/pi3_kvm/vision_client.py` — DeepSeek API 适配器。
- Create: `work/pi3-kvm/src/pi3_kvm/plan_validator.py` — 模型输出二次校验和风险分级。
- Create: `work/pi3-kvm/src/pi3_kvm/repair_loop.py` — 闭环状态机。
- Create: `work/pi3-kvm/tests/test_media_prepare.py`, `test_vision_client.py`, `test_plan_validator.py`, `test_repair_loop.py`。
- Create: `work/pi3-kvm/hermes/skills/visual-repair/SKILL.md` — Hermes 操作手册。
- Create: `work/pi3-kvm/hermes/skills/visual-repair/scripts/repair-tool` — 固定 repairctl 包装器。
- Create: `work/pi3-kvm/systemd/pi3-kvm-repair-loop.service`。
- Modify: `work/zero-kbd/src/panel_service.py` — 展示/批准等待计划。
- Modify: `work/pi3-kvm/src/pi3_kvm/controller_server.py` — Zero 本地审批同步。

### Task 1: 媒体准备与大小边界

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/media_prepare.py`
- Create: `work/pi3-kvm/tests/test_media_prepare.py`

- [ ] **Step 1: 写 MIME、大小和 FFmpeg argv 测试**

```python
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.media_prepare import MediaError, image_data_url, video_to_gif


class MediaPrepareTests(TestCase):
    def test_png_becomes_data_url(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.png"
            path.write_bytes(b"\x89PNG\r\n\x1a\nbody")
            self.assertTrue(image_data_url(path).startswith("data:image/png;base64,"))

    def test_unknown_media_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "x.bin"
            path.write_bytes(b"x")
            with self.assertRaisesRegex(MediaError, "媒体格式"):
                image_data_url(path)

    def test_video_conversion_is_bounded(self):
        run = Mock(return_value=Mock(returncode=0, stderr=""))
        video_to_gif(Path("clip.mp4"), Path("clip.gif"), run)
        argv = run.call_args.args[0]
        self.assertIn("fps=2,scale=800:-2", argv)
        self.assertIn("10", argv)
```

- [ ] **Step 2: 运行并确认失败**

Run:

```powershell
$env:PYTHONPATH='work/pi3-kvm/src'
python -m unittest work/pi3-kvm/tests/test_media_prepare.py -v
```

Expected: `media_prepare` 尚不存在。

- [ ] **Step 3: 实现格式检测和有界转换**

```python
from __future__ import annotations

import base64
import subprocess
from pathlib import Path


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


def image_data_url(path: Path) -> str:
    data = path.read_bytes()
    if len(data) > MAX_IMAGE_BYTES:
        raise MediaError("图片超过 32 MiB")
    mime = next((value for magic, value in MAGIC.items() if data.startswith(magic)), None)
    if mime is None or (mime == "image/webp" and data[8:12] != b"WEBP"):
        raise MediaError("不支持的媒体格式")
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def video_to_gif(source: Path, destination: Path, run=subprocess.run) -> Path:
    argv = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-t", "10", "-i", str(source),
        "-vf", "fps=2,scale=800:-2", "-loop", "0", "-y", str(destination),
    ]
    result = run(argv, capture_output=True, text=True, timeout=45, check=False)
    if result.returncode != 0:
        raise MediaError(result.stderr.strip() or "动态片段转换失败")
    return destination
```

- [ ] **Step 4: 运行并提交**

```bash
python -m unittest work/pi3-kvm/tests/test_media_prepare.py -v
git add work/pi3-kvm/src/pi3_kvm/media_prepare.py work/pi3-kvm/tests/test_media_prepare.py
git commit -m "feat: prepare bounded visual media for analysis"
```

Expected: 3 tests，`OK`。

### Task 2: DeepSeek 视觉客户端

**Files:**
- Create: `work/pi3-kvm/config/analysis-prompt.txt`
- Create: `work/pi3-kvm/config/deepseek.env.example`
- Create: `work/pi3-kvm/src/pi3_kvm/vision_client.py`
- Create: `work/pi3-kvm/tests/test_vision_client.py`

- [ ] **Step 1: 写请求格式与密钥测试**

```python
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.vision_client import VisionClient


class VisionClientTests(TestCase):
    def test_request_uses_confirmed_model_and_image_block(self):
        transport = Mock(return_value={"choices": [{"message": {"content": '{"page_type":"bios","confidence":0.9,"actions":[]}'}}]})
        client = VisionClient("secret", transport)
        client.analyze("prompt", "data:image/png;base64,AAAA")
        body = transport.call_args.args[1]
        self.assertEqual(body["model"], "deepseek-v4-flash-vision-exp")
        self.assertEqual(body["messages"][1]["content"][1]["type"], "image_url")
        self.assertEqual(body["response_format"], {"type": "json_object"})

    def test_api_key_is_only_in_authorization_header(self):
        transport = Mock(return_value={"choices": [{"message": {"content": "{}"}}]})
        VisionClient("secret", transport).analyze("prompt", "data:image/png;base64,AAAA")
        headers = transport.call_args.args[0]
        body = transport.call_args.args[1]
        self.assertEqual(headers["Authorization"], "Bearer secret")
        self.assertNotIn("secret", repr(body))
```

- [ ] **Step 2: 运行并确认失败**

Expected: `vision_client` 尚不存在。

- [ ] **Step 3: 实现标准库 HTTP 客户端**

```python
from __future__ import annotations

import json
import urllib.request
from typing import Callable


def post_json(headers: dict[str, str], body: dict[str, object]) -> dict[str, object]:
    request = urllib.request.Request(
        "https://api.deepseek.com/chat/completions",
        data=json.dumps(body, separators=(",", ":")).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


class VisionClient:
    def __init__(self, api_key: str, transport: Callable = post_json):
        self.api_key = api_key
        self.transport = transport

    def analyze(self, prompt: str, data_url: str) -> dict[str, object]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        body = {
            "model": "deepseek-v4-flash-vision-exp",
            "messages": [
                {"role": "system", "content": "你只分析屏幕并输出 JSON，不执行工具。"},
                {"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_url, "detail": "original"}},
                ]},
            ],
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        response = self.transport(headers, body)
        content = response["choices"][0]["message"]["content"]
        return json.loads(content)
```

- [ ] **Step 4: 创建完整分析提示词**

`analysis-prompt.txt` 明确要求输出：

```json
{
  "page_type": "bios|boot_menu|installer|os|terminal|error|black|unknown",
  "visible_text": ["string"],
  "focus": "string",
  "confidence": 0.0,
  "goal": "string",
  "expected_change": "string",
  "risk": "low|medium|high",
  "actions": []
}
```

提示词必须列出允许动作和参数，禁止 shell、路径、服务名、密码绕过、BitLocker 绕过；看不清时返回空 actions。`deepseek.env.example` 只能包含：

```ini
DEEPSEEK_API_KEY=
HTTPS_PROXY=http://192.168.1.11:7897
```

- [ ] **Step 5: 运行并提交**

```bash
python -m unittest work/pi3-kvm/tests/test_vision_client.py -v
git add work/pi3-kvm/config work/pi3-kvm/src/pi3_kvm/vision_client.py work/pi3-kvm/tests/test_vision_client.py
git commit -m "feat: call DeepSeek vision with verified image payloads"
```

Expected: 测试 `OK`；仓库搜索不到真实 API key。

### Task 3: 模型输出校验与风险分级

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/plan_validator.py`
- Create: `work/pi3-kvm/tests/test_plan_validator.py`

- [ ] **Step 1: 写未知动作、低置信度和高风险测试**

```python
from unittest import TestCase

from pi3_kvm.plan_validator import PlanError, validate_analysis


class PlanValidatorTests(TestCase):
    def test_low_confidence_drops_actions(self):
        result = validate_analysis({"page_type": "bios", "confidence": 0.49, "risk": "low", "actions": [{"kind": "press", "keys": ["F2"]}]})
        self.assertEqual(result["actions"], [])

    def test_shell_is_rejected(self):
        with self.assertRaisesRegex(PlanError, "未知动作"):
            validate_analysis({"page_type": "bios", "confidence": 0.9, "risk": "low", "actions": [{"kind": "shell"}]})

    def test_iso_and_network_are_never_low_risk(self):
        result = validate_analysis({"page_type": "boot_menu", "confidence": 0.9, "risk": "low", "actions": [{"kind": "select_windows_iso"}]})
        self.assertEqual(result["risk"], "high")
```

- [ ] **Step 2: 运行并确认失败**

Expected: `plan_validator` 尚不存在。

- [ ] **Step 3: 实现二次校验**

允许动作集合必须与 `kvm-plan.schema.json` 完全一致。`confidence` 必须为 0..1 数字；低于 0.65 清空动作。含 ISO、网络、`type`、组合键 `CTRL+ALT+DELETE`、Enter 确认、BIOS 保存语义的计划强制标为 high。每批最多 32 项，`type` 最多 1024 ASCII 字符；任何未知字段或参数类型立即拒绝整个输出，不做自动修复。

核心风险提升：

```python
HIGH_RISK = {"select_windows_iso", "select_ubuntu_iso", "activate_network", "type"}


def effective_risk(actions: list[dict[str, object]], proposed: str) -> str:
    if any(action.get("kind") in HIGH_RISK for action in actions):
        return "high"
    return proposed if proposed in {"low", "medium", "high"} else "high"
```

- [ ] **Step 4: 运行并提交**

```bash
python -m unittest work/pi3-kvm/tests/test_plan_validator.py -v
git add work/pi3-kvm/src/pi3_kvm/plan_validator.py work/pi3-kvm/tests/test_plan_validator.py
git commit -m "feat: validate and risk-rank visual action plans"
```

Expected: 3 tests，`OK`。

### Task 4: 观察—审批—执行—复核状态机

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/repair_loop.py`
- Create: `work/pi3-kvm/tests/test_repair_loop.py`
- Create: `work/pi3-kvm/systemd/pi3-kvm-repair-loop.service`

- [ ] **Step 1: 写无变化三次停止和信号丢失测试**

```python
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.repair_loop import RepairLoop


class RepairLoopTests(TestCase):
    def test_no_signal_never_requests_model(self):
        capture = Mock(status=Mock(return_value={"signal": False}))
        vision = Mock()
        self.assertEqual(RepairLoop(capture, vision, Mock(), Mock()).observe_once(), "no_signal")
        vision.analyze.assert_not_called()

    def test_three_unchanged_results_stop_loop(self):
        loop = RepairLoop(Mock(), Mock(), Mock(), Mock())
        self.assertEqual(loop.record_verification(False), "retry")
        self.assertEqual(loop.record_verification(False), "retry")
        self.assertEqual(loop.record_verification(False), "stopped")
        self.assertTrue(loop.stopped)
```

- [ ] **Step 2: 运行并确认失败**

Expected: `repair_loop` 尚不存在。

- [ ] **Step 3: 实现显式状态机**

状态只允许：

```text
idle → observing → awaiting_approval → executing → verifying → idle
                                            └──────────────→ stopped
```

`observe_once`：先查信号，等待连续两帧感知哈希一致后分析截图；检测到快速变化时采 3 秒片段并转 GIF。创建计划时绑定原始捕获文件 SHA-256 与当前 Zero generation。执行后强制重新截图，比较感知哈希并让模型判断 `expected_change` 是否出现。`record_verification(False)` 累加，第三次设置 stopped；成功清零。

服务单元：

```ini
[Unit]
Description=Pi 3 visual repair loop
After=pi3-kvm-capture.service pi3-kvm-controller.service network-online.target
Requires=pi3-kvm-capture.service pi3-kvm-controller.service

[Service]
Type=simple
User=pi3-kvm
Group=pi3-kvm
EnvironmentFile=/etc/pi3-kvm/deepseek.env
Environment=PYTHONPATH=/usr/local/lib/pi3-kvm
ExecStart=/usr/bin/python3 -m pi3_kvm.repair_loop
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
ProtectHome=yes

[Install]
WantedBy=multi-user.target
```

- [ ] **Step 4: 运行并提交**

```bash
python -m unittest work/pi3-kvm/tests/test_repair_loop.py -v
git add work/pi3-kvm/src/pi3_kvm/repair_loop.py work/pi3-kvm/tests/test_repair_loop.py work/pi3-kvm/systemd/pi3-kvm-repair-loop.service
git commit -m "feat: close the visual repair feedback loop"
```

Expected: 测试 `OK`。

### Task 5: Hermes 复用技能与消息审批

**Files:**
- Create: `work/pi3-kvm/hermes/skills/visual-repair/SKILL.md`
- Create: `work/pi3-kvm/hermes/skills/visual-repair/scripts/repair-tool`
- Create: `work/pi3-kvm/tests/test_hermes_assets.py`

- [ ] **Step 1: 写权限边界测试**

```python
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class HermesAssetsTests(TestCase):
    def test_skill_uses_repairctl_only(self):
        text = (ROOT / "hermes/skills/visual-repair/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("/usr/local/bin/repairctl", text)
        self.assertNotIn("192.168.1.134", text)
        self.assertNotIn("ssh ", text)

    def test_wrapper_has_fixed_commands(self):
        text = (ROOT / "hermes/skills/visual-repair/scripts/repair-tool").read_text(encoding="utf-8")
        self.assertIn("status|screenshot|observe-5s|approve|reject|stop", text)
        self.assertNotIn("eval", text)
```

- [ ] **Step 2: 写 Hermes 技能说明**

`SKILL.md` 明确：

- “截图”“观察 5 秒”“状态”分别调用固定 `repairctl` 子命令。
- 创建计划后必须向当前飞书/微信会话发送媒体、四位编号、页面判断、完整动作、风险和 120 秒有效期。
- 只有用户消息精确匹配 `批准 [0-9]{4}` 才调用 approve；`拒绝 [0-9]{4}` 调用 reject；“停止”调用 stop。
- 用户发送新的普通消息不能隐式批准旧计划。
- Hermes 不直接 SSH、不能运行 `profilectl`、`kbdctl`、`mousectl`。

包装器固定为：

```sh
#!/bin/sh
set -eu
case "${1:-}" in
  status|screenshot|observe-5s|approve|reject|stop) exec /usr/local/bin/repairctl "$@" ;;
  *) echo 'unsupported repair command' >&2; exit 2 ;;
esac
```

- [ ] **Step 3: 运行测试并提交**

```bash
python -m unittest work/pi3-kvm/tests/test_hermes_assets.py -v
git add work/pi3-kvm/hermes work/pi3-kvm/tests/test_hermes_assets.py
git commit -m "feat: add constrained Hermes visual repair skill"
```

Expected: 测试 `OK`。

### Task 6: Zero KEY2 本地审批同步

**Files:**
- Modify: `work/pi3-kvm/src/pi3_kvm/controller_server.py`
- Modify: `work/zero-kbd/src/panel_service.py`
- Modify: `work/zero-kbd/src/kvmctl-ssh`
- Modify: `work/pi3-kvm/tests/test_controller.py`
- Modify: `work/zero-kbd/tests/test_panel_model.py`

- [x] **Step 1: 写 pending plan 同步测试**

控制器创建计划后通过受限 SSH 发送只含 `plan_id`、`expires_at`、`goal`、`risk` 的 `announce` 请求；不得包含 API key 或聊天凭据。Zero 写 `/run/zero-kvm/pending-plan.json`，面板读取并显示。

测试断言：过期 announce 不显示；KEY2 不足 1.5 秒不批准；长按只写一次 `/run/zero-kvm/local-approval.json`；plan ID 变化后旧批准无效。

- [x] **Step 2: 实现受限 announce/poll**

forced-command JSON 顶层增加固定 `operation`：

```text
execute
announce
poll_local_approval
emergency_release
status
update_peer_status
```

每种 operation 使用独立字段白名单。`poll_local_approval` 成功读取后用 `os.replace` 将记录移到 consumed 文件，保证只能消费一次。Pi 3 每秒最多轮询一次；取到批准后仍调用 ApprovalStore 的 `approve(plan_id, "local_key2")`，由同一状态机判断过期和状态变化。

`update_peer_status` 只接受 `pi3`、`hermes`、`internet` 三个布尔值和 Unix 时间戳，原子写入 `/run/zero-kvm/peer-status.json`；超过 15 秒未更新时面板将三项显示为离线。Phase 3 的状态生成器同时读取 `/sys/class/net/usb0/statistics/rx_bytes`、`tx_bytes` 和 dnsmasq lease，提供目标 USB 地址与累计流量。

Pi 3 的 `ZeroClient` 对应增加三个固定封装，不接受调用方传 operation 字符串：

```python
def announce(self, summary: dict[str, object]) -> dict[str, object]:
    return self._request({"operation": "announce", "summary": summary})

def poll_local_approval(self) -> dict[str, object]:
    return self._request({"operation": "poll_local_approval"})

def update_peer_status(self, pi3: bool, hermes: bool, internet: bool, timestamp: int) -> dict[str, object]:
    return self._request({"operation": "update_peer_status", "pi3": pi3, "hermes": hermes, "internet": internet, "timestamp": timestamp})
```

- [x] **Step 3: 回归并提交**

```bash
python -m unittest discover -s work/zero-kbd/tests -p "test_*.py" -v
python -m unittest discover -s work/pi3-kvm/tests -p "test_*.py" -v
git add work/zero-kbd work/pi3-kvm
git commit -m "feat: approve KVM plans from the Zero panel"
```

Expected: 所有测试 `OK`，本地批准和远程批准都只能成功一次。

### Task 7: 部署、真实 API 合约测试和端到端验收

**Files:**
- Create on Pi 3: `/etc/pi3-kvm/deepseek.env`
- Deploy Hermes skill and Pi 3 services
- Create: `docs/hardware/ai-kvm-e2e-status.md`

- [x] **Step 1: 安装 API 配置且不打印密钥**

```bash
sudo install -d -o root -g pi3-kvm -m 0750 /etc/pi3-kvm
sudo install -o root -g pi3-kvm -m 0640 /dev/null /etc/pi3-kvm/deepseek.env
sudoedit /etc/pi3-kvm/deepseek.env
```

文件包含 `DEEPSEEK_API_KEY`、`HTTPS_PROXY=http://192.168.1.11:7897`；任何验证命令不得 `cat` 该文件。

- [x] **Step 2: 做一张截图的真实 API 合约测试**

调用 vision client 分析一张不含秘密的测试截图。

Expected: HTTP 200，返回合法 JSON；模型名与配置一致，日志中没有 Authorization 值。

- [x] **Step 3: 做动态片段合约测试**

采集 3 秒 MP4，转换为不超过 32 MiB 的 GIF 后提交。

Expected: HTTP 200，模型能按时间顺序描述变化；本地 MP4 不上传。若 GIF 超限，则改用最多 12 张等间隔 JPEG 作为同一 user message 的多个 `image_url` block。

- [ ] **Step 4: 配置 Hermes 飞书和微信**

复用已经验证的 Hermes 渠道凭据，将 `visual-repair` 安装到 Pi 3 的 Hermes skills 目录。不得从 Zero 的 PicoClaw Web UI 导出或提交凭据；凭据仅放在 Hermes 自身受限配置中。

Expected: 两个渠道分别能收到状态和截图；一个渠道掉线不影响另一个或 KEY2。

- [ ] **Step 5: 端到端低风险验收**

目标电脑停在 BIOS/启动菜单，不保存设置。请求观察，批准一组方向键或 F2 操作。

Expected: 收到带媒体和计划编号的消息；未批准无动作；批准后 Zero 执行一次；Pi 3 返回操作后截图和是否达到预期。

- [ ] **Step 6: 高风险和失败验收**

测试 ISO 切换审批、计划过期、媒体变化、Zero generation 变化、相同编号重放、连续三次无变化、KEY3 紧急停止。

Expected: 只有明确批准且上下文未变化的计划执行；失败条件全部停止并回 SAFE。

- [x] **Step 7: 资源验收**

```bash
# Pi 3
systemd-cgtop --iterations=1 --depth=2
free -h
df -h /

# Zero
systemd-cgtop --iterations=1 --depth=2
free -h
df -h /
```

Expected: 记录实测 CPU、RSS、剩余内存和磁盘；不写估算值。Hermes 空闲时 Zero 不运行视觉模型或视频编码。

- [ ] **Step 8: 记录结果并提交**

```bash
git add docs/hardware/ai-kvm-e2e-status.md
git commit -m "docs: record AI KVM end-to-end acceptance"
```
