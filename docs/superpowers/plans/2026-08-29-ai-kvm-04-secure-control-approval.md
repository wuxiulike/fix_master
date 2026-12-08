# Secure KVM Control and Approval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立 Pi 3 到 Zero 的受限执行通道和一次性审批状态机，确保未批准、过期、篡改或重放的计划不会产生键鼠/USB动作。

**Architecture:** Pi 3 审批控制器是唯一持有受限 SSH 私钥的进程；Zero 的公钥条目强制执行 `kvmctl-ssh`，不提供 shell。计划在 Pi 3 SQLite 中保存，批准后才发送；Zero 再校验动作白名单、状态 generation、过期时间和 plan ID，并持久记录已执行 ID 防重放。

**Tech Stack:** Python 3、SQLite、JSON Schema、OpenSSH forced command、Unix socket、systemd、`unittest`

---

## 文件结构

- Create: `work/shared/protocol/kvm-plan.schema.json` — 版本化计划协议。
- Create: `work/shared/test-vectors/plan-valid.json`, `plan-expired.json`, `plan-invalid-action.json`。
- Create: `work/zero-kbd/src/kvm_executor.py` — Zero 校验和本地执行。
- Create: `work/zero-kbd/src/kvmctl-ssh` — forced-command 入口。
- Create: `work/zero-kbd/systemd/zero-kvm-executor.service` — 本地执行服务。
- Create: `work/zero-kbd/tests/test_kvm_executor.py`, `test_kvm_ssh_assets.py`。
- Create: `work/pi3-kvm/src/pi3_kvm/approval.py` — 计划生命周期和 SQLite。
- Create: `work/pi3-kvm/src/pi3_kvm/zero_client.py` — 固定 SSH 调用。
- Create: `work/pi3-kvm/src/pi3_kvm/controller_server.py` — 本地审批 API。
- Create: `work/pi3-kvm/bin/repairctl` — 人工审批客户端。
- Create: `work/pi3-kvm/systemd/pi3-kvm-controller.service`。
- Create: `work/pi3-kvm/tests/test_approval.py`, `test_zero_client.py`, `test_controller.py`。

### Task 1: 固定协议与测试向量

**Files:**
- Create: `work/shared/protocol/kvm-plan.schema.json`
- Create: `work/shared/test-vectors/plan-valid.json`
- Create: `work/shared/test-vectors/plan-expired.json`
- Create: `work/shared/test-vectors/plan-invalid-action.json`

- [ ] **Step 1: 创建协议 Schema**

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "urn:wuxiu:zero-kvm:plan:v1",
  "type": "object",
  "additionalProperties": false,
  "required": ["version", "plan_id", "created_at", "expires_at", "media_sha256", "state_generation", "actions"],
  "properties": {
    "version": {"const": 1},
    "plan_id": {"type": "string", "pattern": "^[0-9]{4}$"},
    "created_at": {"type": "integer", "minimum": 0},
    "expires_at": {"type": "integer", "minimum": 0},
    "media_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
    "state_generation": {"type": "integer", "minimum": 1},
    "actions": {
      "type": "array",
      "minItems": 1,
      "maxItems": 32,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["kind"],
        "properties": {
          "kind": {"enum": ["press", "combo", "type", "mouse_move", "mouse_click", "mouse_scroll", "select_windows_iso", "select_ubuntu_iso", "activate_network", "activate_safe_keyboard", "release_all"]},
          "keys": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "string", "maxLength": 24}},
          "text": {"type": "string", "maxLength": 1024},
          "mode": {"enum": ["relative", "absolute"]},
          "x": {"type": "integer", "minimum": -32767, "maximum": 32767},
          "y": {"type": "integer", "minimum": -32767, "maximum": 32767},
          "button": {"enum": ["left", "right", "middle"]},
          "amount": {"type": "integer", "minimum": -127, "maximum": 127},
          "target": {"enum": ["windows", "linux"]}
        }
      }
    }
  }
}
```

- [ ] **Step 2: 创建三个固定向量**

有效向量：

```json
{"version":1,"plan_id":"4821","created_at":1787961600,"expires_at":1787961720,"media_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","state_generation":1,"actions":[{"kind":"press","keys":["F2"]},{"kind":"release_all"}]}
```

过期向量只将 `expires_at` 改为 `1`；非法动作向量只将第一项改为 `{"kind":"shell","text":"id"}`。

- [ ] **Step 3: 用 Python 标准 JSON 解析做基本校验**

Run:

```powershell
python -m json.tool work/shared/protocol/kvm-plan.schema.json > $null
Get-ChildItem work/shared/test-vectors/*.json | ForEach-Object { python -m json.tool $_.FullName > $null }
```

Expected: 全部退出码为 0。

- [ ] **Step 4: 提交**

```bash
git add work/shared
git commit -m "feat: define versioned KVM plan protocol"
```

### Task 2: Zero 计划校验与动作映射

**Files:**
- Create: `work/zero-kbd/src/kvm_executor.py`
- Create: `work/zero-kbd/tests/test_kvm_executor.py`

- [ ] **Step 1: 写过期、状态、重放和动作测试**

```python
import json
from unittest import TestCase
from unittest.mock import Mock

from kvm_executor import ExecutionError, Executor

VALID = {
    "version": 1,
    "plan_id": "4821",
    "created_at": 1000,
    "expires_at": 1120,
    "media_sha256": "a" * 64,
    "state_generation": 7,
    "actions": [{"kind": "press", "keys": ["F2"]}],
}


class ExecutorTests(TestCase):
    def test_unexpired_matching_plan_executes_fixed_argv(self):
        run = Mock(return_value=Mock(returncode=0, stderr=""))
        executor = Executor(run, generation=lambda: 7, was_used=lambda _: False, mark_used=Mock(), now=lambda: 1100)
        executor.execute(VALID)
        run.assert_called_once_with(["/usr/local/bin/kbdctl", "press", "F2"], timeout=10, capture_output=True, text=True, check=False)

    def test_expired_plan_is_rejected_without_action(self):
        run = Mock()
        executor = Executor(run, generation=lambda: 7, was_used=lambda _: False, mark_used=Mock(), now=lambda: 1121)
        with self.assertRaisesRegex(ExecutionError, "过期"):
            executor.execute(VALID)
        run.assert_not_called()

    def test_generation_mismatch_is_rejected(self):
        executor = Executor(Mock(), generation=lambda: 8, was_used=lambda _: False, mark_used=Mock(), now=lambda: 1100)
        with self.assertRaisesRegex(ExecutionError, "状态已变化"):
            executor.execute(VALID)

    def test_replay_is_rejected(self):
        executor = Executor(Mock(), generation=lambda: 7, was_used=lambda _: True, mark_used=Mock(), now=lambda: 1100)
        with self.assertRaisesRegex(ExecutionError, "已执行"):
            executor.execute(VALID)

    def test_shell_action_is_rejected(self):
        plan = {**VALID, "actions": [{"kind": "shell", "text": "id"}]}
        with self.assertRaisesRegex(ExecutionError, "未知动作"):
            Executor(Mock(), lambda: 7, lambda _: False, Mock(), lambda: 1100).execute(plan)

    def test_action_with_unrelated_field_is_rejected(self):
        plan = {**VALID, "actions": [{"kind": "press", "keys": ["F2"], "text": "ignored"}]}
        with self.assertRaisesRegex(ExecutionError, "动作字段"):
            Executor(Mock(), lambda: 7, lambda _: False, Mock(), lambda: 1100).execute(plan)
```

- [ ] **Step 2: 运行并确认失败**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest work/zero-kbd/tests/test_kvm_executor.py -v
```

Expected: `kvm_executor` 尚不存在。

- [ ] **Step 3: 实现固定 argv 映射**

```python
from __future__ import annotations

import re
import subprocess
import time
from typing import Callable


class ExecutionError(RuntimeError):
    pass


class Executor:
    def __init__(self, run=subprocess.run, generation: Callable[[], int] | None = None,
                 was_used: Callable[[str], bool] | None = None,
                 mark_used: Callable[[str], None] | None = None,
                 now: Callable[[], int] | None = None):
        self.run = run
        self.generation = generation or (lambda: 1)
        self.was_used = was_used or (lambda _: False)
        self.mark_used = mark_used or (lambda _: None)
        self.now = now or (lambda: int(time.time()))

    def _argv(self, action: dict[str, object]) -> list[str]:
        kind = action.get("kind")
        fields = {
            "press": {"kind", "keys"}, "combo": {"kind", "keys"},
            "type": {"kind", "text"}, "mouse_move": {"kind", "mode", "x", "y"},
            "mouse_click": {"kind", "button"}, "mouse_scroll": {"kind", "amount"},
            "select_windows_iso": {"kind"}, "select_ubuntu_iso": {"kind"},
            "activate_network": {"kind", "target"}, "activate_safe_keyboard": {"kind"},
            "release_all": {"kind"},
        }
        if kind not in fields:
            raise ExecutionError(f"未知动作: {kind!r}")
        extra = set(action) - fields[kind]
        if extra:
            raise ExecutionError(f"不允许的动作字段: {sorted(extra)}")
        if kind == "press":
            keys = action.get("keys")
            if not isinstance(keys, list) or len(keys) != 1 or not isinstance(keys[0], str):
                raise ExecutionError("press 参数无效")
            return ["/usr/local/bin/kbdctl", "press", keys[0]]
        if kind == "combo":
            keys = action.get("keys")
            if not isinstance(keys, list) or not keys or not all(isinstance(key, str) for key in keys):
                raise ExecutionError("combo 参数无效")
            return ["/usr/local/bin/kbdctl", "combo", *keys]
        if kind == "type":
            text = action.get("text")
            if not isinstance(text, str) or len(text) > 1024:
                raise ExecutionError("type 参数无效")
            return ["/usr/local/bin/kbdctl", "type", text]
        if kind == "mouse_move":
            mode, x, y = action.get("mode"), action.get("x"), action.get("y")
            if mode not in {"relative", "absolute"} or not isinstance(x, int) or not isinstance(y, int):
                raise ExecutionError("mouse_move 参数无效")
            return ["/usr/local/bin/mousectl", "move", str(mode), str(x), str(y)]
        if kind == "mouse_click" and action.get("button") in {"left", "right", "middle"}:
            return ["/usr/local/bin/mousectl", "click", str(action["button"])]
        if kind == "mouse_scroll" and isinstance(action.get("amount"), int):
            return ["/usr/local/bin/mousectl", "scroll", str(action["amount"])]
        profiles = {
            "select_windows_iso": ["/usr/local/bin/profilectl", "windows-iso"],
            "select_ubuntu_iso": ["/usr/local/bin/profilectl", "ubuntu-iso"],
            "activate_safe_keyboard": ["/usr/local/bin/profilectl", "safe"],
            "release_all": ["/usr/local/sbin/kvm-release-all"],
        }
        if kind == "activate_network" and action.get("target") in {"windows", "linux"}:
            return ["/usr/local/bin/profilectl", f"os-link-{action['target']}"]
        if kind in profiles:
            return profiles[kind]
        raise ExecutionError(f"未知动作: {kind!r}")

    def execute(self, plan: dict[str, object]) -> None:
        plan_fields = {"version", "plan_id", "created_at", "expires_at", "media_sha256", "state_generation", "actions"}
        if set(plan) != plan_fields or plan.get("version") != 1:
            raise ExecutionError("计划版本或字段无效")
        plan_id = plan.get("plan_id")
        if not isinstance(plan_id, str) or re.fullmatch(r"[0-9]{4}", plan_id) is None:
            raise ExecutionError("plan_id 无效")
        created_at, expires_at = plan.get("created_at"), plan.get("expires_at")
        if any(not isinstance(value, int) or isinstance(value, bool) for value in (created_at, expires_at)):
            raise ExecutionError("计划时间无效")
        media_sha256 = plan.get("media_sha256")
        if not isinstance(media_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", media_sha256) is None:
            raise ExecutionError("media_sha256 无效")
        if not isinstance(plan.get("state_generation"), int) or isinstance(plan.get("state_generation"), bool):
            raise ExecutionError("state_generation 无效")
        if self.was_used(plan_id):
            raise ExecutionError("计划已执行")
        if expires_at < self.now():
            raise ExecutionError("计划已过期")
        if plan.get("state_generation") != self.generation():
            raise ExecutionError("设备状态已变化")
        actions = plan.get("actions")
        if not isinstance(actions, list) or not 1 <= len(actions) <= 32:
            raise ExecutionError("actions 无效")
        argv_list = [self._argv(action) for action in actions if isinstance(action, dict)]
        if len(argv_list) != len(actions):
            raise ExecutionError("动作必须是对象")
        self.mark_used(plan_id)
        for argv in argv_list:
            result = self.run(argv, timeout=10, capture_output=True, text=True, check=False)
            if result.returncode != 0:
                self.run(["/usr/local/sbin/kvm-release-all"], timeout=10, capture_output=True, text=True, check=False)
                raise ExecutionError(result.stderr.strip() or "动作执行失败")
```

`release_all` 调用 Phase 2 已验收的 `/usr/local/sbin/kvm-release-all`，同时释放键盘和两个鼠标接口；不能把 ESC 当作键盘释放。

- [ ] **Step 4: 运行并提交**

Run: `python -m unittest work/zero-kbd/tests/test_kvm_executor.py -v`

Expected: 5 tests，`OK`。

```bash
git add work/zero-kbd/src/kvm_executor.py work/zero-kbd/tests/test_kvm_executor.py
git commit -m "feat: enforce allowlisted KVM plans on Zero"
```

### Task 3: forced-command SSH 和持久防重放

**Files:**
- Create: `work/zero-kbd/src/kvmctl-ssh`
- Create: `work/zero-kbd/systemd/zero-kvm-executor.service`
- Create: `work/zero-kbd/tests/test_kvm_ssh_assets.py`

- [ ] **Step 1: 写安全资产测试**

```python
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class ForcedSshTests(TestCase):
    def test_original_command_must_equal_request(self):
        text = (ROOT / "src/kvmctl-ssh").read_text(encoding="utf-8")
        self.assertIn('SSH_ORIGINAL_COMMAND:-', text)
        self.assertIn('!= "request"', text)
        self.assertNotIn("shell=True", text)

    def test_executor_uses_persistent_state_directory(self):
        text = (ROOT / "systemd/zero-kvm-executor.service").read_text(encoding="utf-8")
        self.assertIn("StateDirectory=zero-kvm", text)
        self.assertIn("NoNewPrivileges=yes", text)
```

- [ ] **Step 2: 实现 forced-command 入口**

```python
#!/usr/bin/python3
import json
import os
import socket
import sys

if os.environ.get("SSH_ORIGINAL_COMMAND", "") != "request":
    print(json.dumps({"ok": False, "error": "only request is allowed"}))
    raise SystemExit(2)
raw = sys.stdin.buffer.readline(65537)
if not raw.endswith(b"\n") or len(raw) > 65536:
    print(json.dumps({"ok": False, "error": "invalid request size"}))
    raise SystemExit(2)
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
    client.connect("/run/zero-kvm/executor.sock")
    client.sendall(raw)
    response = client.makefile("rb").readline(65537)
sys.stdout.buffer.write(response)
raise SystemExit(0 if json.loads(response).get("ok") else 1)
```

- [ ] **Step 3: 实现本地 executor 服务和 SQLite 防重放**

服务只接受 `{"operation":"execute","plan":{...}}`、`{"operation":"emergency_release"}` 和 `{"operation":"status"}` 三种顶层请求，每种请求拒绝额外字段。`execute` 调用上一步的 Executor；`emergency_release` 调用固定 `/usr/local/sbin/kvm-release-all` 并切换 SAFE；`status` 只读取状态文件。服务在第一个动作之前将已领取的 `plan_id` 与时间写入 `/var/lib/zero-kvm/executed.sqlite3`，即使中途失败也不允许自动重放；表定义固定为：

```sql
CREATE TABLE IF NOT EXISTS executed_plan (
  plan_id TEXT PRIMARY KEY,
  executed_at INTEGER NOT NULL
);
```

在一个 `BEGIN IMMEDIATE` 事务中 `INSERT` 并提交后才执行第一个动作；主键冲突视为重放。计划有效期固定 120 秒，因此可在服务启动时删除超过 30 天的旧记录；清理不能发生在计划校验和执行之间。Pi 3 生成编号时查询自身 ApprovalStore 的近 30 天记录并避开占用编号；如果 10,000 个编号全部占用则停止创建计划。Unix socket mode `0660`、group `zero-kvm-remote`。

```ini
[Unit]
Description=Zero constrained KVM executor
After=zero-kvm-gadget.service zero-kbd.service zero-mouse.service
Requires=zero-kvm-gadget.service zero-kbd.service zero-mouse.service

[Service]
Type=simple
User=root
Group=root
RuntimeDirectory=zero-kvm
StateDirectory=zero-kvm
ExecStart=/usr/bin/python3 /usr/local/lib/zero-kbd/kvm_executor.py --serve
Restart=on-failure
RestartSec=2
NoNewPrivileges=yes
ProtectHome=yes

[Install]
WantedBy=multi-user.target
```

- [ ] **Step 4: 运行测试并提交**

```bash
python -m unittest discover -s work/zero-kbd/tests -p "test_*.py" -v
git add work/zero-kbd
git commit -m "feat: restrict Zero remote control with forced SSH"
```

Expected: 测试 `OK`，入口不执行 `SSH_ORIGINAL_COMMAND` 内容。

### Task 4: Pi 3 一次性审批状态机

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/approval.py`
- Create: `work/pi3-kvm/tests/test_approval.py`

- [ ] **Step 1: 写状态转换测试**

```python
import tempfile
from pathlib import Path
from unittest import TestCase

from pi3_kvm.approval import ApprovalError, ApprovalStore


class ApprovalStoreTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ApprovalStore(Path(self.temp.name) / "approval.sqlite3", now=lambda: 1100)

    def tearDown(self):
        self.temp.cleanup()

    def test_plan_can_be_approved_once(self):
        self.store.create("4821", "a" * 64, 7, [{"kind": "press", "keys": ["F2"]}], expires_at=1120)
        plan = self.store.approve("4821", "feishu")
        self.assertEqual(plan["approved_by"], "feishu")
        with self.assertRaisesRegex(ApprovalError, "不是等待状态"):
            self.store.approve("4821", "weixin")

    def test_expired_plan_cannot_be_approved(self):
        self.store.create("4821", "a" * 64, 7, [{"kind": "press", "keys": ["F2"]}], expires_at=1099)
        with self.assertRaisesRegex(ApprovalError, "过期"):
            self.store.approve("4821", "feishu")

    def test_media_or_generation_change_invalidates_plan(self):
        self.store.create("4821", "a" * 64, 7, [{"kind": "press", "keys": ["F2"]}], expires_at=1120)
        with self.assertRaisesRegex(ApprovalError, "上下文已变化"):
            self.store.claim_for_execution("4821", "b" * 64, 7)
```

- [ ] **Step 2: 运行并确认失败**

Run:

```powershell
$env:PYTHONPATH='work/pi3-kvm/src'
python -m unittest work/pi3-kvm/tests/test_approval.py -v
```

Expected: `approval` 模块尚不存在。

- [ ] **Step 3: 实现 SQLite 状态机**

数据库表固定包含：

```sql
CREATE TABLE plan (
  plan_id TEXT PRIMARY KEY,
  media_sha256 TEXT NOT NULL,
  state_generation INTEGER NOT NULL,
  actions_json TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('pending','approved','executing','executed','rejected','failed')),
  approved_by TEXT,
  approved_at INTEGER,
  result_json TEXT
);
```

所有转换使用 `BEGIN IMMEDIATE` 和带旧状态的 `UPDATE ... WHERE status=?`；受影响行数不是 1 即失败。`approve` 只允许 `pending→approved`，`claim_for_execution` 同时核对媒体哈希、generation 和未过期后执行 `approved→executing`，结果只能 `executing→executed|failed`。

该 `plan` 表同时作为持久审计记录：保留媒体 SHA-256、完整动作 JSON、批准来源、批准时间和执行结果，但不写捕获媒体内容、API key、SSH 私钥或消息渠道凭据。`repairctl status PLAN_ID` 从此表读取，不从日志文本反推状态。

- [ ] **Step 4: 运行并提交**

```bash
python -m unittest work/pi3-kvm/tests/test_approval.py -v
git add work/pi3-kvm/src/pi3_kvm/approval.py work/pi3-kvm/tests/test_approval.py
git commit -m "feat: add one-time approval state machine"
```

Expected: 测试 `OK`。

### Task 5: 固定 SSH 客户端与控制器 API

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/zero_client.py`
- Create: `work/pi3-kvm/src/pi3_kvm/controller_server.py`
- Create: `work/pi3-kvm/bin/repairctl`
- Create: `work/pi3-kvm/systemd/pi3-kvm-controller.service`
- Create: `work/pi3-kvm/tests/test_zero_client.py`
- Create: `work/pi3-kvm/tests/test_controller.py`

- [ ] **Step 1: 写固定 SSH argv 测试**

```python
import json
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.zero_client import ZeroClient


class ZeroClientTests(TestCase):
    def test_ssh_target_and_command_are_fixed(self):
        run = Mock(return_value=Mock(returncode=0, stdout='{"ok":true}\n', stderr=""))
        client = ZeroClient("/var/lib/pi3-kvm/keys/zero_executor", run)
        client.execute({"version": 1})
        argv = run.call_args.args[0]
        self.assertEqual(argv[-2:], ["zero-kvm@192.168.1.134", "request"])
        self.assertNotIn("shell=True", repr(run.call_args))
        self.assertEqual(json.loads(run.call_args.kwargs["input"]), {"operation": "execute", "plan": {"version": 1}})
```

- [ ] **Step 2: 实现客户端**

```python
from __future__ import annotations

import json
import subprocess


class ZeroClient:
    def __init__(self, identity: str, run=subprocess.run):
        self.identity = identity
        self.run = run

    def _request(self, envelope: dict[str, object]) -> dict[str, object]:
        argv = [
            "/usr/bin/ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
            "-o", "StrictHostKeyChecking=yes", "-i", self.identity,
            "zero-kvm@192.168.1.134", "request",
        ]
        payload = json.dumps(envelope, separators=(",", ":")).encode("utf-8") + b"\n"
        result = self.run(argv, input=payload, capture_output=True, timeout=30, check=False)
        response = json.loads(result.stdout)
        if result.returncode != 0 or not response.get("ok"):
            raise RuntimeError(response.get("error") or result.stderr.decode("utf-8", "replace"))
        return response

    def execute(self, plan: dict[str, object]) -> dict[str, object]:
        return self._request({"operation": "execute", "plan": plan})

    def emergency_release(self) -> dict[str, object]:
        return self._request({"operation": "emergency_release"})

    def status(self) -> dict[str, object]:
        return self._request({"operation": "status"})
```

- [ ] **Step 3: 实现控制器 socket**

`controller_server.py` 只接受：

```text
create_plan(media_sha256, state_generation, actions)
approve(plan_id, source)
reject(plan_id, source)
execute(plan_id, current_media_sha256, current_state_generation)
status(plan_id)
stop
```

`source` 只允许 `feishu`、`weixin`、`local_key2`、`repairctl`。`stop` 不走计划，立即调用 Zero 的固定 `release_all` 紧急请求并使所有 pending/approved 计划变为 rejected。服务 socket 为 `/run/pi3-kvm/controller.sock`，mode `0660`。

- [ ] **Step 4: 创建服务与客户端，运行全部 Pi 3 测试**

服务单元使用 `StateDirectory=pi3-kvm`、`RuntimeDirectory=pi3-kvm`、`NoNewPrivileges=yes`、`ProtectHome=yes`；私钥路径固定为 `/var/lib/pi3-kvm/keys/zero_executor`，权限 `0600`。

Run: `python -m unittest discover -s work/pi3-kvm/tests -p "test_*.py" -v`

Expected: 全部测试 `OK`。

- [ ] **Step 5: 提交**

```bash
git add work/pi3-kvm
git commit -m "feat: approve and dispatch constrained KVM plans"
```

### Task 6: 密钥部署与安全验收

**Files:**
- Create on Pi 3: `/var/lib/pi3-kvm/keys/zero_executor`
- Modify on Zero: `/home/zero-kvm/.ssh/authorized_keys`
- Create: `docs/hardware/kvm-secure-control-status.md`

- [ ] **Step 1: 创建专用 Zero 账户和 Pi 3 密钥**

```bash
# Zero；账户必须有可执行 shell 才能由 sshd 运行 forced command，实际权限由 authorized_keys 的 restrict+command 收紧
sudo useradd --system --create-home --shell /bin/sh --groups zero-kvm-remote zero-kvm

# Pi 3
sudo install -d -o pi3-kvm -g pi3-kvm -m 0700 /var/lib/pi3-kvm/keys
sudo -u pi3-kvm ssh-keygen -t ed25519 -N '' -f /var/lib/pi3-kvm/keys/zero_executor
```

Expected: 私钥 `0600`，公钥可读；不复用用户登录密钥。

- [ ] **Step 2: 安装 forced-command 公钥**

通过现有管理员 SSH 连接复制实际公钥并安装；命令不包含手工占位符，`sudo` 需要时在分配的终端内输入密码：

```bash
# Pi 3
scp /var/lib/pi3-kvm/keys/zero_executor.pub wuxiu@192.168.1.134:/tmp/pi3-kvm-zero-executor.pub
ssh -t wuxiu@192.168.1.134 'sudo install -d -o zero-kvm -g zero-kvm -m 0700 /home/zero-kvm/.ssh; { printf '\''restrict,command="/usr/local/sbin/kvmctl-ssh" '\''; cat /tmp/pi3-kvm-zero-executor.pub; } | sudo tee /home/zero-kvm/.ssh/authorized_keys >/dev/null; sudo chown zero-kvm:zero-kvm /home/zero-kvm/.ssh/authorized_keys; sudo chmod 0600 /home/zero-kvm/.ssh/authorized_keys; rm /tmp/pi3-kvm-zero-executor.pub'
```

Expected: `authorized_keys` 只有一行，包含 `restrict` 和固定 command；不包含密码。

- [ ] **Step 3: 验证任意命令和转发被拒绝**

```bash
sudo -u pi3-kvm ssh -T -i /var/lib/pi3-kvm/keys/zero_executor zero-kvm@192.168.1.134 id
sudo -u pi3-kvm ssh -T -N -L 9999:127.0.0.1:22 -i /var/lib/pi3-kvm/keys/zero_executor zero-kvm@192.168.1.134
```

Expected: `id` 不执行；端口转发被拒绝。

- [ ] **Step 4: 验证未批准、过期、篡改与重放**

依次提交共享测试向量和一个已批准有效计划。

Expected: 前三类不产生 HID/USB动作；有效计划只执行一次；重复发送相同 plan ID 被 Zero 拒绝。

- [ ] **Step 5: 验证 KEY3 紧急停止**

执行长按/移动动作组期间长按 KEY3 1.5 秒。

Expected: 键盘和两个鼠标接口立即收到零报告；Zero 恢复 SAFE；控制器拒绝所有旧计划。

- [ ] **Step 6: 记录并提交**

```bash
git add docs/hardware/kvm-secure-control-status.md
git commit -m "docs: record constrained KVM control acceptance"
```
