# AI KVM 全自动任务控制台 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 Pi 3B 上实现一次任务授权、自动计划批准、网页一体化控制台、微信/飞书可信授权命令，并移除 Zero KEY2 的远程计划批准职责。

**Architecture:** 新增一个仅使用 Python 标准库的 `pi3-kvm-task-console` 进程，内部包含 task store、task policy、HTTP/SSE 控制台和按角色隔离的 Unix socket。repair-controller 只在 task-policy 证明任务、目标和动作范围仍有效时原子创建已批准计划；Hermes 模型不能授权，飞书/微信授权由 `agent:start` 原始消息钩子以真实平台身份写入 task-service。

**Tech Stack:** Python 3.13 标准库、SQLite、Unix domain sockets、`http.server`、SSE、原生 HTML/CSS/JavaScript、systemd、Hermes hooks/MCP、现有 unittest 测试套件。

---

## 实施边界与文件结构

新增文件：

- `work/pi3-kvm/src/pi3_kvm/task_store.py`：任务、owner、配对、会话、授权、事件和消息去重的唯一持久化实现。
- `work/pi3-kvm/src/pi3_kvm/task_policy.py`：纯函数范围校验和高风险规则。
- `work/pi3-kvm/src/pi3_kvm/task_protocol.py`：四类 Unix socket 的严格请求字段、客户端和服务端分发。
- `work/pi3-kvm/src/pi3_kvm/task_console.py`：一个进程承载 role-separated sockets、HTTP/SSE 和静态资源。
- `work/pi3-kvm/bin/kvm-taskctl`：root 本地配对码、任务和会话维护命令。
- `work/pi3-kvm/systemd/pi3-kvm-task-console.service`：最小权限常驻服务。
- `work/pi3-kvm/systemd/pi3-kvm-task-{policy,agent,channel,admin}.socket`：由 systemd 以不同组和 `0660` 模式预创建四个角色 socket。
- `work/pi3-kvm/config/task-console.env.example`：绑定地址、端口、管理 CIDR 和保留期。
- `work/pi3-kvm/web/index.html`、`app.js`、`style.css`：A 方案一体化指挥台。
- `work/pi3-kvm/hermes/hooks/kvm-task-control/HOOK.yaml`、`handler.py`：模型运行前的可信消息命令解析。
- `work/pi3-kvm/tests/test_task_store.py`、`test_task_policy.py`、`test_task_protocol.py`、`test_task_console.py`、`test_task_assets.py`：新模块测试。

修改文件：

- `work/pi3-kvm/src/pi3_kvm/approval.py`：计划表迁移和任务策略原子批准。
- `work/pi3-kvm/src/pi3_kvm/controller_server.py`：创建计划时绑定 task policy；产品路径不轮询 KEY2。
- `work/pi3-kvm/src/pi3_kvm/plan_validator.py`：增加 `operation_class` 和 `target_resources`。
- `work/pi3-kvm/src/pi3_kvm/repair_loop.py`：只在活动任务内观察、自动执行已策略批准计划、记录事件。
- `work/pi3-kvm/src/pi3_kvm/hermes_tool_server.py`：增加任务草稿和只读任务状态工具，不增加授权工具。
- `work/pi3-kvm/bin/configure-hermes-kvm-tools`：注册新工具但保持危险工具集禁用。
- `work/pi3-kvm/hermes/skills/visual-repair/SKILL.md`：任务级授权流程和文字命令。
- `work/pi3-kvm/install-secure-control.sh`、systemd assets、安装测试：部署用户、组、目录、hook 和网页资源。
- `work/zero-kbd/src/panel_model.py`、`panel_service.py` 及测试：删除远程计划批准 UI/分支，保留本机 profile 确认和 KEY3。
- `docs/hardware/ai-kvm-e2e-status.md`、操作手册：记录迁移与验收。

首版不引入 aiohttp、FastAPI、WebSocket 库或前端框架。HTTP 事件使用 SSE，KVM 画面每 2 秒刷新一次。

### Task 1: 建立任务状态机与 SQLite 存储

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/task_store.py`
- Create: `work/pi3-kvm/tests/test_task_store.py`

- [ ] **Step 1: 写任务创建、状态转移和空闲失效的失败测试**

```python
class TaskStoreTests(TestCase):
    def test_authorized_task_expires_after_thirty_idle_minutes(self):
        task = self.store.create_task(
            target_id="desktop-z690",
            goal="修复启动；失败时重装 Ubuntu",
            scope={"capabilities": ["hid", "boot"], "allowed_targets": [], "protected_targets": []},
        )
        self.store.authorize_task(task["task_id"], "owner-1", "web")
        self.now_value += 1800
        expired = self.store.active_task()
        self.assertIsNone(expired)
        self.assertEqual(self.store.get_task(task["task_id"])["state"], "expired")

    def test_target_change_revokes_authorization(self):
        task = self._authorized_task()
        self.store.bind_target(task["task_id"], "different-target")
        self.assertEqual(self.store.get_task(task["task_id"])["state"], "stopped")
```

- [ ] **Step 2: 运行测试并确认因模块缺失失败**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_store.py' -v`

Expected: `ModuleNotFoundError: No module named 'pi3_kvm.task_store'`。

- [ ] **Step 3: 实现固定 schema 与事务性状态转移**

`task_store.py` 必须定义以下固定状态和 capability：

```python
TASK_STATES = {
    "draft", "awaiting_authorization", "running", "paused",
    "completed", "rejected", "expired", "stopped",
}
CAPABILITIES = {
    "hid", "bios", "boot", "usb_profile", "usb_network",
    "system_install", "disk_destructive",
}
ACTIVE_STATES = {"running", "paused"}
IDLE_TIMEOUT_SECONDS = 1800
```

SQLite schema 使用 `PRAGMA foreign_keys=ON` 和 `BEGIN IMMEDIATE`，至少创建：

```sql
CREATE TABLE IF NOT EXISTS task(
  task_id TEXT PRIMARY KEY,
  target_id TEXT NOT NULL,
  goal TEXT NOT NULL,
  scope_json TEXT NOT NULL,
  scope_sha256 TEXT NOT NULL,
  state TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  last_activity INTEGER NOT NULL,
  revoke_epoch INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS task_authorization(
  task_id TEXT PRIMARY KEY REFERENCES task(task_id),
  owner_id TEXT NOT NULL,
  source TEXT NOT NULL,
  scope_sha256 TEXT NOT NULL,
  authorized_at INTEGER NOT NULL,
  revoked_at INTEGER,
  revoke_reason TEXT
);
CREATE TABLE IF NOT EXISTS task_event(
  sequence INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id TEXT NOT NULL REFERENCES task(task_id),
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS task_artifact(
  artifact_id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id TEXT NOT NULL REFERENCES task(task_id),
  relative_path TEXT NOT NULL UNIQUE,
  media_type TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  created_at INTEGER NOT NULL
);
```

实现 `create_task`、`get_task`、`authorize_task`、`pause_task`、`resume_task`、`stop_task`、`complete_task`、`active_task`、`append_event`、`events_after`、`register_artifact`、`cleanup_candidates`、`confirm_artifact_deleted` 和 `prune_audit_events`。所有 JSON 使用 `sort_keys=True` 的紧凑编码；task ID 使用 `KVM-` 加四位数字并检测冲突。artifact 只保存 capture root 下的规范相对路径，不保存任意绝对路径。

- [ ] **Step 4: 增加非法状态、重复授权、旧 scope 和单活动任务测试**

```python
def test_only_one_task_can_be_running(self):
    first = self._authorized_task()
    second = self.store.create_task("other", "goal", self.scope)
    with self.assertRaisesRegex(TaskStoreError, "已有活动任务"):
        self.store.authorize_task(second["task_id"], "owner-1", "web")

def test_authorization_scope_digest_must_match_current_task(self):
    task = self.store.create_task("target", "goal", self.scope)
    self._replace_scope_without_digest(task["task_id"])
    with self.assertRaisesRegex(TaskStoreError, "授权范围已变化"):
        self.store.authorize_task(task["task_id"], "owner-1", "web")

def test_retention_never_selects_artifact_from_active_task(self):
    active = self._authorized_task()
    self.store.register_artifact(active["task_id"], "KVM-0001/frame.png", "image/png", "a" * 64, 32)
    self.now_value += 91 * 86400
    self.assertEqual(self.store.cleanup_candidates(7, 200), [])
```

补充测试还必须覆盖：终态任务截图超过 7 天或每任务超过 200 张时进入候选；只有安全删除文件后才调用 `confirm_artifact_deleted` 删除数据库记录；活动任务事件不会被 90 天审计清理选中。

- [ ] **Step 5: 运行新测试和完整 Pi 3 测试**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_store.py' -v`

Expected: 新文件全部 `OK`。

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -v`

Expected: 现有测试全部 `OK`。

- [ ] **Step 6: 提交任务存储**

```bash
git add work/pi3-kvm/src/pi3_kvm/task_store.py work/pi3-kvm/tests/test_task_store.py
git commit -m "feat: add KVM task state store"
```

### Task 2: 实现 owner、网页配对、会话和渠道绑定

**Files:**
- Modify: `work/pi3-kvm/src/pi3_kvm/task_store.py`
- Modify: `work/pi3-kvm/tests/test_task_store.py`
- Create: `work/pi3-kvm/bin/kvm-taskctl`
- Create: `work/pi3-kvm/tests/test_taskctl.py`

- [ ] **Step 1: 写单次配对码和会话撤销测试**

```python
def test_pairing_code_is_hashed_single_use_and_expires(self):
    code = self.store.create_pairing_code(ttl_seconds=600)
    self.assertNotIn(code, self.database.read_text(encoding="utf-8", errors="ignore"))
    owner, session = self.store.consume_pairing_code(code)
    self.assertTrue(self.store.authenticate_session(session)["owner_id"] == owner["owner_id"])
    with self.assertRaisesRegex(TaskStoreError, "配对码无效"):
        self.store.consume_pairing_code(code)

def test_channel_binding_requires_owner_generated_code(self):
    code = self.store.create_channel_binding_code(self.owner_id, 600)
    self.store.bind_channel(code, "feishu", "ou_123", "chat_456")
    self.assertEqual(self.store.owner_for_channel("feishu", "ou_123"), self.owner_id)
```

- [ ] **Step 2: 运行测试并确认方法不存在**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_store.py' -v`

Expected: `AttributeError` 指向 pairing/session/channel 方法。

- [ ] **Step 3: 增加 owner、pairing、session、channel 与 receipt 表**

```sql
CREATE TABLE IF NOT EXISTS owner(
  owner_id TEXT PRIMARY KEY,
  created_at INTEGER NOT NULL,
  disabled_at INTEGER
);
CREATE TABLE IF NOT EXISTS pairing_code(
  code_sha256 TEXT PRIMARY KEY,
  purpose TEXT NOT NULL,
  owner_id TEXT,
  expires_at INTEGER NOT NULL,
  consumed_at INTEGER
);
CREATE TABLE IF NOT EXISTS web_session(
  session_sha256 TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owner(owner_id),
  created_at INTEGER NOT NULL,
  last_seen INTEGER NOT NULL,
  revoked_at INTEGER
);
CREATE TABLE IF NOT EXISTS channel_identity(
  platform TEXT NOT NULL,
  external_user_id TEXT NOT NULL,
  chat_id TEXT NOT NULL,
  owner_id TEXT NOT NULL REFERENCES owner(owner_id),
  bound_at INTEGER NOT NULL,
  revoked_at INTEGER,
  PRIMARY KEY(platform, external_user_id)
);
CREATE TABLE IF NOT EXISTS channel_receipt(
  receipt_key TEXT PRIMARY KEY,
  result_json TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
```

配对码使用 `secrets.choice` 生成 8 位 Crockford 字符，数据库只保存 `sha256`；session 使用 32 bytes URL-safe token，数据库也只保存哈希。`authenticate_session` 更新 `last_seen`，30 天未使用自动失效。

- [ ] **Step 4: 实现 root-only `kvm-taskctl` 固定命令**

CLI 只接受：

```text
kvm-taskctl pairing-code
kvm-taskctl channel-code
kvm-taskctl owners
kvm-taskctl revoke-session <session-id>
kvm-taskctl stop <task-id>
```

脚本请求 `/run/pi3-kvm-task/admin.sock`，禁止 socket override、JSON 参数、路径和任意命令。测试断言非 root 在发送请求前返回错误。

- [ ] **Step 5: 运行配对和 CLI 测试**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task*.py' -v`

Expected: 全部 `OK`。

- [ ] **Step 6: 提交身份与配对功能**

```bash
git add work/pi3-kvm/src/pi3_kvm/task_store.py work/pi3-kvm/tests/test_task_store.py work/pi3-kvm/bin/kvm-taskctl work/pi3-kvm/tests/test_taskctl.py
git commit -m "feat: add KVM owner pairing and sessions"
```

### Task 3: 建立 task policy 与按角色隔离的 Unix 协议

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/task_policy.py`
- Create: `work/pi3-kvm/src/pi3_kvm/task_protocol.py`
- Create: `work/pi3-kvm/tests/test_task_policy.py`
- Create: `work/pi3-kvm/tests/test_task_protocol.py`

- [ ] **Step 1: 写 capability、目标保护和高风险失败关闭测试**

```python
def test_disk_destructive_requires_capability_and_exact_allowed_target(self):
    scope = {
        "capabilities": ["hid", "disk_destructive"],
        "allowed_targets": ["NVMe Colorful CN600 256GB"],
        "protected_targets": ["ST3000VX000 3TB"],
    }
    self.assertTrue(authorize(scope, "disk_destructive", ["NVMe Colorful CN600 256GB"], "high").allowed)
    self.assertFalse(authorize(scope, "disk_destructive", ["ST3000VX000 3TB"], "high").allowed)

def test_ambiguous_or_empty_disk_target_is_denied(self):
    decision = authorize(self.scope, "disk_destructive", [], "high")
    self.assertEqual((decision.allowed, decision.reason), (False, "高风险目标不唯一"))
```

- [ ] **Step 2: 运行测试并确认模块缺失**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_policy.py' -v`

Expected: `ModuleNotFoundError`。

- [ ] **Step 3: 实现纯函数 policy**

```python
@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    reason: str
    approval_source: str | None

OPERATION_CAPABILITY = {
    "navigation": "hid",
    "bios_change": "bios",
    "boot_change": "boot",
    "media_switch": "usb_profile",
    "network_change": "usb_network",
    "system_install": "system_install",
    "disk_destructive": "disk_destructive",
}
```

`authorize` 必须使用规范化后的完整字符串相等比较；`protected_targets` 优先于 `allowed_targets`。`disk_destructive` 和 `system_install` 只接受 `risk == "high"`，且目标列表必须恰好一项。

- [ ] **Step 4: 写四类 socket 的严格字段与 role 测试**

```python
def test_channel_role_cannot_call_policy(self):
    with self.assertRaisesRegex(TaskProtocolError, "命令不允许"):
        dispatch(self.store, {"command": "authorize_plan", "task_id": "KVM-0001"}, role="channel")

def test_policy_request_rejects_extra_fields(self):
    request = valid_policy_request()
    request["source"] = "forged"
    with self.assertRaisesRegex(TaskProtocolError, "请求字段无效"):
        dispatch(self.store, request, role="policy")
```

角色固定为 `policy`、`agent`、`channel`、`admin`；每个请求为单行、最多 64 KiB、精确字段集合。Unix 客户端只接受固定绝对 socket 路径，不接受调用方 override。

- [ ] **Step 5: 运行 policy/protocol 测试和全套 Pi 3 测试**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_policy.py' -v`

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_protocol.py' -v`

Expected: 全部 `OK`。

- [ ] **Step 6: 提交 task policy 与协议**

```bash
git add work/pi3-kvm/src/pi3_kvm/task_policy.py work/pi3-kvm/src/pi3_kvm/task_protocol.py work/pi3-kvm/tests/test_task_policy.py work/pi3-kvm/tests/test_task_protocol.py
git commit -m "feat: add KVM task policy protocol"
```

### Task 4: 扩展视觉计划协议与原子自动批准

**Files:**
- Modify: `work/pi3-kvm/config/analysis-prompt.txt`
- Modify: `work/pi3-kvm/src/pi3_kvm/plan_validator.py`
- Modify: `work/pi3-kvm/src/pi3_kvm/approval.py`
- Modify: `work/pi3-kvm/src/pi3_kvm/controller_server.py`
- Modify: `work/pi3-kvm/bin/repairctl`
- Modify: `work/pi3-kvm/tests/test_plan_validator.py`
- Modify: `work/pi3-kvm/tests/test_approval.py`
- Modify: `work/pi3-kvm/tests/test_controller.py`

- [ ] **Step 1: 写新分析字段和严格验证失败测试**

视觉协议增加：

```json
{
  "operation_class": "navigation",
  "target_resources": []
}
```

`operation_class` 只能是 Task 3 的七种固定值；`target_resources` 最多 8 项，每项 1–80 个字符、无换行。测试应证明未知 operation、额外字段、空目标字符串和 high-risk 磁盘空目标均失败关闭。`system_install`/`disk_destructive` 必须是独立原子计划：`actions` 恰好一个，类型只能是最终确认用的 `press`、`combo` 或 `mouse_click`；不得在同一计划混入导航、移动、输入文本、USB profile 或网络动作。

- [ ] **Step 2: 运行 validator 测试并确认字段协议失败**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_plan_validator.py' -v`

Expected: 现有 fixture 因缺少新字段失败。

- [ ] **Step 3: 更新 prompt、validator 和所有固定 fixture**

在 `TOP_LEVEL_FIELDS` 增加两个字段，并返回经过 deepcopy 的规范结果。对于 `disk_destructive` 或 `system_install`，本地 validator 强制 `risk="high"`；`confidence < 0.85` 时清空 destructive actions；违反独立原子计划规则时直接抛出 `PlanError`，不能自动拆分或猜测。

- [ ] **Step 4: 写 `create_authorized` 原子数据库测试**

```python
def test_task_policy_plan_is_created_approved_in_one_transaction(self):
    plan = self.store.create_authorized(
        "4821", MEDIA, 7, ACTIONS, self.now_value + 120,
        task_id="KVM-0001", approval_source="task_policy:KVM-0001",
    )
    self.assertEqual(plan["status"], "approved")
    self.assertEqual(plan["approved_by"], "task_policy:KVM-0001")
    self.assertEqual(plan["task_id"], "KVM-0001")
```

迁移为 `plan` 表增加 nullable `task_id`；旧计划保持可读。`create_authorized` 一条 INSERT 写入 `approved`、`approved_by` 和 `approved_at`，不先产生 pending 行。

- [ ] **Step 5: 让 controller 只信任 policy socket 决策**

`Controller.create_plan` 增加 `task_id`、`operation_class`、`target_resources` 参数。它把服务端已有的 media、generation、actions、goal、risk 一并发送给固定 `TaskPolicyClient`；只有返回精确结构：

```python
{
    "allowed": True,
    "approval_source": f"task_policy:{task_id}",
    "scope_sha256": scope_sha256,
}
```

才调用 `create_authorized`。调用方不能传 `approval_source` 或 scope digest。Zero `announce` 继续执行，但公告不再用于面板人工审批。

- [ ] **Step 6: 更新 repairctl 固定参数协议**

`create-plan` 固定顺序改为：

```text
repairctl create-plan <task-id> <media-sha256> <generation> <goal> <risk> <operation-class> <targets-json> <actions-json>
```

CLI 在连接 socket 前校验 task ID、JSON 类型、长度和精确 operation class。产品路径不新增 `--auto-approve` 或 caller-supplied source。

- [ ] **Step 7: 运行 validator、approval、controller 测试**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_plan_validator.py' -v`

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_approval.py' -v`

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_controller.py' -v`

Expected: 全部 `OK`，并证明 policy socket 不可达时没有计划行和 Zero 动作。

- [ ] **Step 8: 提交原子自动批准**

```bash
git add work/pi3-kvm/config/analysis-prompt.txt work/pi3-kvm/src/pi3_kvm/plan_validator.py work/pi3-kvm/src/pi3_kvm/approval.py work/pi3-kvm/src/pi3_kvm/controller_server.py work/pi3-kvm/bin/repairctl work/pi3-kvm/tests/test_plan_validator.py work/pi3-kvm/tests/test_approval.py work/pi3-kvm/tests/test_controller.py
git commit -m "feat: authorize KVM plans by task policy"
```

### Task 5: 将 repair-loop 绑定到活动任务并自动执行

**Files:**
- Modify: `work/pi3-kvm/src/pi3_kvm/repair_loop.py`
- Modify: `work/pi3-kvm/tests/test_repair_loop.py`
- Modify: `work/pi3-kvm/bin/repair-loopctl`
- Modify: `work/pi3-kvm/tests/test_repair_loopctl.py`

- [ ] **Step 1: 写无任务不观察、已授权计划立即执行测试**

```python
def test_no_active_task_never_captures_or_calls_model(self):
    self.task_client.active_task.return_value = None
    self.assertEqual(self.loop.observe_once(), "no_task")
    self.capture.status.assert_not_called()
    self.vision.analyze.assert_not_called()

def test_task_policy_approved_plan_executes_without_human_poll(self):
    self.task_client.active_task.return_value = active_task()
    self.controller.create_plan.return_value = {"plan_id": "4821", "status": "approved"}
    result = self.loop.observe_once()
    self.assertEqual(result["plan_id"], "4821")
    self.assertEqual(self.loop.poll_pending(), "verified")
    self.controller.execute.assert_called_once_with("4821")

def test_irreversible_plan_requires_two_identical_visual_decisions(self):
    self.task_client.active_task.return_value = destructive_task()
    self.vision.analyze.side_effect = [
        destructive_analysis(targets=["NVMe Colorful CN600 256GB"]),
        destructive_analysis(targets=["ST3000VX000 3TB"]),
    ]
    self.assertEqual(self.loop.observe_once(), "paused_ambiguous_target")
    self.controller.create_plan.assert_not_called()
```

- [ ] **Step 2: 运行测试并确认当前 loop 仍在等待人工批准**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_repair_loop.py' -v`

Expected: 新测试失败，现有测试仍显示 `awaiting_approval`。

- [ ] **Step 3: 注入固定 TaskAgentClient**

RepairLoop 初始化增加 `task_client`。`observe_once` 第一行读取活动任务；只有 `state == "running"` 才采集。模型 prompt 追加由 `json.dumps` 生成的任务 goal、capabilities、allowed/protected targets，并明确这些是 owner 授权边界。

`ControllerCommandClient.create_plan` 传入 task ID、operation class 和 targets。返回 plan 必须已经是 `approved`；若为 pending，task 模式失败关闭。

普通计划沿用现有双帧稳定采集。第一次视觉结果若为 `system_install` 或 `disk_destructive`，repair-loop 必须等待稳定间隔后重新采集并再次独立调用视觉模型；只有两次规范化结果的 `operation_class`、`target_resources`、`actions` 完全相等、目标恰好一个、目标符合任务 scope、两帧 media SHA-256 各自通过校验时，才把第二帧送入 controller 建计划。任一不一致、无信号或超时都写 `ambiguous_target` 事件并暂停，绝不复用旧分析。

- [ ] **Step 4: 记录有限且结构化的任务事件**

固定事件：`observation`、`plan_created`、`execution_started`、`verification`、`paused`、`stopped`、`completed`。事件 payload 不含 API key、完整 prompt 或 Cookie。每次通过 task client 写入事件失败时，执行前失败关闭；执行后的日志失败不覆盖执行结果，但任务进入 paused。

- [ ] **Step 5: 更新 loop 状态与控制命令**

内部状态把 `awaiting_approval` 改为 `ready_to_execute`。`poll_pending` 只接受 controller 返回 `approved`，不再等待 pending。`repair-loopctl status` 返回 task ID 和任务状态；增加固定 `pause`、`resume`，不接受 task ID 或任意参数。

- [ ] **Step 6: 运行 repair-loop 与 CLI 测试**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_repair_loop*.py' -v`

Expected: 全部 `OK`；测试证明无任务无模型调用，活动任务无需 KEY2，pending 计划不执行。

- [ ] **Step 7: 提交任务驱动循环**

```bash
git add work/pi3-kvm/src/pi3_kvm/repair_loop.py work/pi3-kvm/tests/test_repair_loop.py work/pi3-kvm/bin/repair-loopctl work/pi3-kvm/tests/test_repair_loopctl.py
git commit -m "feat: drive repair loop from authorized tasks"
```

### Task 6: 实现标准库 HTTP/SSE 控制台后端

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/task_console.py`
- Create: `work/pi3-kvm/tests/test_task_console.py`

- [ ] **Step 1: 写未配对拒绝、CSRF、管理 CIDR 和配对测试**

```python
def test_unpaired_client_cannot_read_tasks_or_frames(self):
    self.assertEqual(self.get("/api/task").status, 401)
    self.assertEqual(self.get("/api/frame").status, 401)

def test_state_change_requires_session_and_matching_csrf(self):
    session = self.paired_session()
    self.assertEqual(self.post("/api/tasks", session=session, csrf="wrong").status, 403)

def test_client_outside_management_cidr_is_denied_before_routing(self):
    response = self.request_from("203.0.113.10", "GET", "/")
    self.assertEqual(response.status, 403)

def test_session_cookie_is_http_only_and_same_site_strict(self):
    response = self.pair_with_valid_code()
    cookie = response.headers["Set-Cookie"]
    self.assertIn("HttpOnly", cookie)
    self.assertIn("SameSite=Strict", cookie)
```

- [ ] **Step 2: 运行测试并确认模块缺失**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_console.py' -v`

Expected: `ModuleNotFoundError`。

- [ ] **Step 3: 实现固定 HTTP 路由**

只允许：

```text
GET  /
GET  /app.js
GET  /style.css
POST /api/pair
GET  /api/session
POST /api/logout
GET  /api/task
POST /api/tasks
POST /api/tasks/<id>/authorize
POST /api/tasks/<id>/pause
POST /api/tasks/<id>/resume
POST /api/tasks/<id>/stop
GET  /api/events?after=<sequence>
GET  /api/stream?after=<sequence>
GET  /api/frame
```

未知方法、重复 Content-Length、chunked request、body 超过 32 KiB、非 JSON 或额外字段均返回确定的 4xx。所有状态改变 API 校验 session cookie 和 `X-CSRF-Token`。会话 cookie 固定 `HttpOnly; SameSite=Strict; Path=/`；配置 `KVM_CONSOLE_EXTERNAL_HTTPS=1` 时增加 `Secure`，HTTP 局域网模式不伪造 HTTPS。cookie 内容只有随机 session token，服务端数据库只存哈希。

- [ ] **Step 4: 实现 SSE 与低帧率 frame**

SSE 每 15 秒发送 heartbeat，每个 `task_event.sequence` 只发送一次。`/api/frame` 最快 2 秒生成一次截图，其余请求复用最近安全打开并校验过的 PNG/JPEG；读取路径必须限制在 capture root，最大 4 MiB，并重新核对大小和 SHA-256。后台清理器只处理 `TaskStore.cleanup_candidates` 返回的终态任务文件，逐个使用 `openat`/`dir_fd` 与 `O_NOFOLLOW` 验证并删除，成功后才确认数据库记录；审计事件按 90 天清理，活动任务永不参与清理。

- [ ] **Step 5: 实现 systemd 继承的 role-separated socket 生命周期**

开发和单元测试时可显式注入四个已监听 socket；生产环境只接受 systemd `LISTEN_FDS`/`LISTEN_FDNAMES` 传入的 `policy`、`agent`、`channel`、`admin` 描述符，缺少、重复或类型不为 `AF_UNIX/SOCK_STREAM` 均拒绝启动。应用进程不创建、不 `chmod`、不 `chgrp`、不删除生产 socket，组和 `0660` 权限由四个 `.socket` 单元负责。

- [ ] **Step 6: 运行后端、协议和并发测试**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_console.py' -v`

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_protocol.py' -v`

Expected: 全部 `OK`；慢 SSE 客户端不阻塞 policy socket。

- [ ] **Step 7: 提交控制台后端**

```bash
git add work/pi3-kvm/src/pi3_kvm/task_console.py work/pi3-kvm/tests/test_task_console.py
git commit -m "feat: add lightweight KVM task console server"
```

### Task 7: 实现 A 方案网页界面

**Files:**
- Create: `work/pi3-kvm/web/index.html`
- Create: `work/pi3-kvm/web/app.js`
- Create: `work/pi3-kvm/web/style.css`
- Create: `work/pi3-kvm/tests/test_task_assets.py`

- [ ] **Step 1: 写静态资源与无危险注入测试**

测试要求 HTML 包含 `kvm-frame`、`chat-pane`、`authorization-card`、`task-timeline`、`pause-task`、`stop-task`；JavaScript 必须使用 `textContent`，不得把 API 字符串赋给 `innerHTML`，不得使用外部 CDN。

- [ ] **Step 2: 运行测试并确认资源缺失**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_assets.py' -v`

Expected: 文件不存在断言失败。

- [ ] **Step 3: 实现配对与任务授权页面**

页面初始调用 `/api/session`。未配对时只显示 8 位配对码输入；已配对时显示目标、goal、capability 复选框、allowed/protected target 输入和“授权并启动”。不可逆范围使用独立橙色区域，不预选 `disk_destructive`。

- [ ] **Step 4: 实现运行视图**

主视图使用 CSS grid：左侧 frame/status，右侧 chat/authorization，底部 timeline。`EventSource('/api/stream')` 接收事件；frame 使用 2 秒定时器并附随机 query 防缓存。暂停说明“完成当前原子动作后暂停”，终止说明“撤销授权并释放 HID”。

- [ ] **Step 5: 实现响应式和断线状态**

宽度小于 900px 时变为单列。SSE 断线显示“正在重连”，不自动重复 POST；frame 失败保留最后一帧并标记时间，不能显示成实时画面。

- [ ] **Step 6: 运行 asset 与 HTTP 测试**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_assets.py' -v`

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_task_console.py' -v`

Expected: 全部 `OK`。

- [ ] **Step 7: 提交网页界面**

```bash
git add work/pi3-kvm/web work/pi3-kvm/tests/test_task_assets.py
git commit -m "feat: add integrated KVM task console UI"
```

### Task 8: 接入 Hermes 原始消息钩子与通用任务工具

**Files:**
- Create: `work/pi3-kvm/hermes/hooks/kvm-task-control/HOOK.yaml`
- Create: `work/pi3-kvm/hermes/hooks/kvm-task-control/handler.py`
- Modify: `work/pi3-kvm/src/pi3_kvm/hermes_tool_server.py`
- Modify: `work/pi3-kvm/bin/configure-hermes-kvm-tools`
- Modify: `work/pi3-kvm/hermes/skills/visual-repair/SKILL.md`
- Modify: `work/pi3-kvm/tests/test_hermes_tool_server.py`
- Modify: `work/pi3-kvm/tests/test_hermes_config.py`
- Modify: `work/pi3-kvm/tests/test_hermes_assets.py`

- [ ] **Step 1: 写钩子只能解析完整可信命令的失败测试**

```python
def test_exact_authorize_command_uses_gateway_identity(self):
    context = {
        "platform": "feishu", "user_id": "ou_123", "chat_id": "oc_456",
        "session_id": "session-1", "message": "授权 KVM-2048",
    }
    asyncio.run(handle("agent:start", context))
    self.client.request.assert_called_once_with({
        "command": "authorize", "task_id": "KVM-2048",
        "platform": "feishu", "external_user_id": "ou_123",
        "chat_id": "oc_456", "receipt_key": "feishu:session-1:authorize:KVM-2048",
    })

def test_model_like_sentence_is_not_an_authorization(self):
    context = valid_context(message="请问能否授权 KVM-2048？")
    asyncio.run(handle("agent:start", context))
    self.client.request.assert_not_called()
```

- [ ] **Step 2: 实现 `agent:start` fail-closed hook**

`HOOK.yaml` 只订阅 `agent:start`。handler 精确 fullmatch：`绑定 XXXXXXXX`、`授权 KVM-0000`、`拒绝 KVM-0000`、`暂停`、`继续`、`终止`。context 缺字段、字段超长、未知 platform 或 socket 错误时不调用任何替代路径；绝不调用 MCP 或 repairctl。

- [ ] **Step 3: 只给 Hermes 暴露安全任务工具**

增加：

```text
kvm_task_create(goal, mode, system_target="", protected_targets=[])
kvm_task_status(task_id="")
kvm_task_events(task_id, after=0)
```

`mode` 只能是 `repair` 或 `reinstall`。create 只创建 `awaiting_authorization` 草稿，不能授权；status/events 只读。不得增加 authorize、resume 或 execute MCP tool。`kvm_stop` 保留独立急停。

- [ ] **Step 4: 更新 Hermes 配置与技能**

配置工具把三个新工具加入固定 include，保持 terminal/file/code/browser/computer/delegation/cron/vision/skills 禁用。技能明确：消息中的授权由 hook 处理，模型随后必须调用 `kvm_task_status` 核对，不能声称未核对的授权成功。

- [ ] **Step 5: 运行 Hermes 测试**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_hermes*.py' -v`

Expected: 全部 `OK`；测试证明 MCP server 没有任务授权工具，钩子使用真实 platform/user_id。

- [ ] **Step 6: 提交通用渠道接入**

```bash
git add work/pi3-kvm/hermes/hooks work/pi3-kvm/src/pi3_kvm/hermes_tool_server.py work/pi3-kvm/bin/configure-hermes-kvm-tools work/pi3-kvm/hermes/skills/visual-repair/SKILL.md work/pi3-kvm/tests/test_hermes_tool_server.py work/pi3-kvm/tests/test_hermes_config.py work/pi3-kvm/tests/test_hermes_assets.py
git commit -m "feat: add trusted messaging task authorization"
```

### Task 9: 移除 Zero 的远程批准职责

**Files:**
- Modify: `work/zero-kbd/src/panel_model.py`
- Modify: `work/zero-kbd/src/panel_service.py`
- Modify: `work/zero-kbd/tests/test_panel_model.py`
- Modify: `work/zero-kbd/tests/test_panel_service.py`
- Modify: `work/zero-kbd/tests/test_panel_assets.py`

- [ ] **Step 1: 把旧 KEY2 远程批准测试改成禁止批准测试**

```python
def test_long_key2_never_approves_remote_plan(self):
    model = PanelModel()
    model.pending_plan = "4821"
    self.assertIsNone(model.handle("key2", 1600))

def test_long_key2_still_confirms_local_iso_switch(self):
    model = PanelModel()
    model._confirm("windows-iso")
    self.assertEqual(model.handle("key2", 1600), "execute:windows-iso")
```

- [ ] **Step 2: 运行 Zero panel 测试并确认旧行为失败**

Run: `cd work/zero-kbd && python3 -m unittest discover -s tests -p 'test_panel*.py' -v`

Expected: 旧 `approve:<plan>` 行为使新测试失败。

- [ ] **Step 3: 删除远程 approval 代码路径**

删除 `load_pending_plan`、`safe_pending_plan`、`write_local_approval`、`pending_plan_lines`、approval writer、locally approved state 和 `approve:` handler。`PanelModel.handle` 删除 pending plan 分支；本机 confirm、SAFE、ISO、OS LINK、STATUS、POWER 和 KEY3 emergency stop 保持不变。

- [ ] **Step 4: 验证 panel 不再读取或写入远程批准文件**

资产测试搜索 `local-approval`、`pending-plan`、`approve:` 和 `local_key2`，在 panel 源码与 unit 中均不得出现；`kvm_executor` 为兼容正在迁移的 Pi 3 可暂时保留 announce 文件，直到 Task 11 实机切换成功。

- [ ] **Step 5: 运行完整 Zero 测试**

Run: `cd work/zero-kbd && python3 -m unittest discover -s tests -v`

Expected: 全部 `OK`，KEY3 和本机 profile 测试保持通过。

- [ ] **Step 6: 提交 Zero 面板迁移**

```bash
git add work/zero-kbd/src/panel_model.py work/zero-kbd/src/panel_service.py work/zero-kbd/tests/test_panel_model.py work/zero-kbd/tests/test_panel_service.py work/zero-kbd/tests/test_panel_assets.py
git commit -m "feat: reserve Zero keys for local controls"
```

### Task 10: 增加部署资产与服务加固

**Files:**
- Create: `work/pi3-kvm/systemd/pi3-kvm-task-console.service`
- Create: `work/pi3-kvm/systemd/pi3-kvm-task-policy.socket`
- Create: `work/pi3-kvm/systemd/pi3-kvm-task-agent.socket`
- Create: `work/pi3-kvm/systemd/pi3-kvm-task-channel.socket`
- Create: `work/pi3-kvm/systemd/pi3-kvm-task-admin.socket`
- Create: `work/pi3-kvm/config/task-console.env.example`
- Modify: `work/pi3-kvm/systemd/pi3-kvm-controller.service`
- Modify: `work/pi3-kvm/systemd/pi3-kvm-repair-loop.service`
- Modify: `work/pi3-kvm/install-secure-control.sh`
- Modify: `work/pi3-kvm/tests/test_install_assets.py`
- Modify: `.gitattributes`

- [ ] **Step 1: 写用户、组、socket 和 systemd hardening 失败测试**

测试要求：

- 新建 `pi3-kvm-task` 用户。
- 新建 `pi3-kvm-task-policy` 和 `pi3-kvm-task-admin` 组。
- controller 只加入 policy group；Hermes 只通过原有 hermes group 访问 channel socket；repair agent 只通过 planner group 访问 agent socket。
- task service 不属于 approver、planner 或 emergency group；只加入只读 `pi3-kvm-media` 组以读取采集帧，不获得 HID、USB profile 或计划执行能力。
- 四个 `.socket` 单元分别使用 `FileDescriptorName=policy|agent|channel|admin`，`SocketMode=0660` 和对应 group；service 必须依赖并接收全部四个 descriptor，不能自行创建或改权。
- service 设置 `NoNewPrivileges`、`ProtectSystem=strict`、`ProtectHome=yes`、`PrivateTmp=yes`、`MemoryDenyWriteExecute=yes`、`RestrictSUIDSGID=yes` 和 `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6`。

- [ ] **Step 2: 运行 install asset 测试并确认缺少新资产**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_install_assets.py' -v`

Expected: 新 service/group/resource 断言失败。

- [ ] **Step 3: 实现 systemd 与配置**

`task-console.env.example`：

```text
KVM_CONSOLE_BIND=0.0.0.0
KVM_CONSOLE_PORT=18900
KVM_CONSOLE_MANAGEMENT_CIDRS=192.168.0.0/16,10.0.0.0/8,172.16.0.0/12
KVM_CONSOLE_EXTERNAL_HTTPS=0
KVM_SCREENSHOT_RETENTION_DAYS=7
KVM_AUDIT_RETENTION_DAYS=90
KVM_MAX_SCREENSHOTS_PER_TASK=200
```

service 使用 `StateDirectory=pi3-kvm-task`、`RuntimeDirectory=pi3-kvm-task`、`ReadWritePaths=/var/lib/pi3-kvm-task /run/pi3-kvm-task`，网页资源只读。四个 socket unit 使用固定 `ListenStream=/run/pi3-kvm-task/<role>.sock`、`RemoveOnStop=yes`、`Service=pi3-kvm-task-console.service`，并在安装时全部 enable；服务启动前测试 `LISTEN_FDNAMES` 必须恰好包含四个角色名。

- [ ] **Step 4: 更新安装脚本**

安装 Python 模块、`kvm-taskctl`、web 资源、hook、env example、service 和四个 socket units。hook 复制到 `/var/lib/pi3-kvm-hermes/.hermes/hooks/kvm-task-control`，root 拥有且 Hermes 只读。安装脚本只 enable service/socket units，不自动 start；迁移由 Task 11 显式执行。

- [ ] **Step 5: 运行 asset 与全套测试**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -p 'test_install_assets.py' -v`

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -v`

Expected: 全部 `OK`。

- [ ] **Step 6: 提交部署资产**

```bash
git add .gitattributes work/pi3-kvm/systemd work/pi3-kvm/config/task-console.env.example work/pi3-kvm/install-secure-control.sh work/pi3-kvm/tests/test_install_assets.py
git commit -m "feat: package KVM task console service"
```

### Task 11: 集成、故障注入、文档与分阶段实机部署

**Files:**
- Create: `work/pi3-kvm/tests/test_task_integration.py`
- Modify: `docs/hardware/ai-kvm-e2e-status.md`
- Create: `docs/hardware/ai-kvm-task-console-manual.md`

仓库根目录当前没有 `README.md`，本任务不新建入口文档；操作入口只写入上述硬件手册和状态文档。

- [ ] **Step 1: 写完整假设备闭环测试**

测试顺序固定：create draft → owner authorize → two stable frames → model plan → policy approve → controller execute → verification event → task completion。断言没有调用 per-plan approve、Zero local approval 或 KEY2。

- [ ] **Step 2: 写故障注入测试**

覆盖：policy socket 断开、重复微信/飞书消息、旧 task scope、target change、generation change、HDMI no signal、模型异常 JSON、执行前事件落盘失败、HID 执行失败、Pi 服务重启。每项断言任务进入 paused/stopped 且无额外动作。

- [ ] **Step 3: 运行两套完整测试和静态检查**

Run: `cd work/pi3-kvm && python3 -m unittest discover -s tests -v`

Run: `cd work/zero-kbd && python3 -m unittest discover -s tests -v`

Run: `git diff --check`

Expected: 全部测试 `OK`，`git diff --check` 无输出。

- [ ] **Step 4: 在 Pi 3 安装但先不切换生产授权模式**

使用现有已核对主机指纹的 SSH，复制工作树到临时 staging 目录，核对 SHA-256，运行安装脚本。先启动 task-console，检查：

```text
systemctl is-active pi3-kvm-task-console
ss -ltnp | grep ':18900'
find /run/pi3-kvm-task -maxdepth 1 -type s -printf '%f %m %g\n'
```

Expected: service active；HTTP 只在配置地址；四个 socket 的 group/mode 与角色一致。

- [ ] **Step 5: 完成网页首次配对和只读验收**

用 `sudo kvm-taskctl pairing-code` 生成单次码，浏览器配对。验证未配对浏览器 401、配对码不能复用、网页能看 frame/status/event，但尚未创建实机动作任务。

- [ ] **Step 6: 部署 Hermes hook 并验证可信授权**

重启 Hermes gateway，检查 hook 加载日志。网页生成 channel binding code，分别在飞书和微信发送 `绑定 <code>`。创建测试 task 后发送精确 `授权 KVM-xxxx`；再发送问句、重复命令和错误 task ID，确认只有精确 owner 命令改变状态。

- [ ] **Step 7: 切换 Pi 3 自动任务模式**

先 stop repair-loop 和 controller，备份 `/var/lib/pi3-kvm` 数据库，然后启动 task-console、controller、repair-loop。只创建低风险 BIOS 浏览任务，确认 plan 直接记录 `approved_by=task_policy:<task_id>`、执行一次并截图验证；无需 KEY2。

- [ ] **Step 8: 部署 Zero 面板变更**

在 Pi 3 自动任务闭环通过后，复制 Zero 文件、核对 SHA-256、运行 Zero 测试，再重启 panel service。验证 KEY2 仍能确认本机 ISO，远程计划不再出现，KEY3 仍能急停。

- [ ] **Step 9: 完成三类实机验收**

按风险递增执行：

1. BIOS 主要页面浏览与返回安全页。
2. 启动修复或非破坏性恢复。
3. 使用明确系统盘标识的受保护重装演练；制造磁盘歧义时必须暂停。

每次从网页、飞书或微信创建/授权，核对关键截图、时间线、暂停/终止和授权失效。

- [ ] **Step 10: 更新手册和状态文档**

手册必须包含：访问地址、首次配对、绑定飞书/微信、任务模板、授权卡、统一命令、暂停/终止、Zero 按键、截图保留、恢复旧模式和故障日志位置。状态文档记录实测命令、服务状态、测试数量、截图路径和未验证项，不填写估计值。

- [ ] **Step 11: 运行最终核验并提交**

Run: `git status --short`

Expected: 只出现本任务有意修改；用户原有 `docs/superpowers/plans/2026-08-29-ai-kvm-03-zero-usb-profiles.md` 和 `.superpowers/`/`outputs/` 不加入提交。

```bash
git add work/pi3-kvm/tests/test_task_integration.py docs/hardware/ai-kvm-e2e-status.md docs/hardware/ai-kvm-task-console-manual.md
git commit -m "docs: complete automatic KVM task console rollout"
```

## 最终回滚边界

- Pi 3 切换失败：停止 task-console 和 repair-loop，恢复备份数据库与上一版 controller/repair-loop，Zero 保持现状。
- Zero 面板部署失败：只恢复 panel 文件和 service，不修改 HID、gadget 或 executor。
- 任一阶段出现目标识别歧义、卡键、重复执行或旧授权生效：立即调用独立 emergency stop，停止继续部署并保留日志与数据库供诊断。
- 不使用 `git reset --hard`、不删除用户 ISO、不重装两台树莓派系统。
