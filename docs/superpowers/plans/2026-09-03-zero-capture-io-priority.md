# Zero 冷启动截图 I/O 优先级实施计划

> **For agentic workers:** 按已确认范围在当前任务顺序执行；使用 test-driven-development 和 requesting-code-review。当前环境没有 executing-plans 技能，按本文件检查点执行。

**Goal:** 降低 ISO 启动校验对截图冷加载的磁盘竞争，并完成真实重启回归。

**Architecture:** 仅通过 systemd 设置 Profile 服务为 idle I/O 等级。不修改校验算法、截图协议、超时或权限。

**Tech Stack:** systemd、Python unittest、PuTTY SSH、受限 OpenSSH capture 接口。

## 任务 1：测试先行与最小修改

文件：

- 修改 `H:/py/fix_master/work/zero-kbd/tests/test_profile_assets.py`
- 修改 `H:/py/fix_master/work/zero-kbd/systemd/zero-kvm-gadget.service`
- 更新 `H:/py/fix_master/work/zero-kbd/SHA256SUMS` 中该 unit 的摘要

- [x] 在测试文件增加 `import configparser`，新增测试：

```python
def test_profile_manager_yields_disk_io_to_capture(self):
    unit = configparser.ConfigParser(interpolation=None, strict=False)
    unit.read(ROOT / "systemd" / "zero-kvm-gadget.service", encoding="utf-8")
    self.assertEqual(unit.get("Service", "IOSchedulingClass", fallback=None), "idle")
```

- [x] 运行 `C:/Python313/python.exe -m unittest discover -s work/zero-kbd/tests -p test_profile_assets.py`，确认仅新增测试因 `None != 'idle'` 失败。
- [x] 在 unit 的 `[Service]` 中增加 `IOSchedulingClass=idle`，重跑同一测试并确认通过。
- [x] 计算 unit SHA-256，仅更新发布清单对应行。
- [x] `PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py'` 全量通过；运行 `python3 -m compileall -q src tests`。
- [x] 独立复审修改和测试；只提交本次相关文件，不混入原有脏工作区内容。

## 任务 2：备份部署

- [x] SSH 读取当前 unit 摘要、DropInPaths、服务状态、boot ID，确认无配置漂移。
- [x] 将新 unit 上传至专用 `/tmp/zero-capture-io-priority-*` 暂存路径，核验 SHA-256。
- [x] 在 `/var/backups/zero-capture-io-priority-*` 备份原 unit；使用 `systemd-analyze verify` 校验新 unit。
- [x] 只安装新 unit 到 `/etc/systemd/system/zero-kvm-gadget.service`，执行 `systemctl daemon-reload`。不运行完整安装器，不覆盖配置或 ISO。

## 任务 3：真实开机回归

- [x] 在用户已批准范围内运行 `systemctl reboot`；只重启 `.134`，不控制被控电脑。
- [x] SSH 恢复后，确认 boot ID 变化，记录 `/proc/uptime`、五核心服务状态、USB UDC 状态。
- [x] `systemctl show zero-kvm-gadget.service -p IOSchedulingClass -p MainPID`，并对 `/proc/<MainPID>/task` 中各线程运行 `ionice -p <TID>`，确认实际 idle。
- [x] 确认启动校验线程仍在读 ISO，再调用受限 `ssh zero-kvm-capture@192.168.1.134 kvm-capture still` 三次，不先运行 FFmpeg 预热。
- [x] 分离每次 JSON 元数据和 PNG，核验字节数、SHA-256 与图像，记录耗时；不把整段 SSH/WSL 耗时当作 FFmpeg 耗时。
- [x] 记录回归结果和实际回滚路径至 `H:/py/fix_master/docs/hardware/zero-single-endpoint-status.md`。
- 回滚未触发。如需回滚，恢复备份 unit、`systemctl daemon-reload` 后在已批准范围内重启 Zero；检查新进程的 `ionice -p <PID>`，不能把 daemon-reload 当作已恢复运行时 I/O 等级。
