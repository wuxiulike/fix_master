# Secure KVM Control Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复安全控制层的抢占、可信上下文和审批身份边界，使停止请求能终止后续动作，执行上下文不能由调用者伪造，并提供可复核的两机安装与验收流程。

**Architecture:** Zero 使用独立并发执行器 socket、持久停止 epoch、单计划锁和可取消 HID 写入；Pi 3B 在执行前自行完成“Zero 状态→截图→Zero 状态”观测，并把规划与审批分到不同 Unix socket/系统组。所有计划动作预算严格短于 SSH 超时，部署脚本以人工核对的主机密钥指纹为信任根。

**Tech Stack:** Python 3.13、Unix domain socket、SQLite、systemd、OpenSSH forced command、ConfigFS USB Gadget、`unittest`。

---

## 文件边界

- `work/zero-kbd/src/service.py`：键盘请求并发、写锁和高优先级取消。
- `work/zero-kbd/src/kvm_executor.py`：计划校验、总预算、单计划锁、持久停止 epoch、并发连接。
- `work/zero-kbd/src/panel_service.py`：KEY3 先通知 executor 取消，再执行本地释放和 SAFE 回退。
- `work/pi3-kvm/src/pi3_kvm/context_observer.py`：可信截图与 Zero generation 双读。
- `work/pi3-kvm/src/pi3_kvm/controller_server.py`：只使用可信观测执行；停止先拒绝再远端取消；规划/审批入口分离。
- `work/pi3-kvm/src/pi3_kvm/approval.py`：执行中取消、终态时间和 30 天归档。
- `work/pi3-kvm/bin/repairctl`：执行不再接收自报上下文；人工审批来源固定。
- `work/pi3-kvm/systemd/pi3-kvm-controller.service`：独立运行目录和控制组。
- `work/zero-kbd/install-secure-control.sh`、`work/pi3-kvm/install-secure-control.sh`：幂等安装、账号、权限和服务。
- `docs/hardware/kvm-secure-control-status.md`：真机命令、结果、指纹和仍未验收项。

### Task 1: 键盘服务高优先级取消

**Files:**
- Modify: `work/zero-kbd/tests/test_service.py`
- Modify: `work/zero-kbd/src/service.py`
- Modify: `work/zero-kbd/SHA256SUMS`

- [ ] **Step 1: 写取消中的长文本测试**

在 `test_service.py` 增加两个测试：第一项在首份 HID 报告后设置 `threading.Event`，断言 `write_reports(..., cancel_event=event)` 发送零报告并抛出“操作已取消”；第二项用两个线程调用 `KeyboardDispatcher.handle()`，断言 `release_all` 先设置取消事件，因此无需等待长文本全部写完。

```python
def test_write_reports_releases_when_cancelled_between_reports(self):
    service = load_service(self)
    cancelled = threading.Event()

    def write(_fd, _report):
        cancelled.set()
        return 8

    with patch.object(service.os, "open", return_value=7), \
         patch.object(service.os, "write", side_effect=write) as output, \
         patch.object(service.os, "close"):
        with self.assertRaisesRegex(RuntimeError, "操作已取消"):
            service.write_reports(
                "/dev/fake", [bytes(8), bytes(8)], 0, cancel_event=cancelled
            )
    self.assertGreaterEqual(output.call_count, 2)
```

- [ ] **Step 2: 运行 RED**

Run: `PYTHONPATH=work/zero-kbd/src python3 -m unittest work/zero-kbd/tests/test_service.py -v`

Expected: FAIL，指出 `write_reports` 不接受 `cancel_event` 或 `KeyboardDispatcher` 不存在。

- [ ] **Step 3: 实现单写锁和取消事件**

`KeyboardDispatcher` 对普通请求在取得写锁后清除取消事件；`release_all` 在等待写锁前设置事件。`write_reports` 在每次 `_write_report` 前后检查事件，取消时走现有异常释放路径。

```python
class KeyboardDispatcher:
    def __init__(self, hid_path, delay_seconds, writer=write_reports):
        self.hid_path = hid_path
        self.delay_seconds = delay_seconds
        self.writer = writer
        self.cancelled = threading.Event()
        self.write_lock = threading.Lock()

    def handle(self, request):
        reports = build_reports(request)
        is_release = request.get("command") == "release_all"
        if is_release:
            self.cancelled.set()
        with self.write_lock:
            if not is_release:
                self.cancelled.clear()
            self.writer(
                self.hid_path,
                reports,
                self.delay_seconds,
                cancel_event=None if is_release else self.cancelled,
            )
```

服务 accept 循环为每个连接启动 daemon thread；信号处理和最终零报告仍由主线程完成。

- [ ] **Step 4: 运行 GREEN 与完整 Zero 测试**

Run: `PYTHONPATH=work/zero-kbd/src python3 -m unittest discover -s work/zero-kbd/tests -v`

Expected: Linux 端全部通过；Windows 只允许既有 AF_UNIX skip。

- [ ] **Step 5: 更新清单并提交**

```bash
cd work/zero-kbd
sha256sum src/service.py > /tmp/service.sha256
```

用 `apply_patch` 替换 `SHA256SUMS` 中 `src/service.py` 的哈希后提交：

```bash
git add work/zero-kbd/src/service.py work/zero-kbd/tests/test_service.py work/zero-kbd/SHA256SUMS
git commit -m "fix: let emergency release preempt keyboard input"
```

### Task 2: Zero sticky stop、并发入口与执行预算

**Files:**
- Modify: `work/zero-kbd/tests/test_kvm_executor.py`
- Modify: `work/zero-kbd/tests/test_kvm_ssh_assets.py`
- Modify: `work/zero-kbd/src/kvm_executor.py`
- Modify: `work/zero-kbd/src/kvmctl-ssh`
- Modify: `work/zero-kbd/systemd/zero-kvm-executor.service`
- Modify: `work/zero-kbd/SHA256SUMS`

- [ ] **Step 1: 写五组失败测试**

覆盖：

1. 两个 `type` 的预算超过 110 秒，在 `mark_used` 前拒绝。
2. `cancel()` 后，`created_at <= stopped_at` 的迟到计划拒绝。
3. 活动计划第一个动作完成后收到 cancel，不执行第二个动作并调用释放。
4. 第二个并发 execute 立即返回“已有计划执行中”。
5. executor server 源码使用独立连接线程，socket 固定为 `/run/zero-kvm-executor/executor.sock`。

```python
def test_plan_timeout_budget_is_bounded_before_claim(self):
    executor, run, marker = self.make_executor()
    plan = {**VALID, "actions": [
        {"kind": "type", "text": "x"},
        {"kind": "type", "text": "y"},
    ]}
    with self.assertRaisesRegex(ExecutionError, "预算"):
        executor.execute(plan)
    run.assert_not_called()
    marker.assert_not_called()
```

- [ ] **Step 2: 运行 RED**

Run: `PYTHONPATH=work/zero-kbd/src python3 -m unittest work/zero-kbd/tests/test_kvm_executor.py work/zero-kbd/tests/test_kvm_ssh_assets.py -v`

Expected: FAIL，旧执行器串行且没有取消 epoch/预算。

- [ ] **Step 3: 扩展持久控制状态**

`ExecutedPlanStore` 增加固定单行 `control_state` 表：

```sql
CREATE TABLE IF NOT EXISTS control_state (
  singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
  stopped_at INTEGER NOT NULL
);
INSERT OR IGNORE INTO control_state(singleton, stopped_at) VALUES (1, 0);
```

`stop(now)` 使用 `BEGIN IMMEDIATE` 把 `stopped_at` 更新为 `MAX(stopped_at, now)`；executor 启动和每次执行均读取该值。

- [ ] **Step 4: 实现抢占和严格预算**

`Executor` 持有非阻塞 `execution_lock` 与 `cancel_event`。动作 timeout 固定为 type 100 秒、profile 80 秒、其他 10 秒，所有 timeout 之和不得超过 110 秒。每个动作前后检查取消状态；`TimeoutExpired`、`OSError`、`ValueError` 或非零退出都在 `finally` 中尝试释放。

```python
MAX_PLAN_ACTION_SECONDS = 110

if sum(timeout for _argv, timeout in commands) > MAX_PLAN_ACTION_SECONDS:
    raise ExecutionError("计划执行预算超过 110 秒")
if not self.execution_lock.acquire(blocking=False):
    raise ExecutionError("已有计划执行中")
```

`dispatch(... emergency_release ...)` 第一条语句调用 `executor.cancel()`，然后才执行 release 和 SAFE。server 为每个连接启动 daemon thread，故 emergency 连接不会排在 execute 后面。

- [ ] **Step 5: 修复运行目录权限**

`kvmctl-ssh` 和 executor 均使用 `/run/zero-kvm-executor/executor.sock`。systemd 设置：

```ini
User=root
Group=zero-kvm-remote
RuntimeDirectory=zero-kvm-executor
RuntimeDirectoryMode=0750
StateDirectory=zero-kvm
StateDirectoryMode=0700
ExecStop=/usr/local/sbin/kvm-release-all
```

unit 增加 `Wants=time-sync.target` 与 `After=time-sync.target`；服务退出时即使主循环异常也执行固定 release-all。

- [ ] **Step 6: 运行 GREEN、完整测试和清单验证**

Run: `PYTHONPATH=work/zero-kbd/src python3 -m unittest discover -s work/zero-kbd/tests -v`

Run: `cd work/zero-kbd && sha256sum -c SHA256SUMS`

Expected: 全部通过，31/31 清单匹配。

- [ ] **Step 7: 提交**

```bash
git add work/zero-kbd
git commit -m "fix: make KVM stop sticky and preemptive"
```

### Task 3: KEY3 本地取消优先级

**Files:**
- Modify: `work/zero-kbd/tests/test_panel_service.py`
- Modify: `work/zero-kbd/src/panel_service.py`
- Modify: `work/zero-kbd/SHA256SUMS`

- [ ] **Step 1: 写 KEY3 调用顺序测试**

测试注入 `signal_cancel` 和 `run`，断言取消信号先于 `/usr/local/sbin/kvm-release-all` 与 `profilectl safe`；取消 socket 失败时仍执行两个本地命令。

```python
def test_emergency_stop_signals_executor_before_local_fallback(self):
    events = []
    emergency_stop(
        run=lambda command, **_kwargs: events.append(command),
        signal_cancel=lambda: events.append("cancel"),
    )
    self.assertEqual(events[0], "cancel")
```

- [ ] **Step 2: 运行 RED**

Run: `PYTHONPATH=work/zero-kbd/src python3 -m unittest work/zero-kbd/tests/test_panel_service.py -v`

Expected: FAIL，`emergency_stop` 不接受 `signal_cancel`。

- [ ] **Step 3: 实现固定本地取消请求**

`signal_executor_cancel()` 仅连接 `/run/zero-kvm-executor/executor.sock` 并发送一行固定 JSON：

```json
{"operation":"emergency_release"}
```

连接和写入超时 0.5 秒；不依赖响应。任何异常只记日志，随后仍运行现有本地释放和 SAFE 命令。

- [ ] **Step 4: 运行 GREEN、完整 Zero 测试并提交**

Run: `PYTHONPATH=work/zero-kbd/src python3 -m unittest discover -s work/zero-kbd/tests -v`

```bash
git add work/zero-kbd/src/panel_service.py work/zero-kbd/tests/test_panel_service.py work/zero-kbd/SHA256SUMS
git commit -m "fix: make physical stop cancel active KVM plans"
```

### Task 4: Pi 3B 可信执行上下文

**Files:**
- Create: `work/pi3-kvm/src/pi3_kvm/context_observer.py`
- Create: `work/pi3-kvm/tests/test_context_observer.py`
- Modify: `work/pi3-kvm/tests/test_controller.py`
- Modify: `work/pi3-kvm/src/pi3_kvm/controller_server.py`
- Modify: `work/pi3-kvm/bin/repairctl`

- [ ] **Step 1: 写可信观测测试**

`TrustedContextObserver.current()` 必须按顺序调用 Zero status、固定 `capturectl still`、Zero status；解析两次相同的正整数 generation 与 64 位小写截图哈希。任一 envelope、哈希或 generation 不合法，或前后 generation 不同，均失败。

```python
def test_context_is_zero_status_capture_zero_status(self):
    zero = Mock()
    zero.status.side_effect = [
        {"ok": True, "result": {"generation": 7}},
        {"ok": True, "result": {"generation": 7}},
    ]
    observer = TrustedContextObserver(zero, run=fake_capture)
    self.assertEqual(observer.current(), ("a" * 64, 7))
```

- [ ] **Step 2: 运行 RED**

Run: `PYTHONPATH=work/pi3-kvm/src python3 -m unittest work/pi3-kvm/tests/test_context_observer.py -v`

Expected: FAIL，模块尚不存在。

- [ ] **Step 3: 实现固定观测器**

只运行：

```python
["/usr/local/bin/capturectl", "still"]
```

timeout 20 秒，解析 `{"ok":true,"result":{"sha256":"..."}}`；不接受调用方传入命令或路径。

- [ ] **Step 4: 删除执行 API 的自报上下文**

`Controller.execute(plan_id)` 内部调用 observer；protocol 的 execute 请求字段严格为 `{"command","plan_id"}`。`repairctl execute` 只接受 `plan_id`。

```python
def execute(self, plan_id):
    media_sha256, generation = self.observer.current()
    claimed = self.store.claim_for_execution(plan_id, media_sha256, generation)
    ...
```

- [ ] **Step 5: 运行 Pi 3B 完整测试并提交**

Run: `PYTHONPATH=work/pi3-kvm/src python3 -m unittest discover -s work/pi3-kvm/tests -v`

```bash
git add work/pi3-kvm
git commit -m "fix: verify KVM plans against trusted captures"
```

### Task 5: 停止顺序、执行中取消和审批入口隔离

**Files:**
- Modify: `work/pi3-kvm/tests/test_approval.py`
- Modify: `work/pi3-kvm/tests/test_controller.py`
- Modify: `work/pi3-kvm/src/pi3_kvm/approval.py`
- Modify: `work/pi3-kvm/src/pi3_kvm/controller_server.py`
- Modify: `work/pi3-kvm/bin/repairctl`
- Modify: `work/pi3-kvm/systemd/pi3-kvm-controller.service`

- [ ] **Step 1: 写停止原子性和入口授权测试**

测试 `reject_all("stop")` 同时拒绝 pending/approved/executing；`Controller.stop()` 在调用 Zero 前已经完成拒绝；迟到的 `finish()` 不能覆盖 rejected。规划 handler 拒绝 approve/reject，审批 handler 的来源由构造参数固定且请求中没有 source。服务启动时把遗留 pending/approved/executing 标记为 `controller_restart` 并向 Zero 发一次 emergency release。并发连接使用容量 8 的 semaphore，超过容量的连接立即关闭，不创建无限线程。

- [ ] **Step 2: 运行 RED**

Run: `PYTHONPATH=work/pi3-kvm/src python3 -m unittest work/pi3-kvm/tests/test_approval.py work/pi3-kvm/tests/test_controller.py -v`

Expected: FAIL，旧代码先访问 Zero、只拒绝 pending/approved，并信任 source 字符串。

- [ ] **Step 3: 修改状态转换和停止顺序**

`reject_all` 的条件为 `status IN ('pending','approved','executing')`。`Controller.stop()` 先调用 reject_all，再调用 `zero.emergency_release()`；远端失败仍保留本地 rejected 结果。

`main()` 在绑定 socket 前执行：

```python
store.reject_all("controller_restart")
zero.emergency_release()
```

Zero 暂时离线时记录启动告警但仍启动控制器，使本地状态查询和后续 stop 可用。

- [ ] **Step 4: 分离 Unix socket**

固定路径与权限：

```text
/run/pi3-kvm-controller/control.sock   group pi3-kvm-planner   mode 0660
/run/pi3-kvm-approval/approval.sock    group pi3-kvm-approver  mode 0660
```

规划 socket 仅允许 create_plan、execute、status、stop；审批 socket 仅允许 approve、reject、status、stop，来源固定为 `repairctl`。`repairctl` 不接受 source 参数；后续飞书/微信桥使用独立固定来源进程，不复用 Hermes uid/组。

- [ ] **Step 5: 修正 systemd 目录与组**

```ini
User=pi3-kvm
Group=pi3-kvm-planner
SupplementaryGroups=pi3-kvm-approver
RuntimeDirectory=pi3-kvm-controller pi3-kvm-approval
RuntimeDirectoryMode=0750
Wants=time-sync.target
After=network-online.target time-sync.target
```

服务在绑定后显式把两个 socket chown 到对应固定组；不再使用共享 `/run/pi3-kvm/controller.sock`，避免给整个 `video` 组审批能力。

- [ ] **Step 6: 运行完整测试并提交**

Run: `PYTHONPATH=work/pi3-kvm/src python3 -m unittest discover -s work/pi3-kvm/tests -v`

```bash
git add work/pi3-kvm
git commit -m "fix: isolate KVM planning and approval authority"
```

### Task 6: 审计归档、过期边界和动作 Schema

**Files:**
- Modify: `work/pi3-kvm/tests/test_approval.py`
- Modify: `work/pi3-kvm/src/pi3_kvm/approval.py`
- Modify: `work/pi3-kvm/protocol/kvm-plan-v1.schema.json`
- Add: `work/pi3-kvm/protocol/test-vectors/*.json`

- [ ] **Step 1: 写归档与边界测试**

覆盖：`expires_at == now` 时拒绝；终态记录超过 30 天迁入 `plan_archive` 后四位 plan_id 可复用；未终态记录不能被归档；归档保留完整动作、批准来源、结果和终止时间；启动恢复会把 pending/approved/executing 原子改为 rejected，且迟到结果不能覆盖。

- [ ] **Step 2: 运行 RED**

Run: `PYTHONPATH=work/pi3-kvm/src python3 -m unittest work/pi3-kvm/tests/test_approval.py -v`

- [ ] **Step 3: 增加终止时间与归档事务**

为 `plan` 增加 `finished_at`；创建同结构 `plan_archive` 并增加 `archived_at`。在一个 `BEGIN IMMEDIATE` 事务中先 `INSERT ... SELECT`，再删除超过 30 天的 terminal 行。Controller 启动时执行一次 cleanup。

- [ ] **Step 4: 用 oneOf 固定每种动作契约**

Schema 的 `actions.items` 改为 11 个 `oneOf` 分支，每个分支设置自己的 `required`、`properties` 和 `additionalProperties:false`。例如 press：

```json
{
  "type": "object",
  "required": ["kind", "keys"],
  "additionalProperties": false,
  "properties": {
    "kind": {"const": "press"},
    "keys": {"type": "array", "minItems": 1, "maxItems": 1,
             "items": {"type": "string", "maxLength": 24}}
  }
}
```

- [ ] **Step 5: 运行协议、Pi 测试并提交**

Run: `PYTHONPATH=work/pi3-kvm/src python3 -m unittest discover -s work/pi3-kvm/tests -v`

```bash
git add work/pi3-kvm
git commit -m "fix: preserve approval audit and exact action schema"
```

### Task 7: 可复核安装脚本与密钥信任根

**Files:**
- Create: `work/zero-kbd/install-secure-control.sh`
- Create: `work/pi3-kvm/install-secure-control.sh`
- Create: `work/pi3-kvm/verify-zero-host-key.sh`
- Modify: `work/zero-kbd/tests/test_kvm_ssh_assets.py`
- Create: `work/pi3-kvm/tests/test_install_assets.py`

- [ ] **Step 1: 写静态安装资产测试**

断言 Zero 脚本创建 `zero-kvm-remote` 和 nologin `zero-kvm` 用户、以 0755 安装入口；Pi 脚本创建 planner/approver 组并只把专用 agent 用户加入 planner。host-key 脚本必须要求调用者传入 expected fingerprint，并保持 `StrictHostKeyChecking=yes`。

- [ ] **Step 2: 运行 RED**

Run: `PYTHONPATH=work/pi3-kvm/src python3 -m unittest work/pi3-kvm/tests/test_install_assets.py -v`

- [ ] **Step 3: 实现幂等 Zero 安装**

关键命令固定为：

```sh
getent group zero-kvm-remote >/dev/null || groupadd --system zero-kvm-remote
id zero-kvm >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin --gid zero-kvm-remote zero-kvm
install -o root -g root -m 0755 src/kvmctl-ssh /usr/local/sbin/kvmctl-ssh
install -o root -g root -m 0644 systemd/zero-kvm-executor.service /etc/systemd/system/zero-kvm-executor.service
```

脚本不修改现有管理员 authorized_keys；只输出待追加的精确 forced-command 行供管理员核对。

- [ ] **Step 4: 实现 Pi 安装与 host key 核验**

`verify-zero-host-key.sh HOST EXPECTED_SHA256 OUTPUT` 用 `ssh-keyscan` 写临时文件、`ssh-keygen -lf` 计算指纹，精确相等后原子安装到 `/var/lib/pi3-kvm/keys/known_hosts`；不相等立即退出且不覆盖旧文件。

- [ ] **Step 5: Shell 语法、静态测试和提交**

Run: `bash -n work/zero-kbd/install-secure-control.sh work/pi3-kvm/install-secure-control.sh work/pi3-kvm/verify-zero-host-key.sh`

```bash
git add work/zero-kbd work/pi3-kvm
git commit -m "feat: add reproducible secure control installers"
```

### Task 8: 两机部署与真实抢占验收

**Files:**
- Create: `docs/hardware/kvm-secure-control-status.md`

- [ ] **Step 1: 部署前备份与 Linux 全量测试**

在两机把被替换文件复制到带 UTC 时间戳的 `/var/backups/` 子目录。先把测试复制到 `/tmp`，分别运行 Zero 和 Pi 3B 完整测试；任何失败停止部署。

- [ ] **Step 2: 人工核对 Zero ED25519 指纹**

从已建立的管理员 SSH 会话执行 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`，与 Pi 安装命令的 expected fingerprint 逐字符核对。记录指纹，不记录私钥或密码。

- [ ] **Step 3: 安装服务和 forced command**

Zero authorized_keys 仅加入由 Pi 公钥文件生成的一行：

```sh
public_key=$(cut -d' ' -f2 /var/lib/pi3-kvm/keys/zero_executor.pub)
printf 'restrict,command="/usr/local/sbin/kvmctl-ssh" ssh-ed25519 %s pi3-kvm-executor\n' "$public_key"
```

验证 `id`、PTY、端口转发和非 `request` 命令均失败；固定 status 请求成功。

- [ ] **Step 4: 无可见输入的安全测试**

验证非法 schema、过期、generation 变化、截图变化、重放和超预算计划都不会调用 HID/USB 动作。批准并执行一次 `release_all`，重复计划由 Zero 拒绝。

- [ ] **Step 5: 用户打开记事本后做真实抢占测试**

创建包含两段长文本的计划并批准；第一段开始输入后长按 KEY3 1.5 秒。预期：输入在一个字符报告周期内停止，后续动作不出现，三个 HID 接口为零报告，状态最终为 SAFE。再用远程 `stop` 重复一次。

- [ ] **Step 6: 重启与权限验收**

重启两机后确认：Zero 默认 SAFE；规划 uid 不能连接审批 socket；approver 不能取得 Zero SSH 私钥；服务 `NRestarts=0`；执行器/控制器 socket owner、group、mode 精确匹配设计。

- [ ] **Step 7: 记录证据并提交**

文档逐项记录命令、退出码、服务状态、socket 权限、测试总数和人工观察。未执行的 BIOS、ECM、ISO 引导项目明确标记为待验收。

```bash
git add docs/hardware/kvm-secure-control-status.md
git commit -m "docs: record secure KVM control acceptance"
```

### Task 9: 独立安全复审

**Files:**
- Review only: all commits after `96658c1`

- [ ] **Step 1: 请求独立审查**

审查重点：停止竞争顺序、迟到 execute、键盘写锁、总预算、可信截图、planner/approver 权限、host-key bootstrap、SQLite 归档和部署证据。

- [ ] **Step 2: 修复所有 Critical/Important**

每个问题重新执行 RED→GREEN；不得用文档声明代替行为测试或实机证据。

- [ ] **Step 3: 最终完整验证**

Run: `PYTHONPATH=work/zero-kbd/src python3 -m unittest discover -s work/zero-kbd/tests -v`

Run: `PYTHONPATH=work/pi3-kvm/src python3 -m unittest discover -s work/pi3-kvm/tests -v`

Run: `git diff --check`

Expected: 两端全部通过、部署清单匹配、审查无 Critical/Important。
