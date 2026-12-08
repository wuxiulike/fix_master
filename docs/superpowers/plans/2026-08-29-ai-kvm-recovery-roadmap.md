# AI 视觉抢修 KVM 实施路线图

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将已确认的 AI 视觉抢修 KVM 设计拆成五个可独立测试、部署和回退的实施阶段。

**Architecture:** Pi 3 负责 HDMI 采集、视觉分析、审批与编排；一代 Zero WH 只负责 USB 键鼠、只读 ISO、USB 网络和本地面板。阶段之间只通过版本化 JSON 协议连接，任何阶段失败都不得破坏现有 SAFE 键盘能力。

**Tech Stack:** Python 3、`unittest`、V4L2/FFmpeg、Linux ConfigFS USB Gadget、systemd、ST7789/SPI、lgpio、OpenSSH forced command、Hermes、DeepSeek OpenAI-compatible API

---

## 固定边界

- Pi 3：`192.168.1.141`，实际为 Raspberry Pi 3 Model B Rev 1.2。
- Zero：`192.168.1.134`，一代 Raspberry Pi Zero WH。
- 不把 SSH 密码、DeepSeek API key、Hermes/飞书/微信凭据写入仓库。
- ISO 文件只存放在 Zero 的 `/srv/zero-kvm/images/`，不提交 Git。
- Zero 启动和任何故障回退都进入 `SAFE`：键盘＋鼠标，无 ISO、无 USB 网卡。
- Hermes 即使开启 YOLO，也不能获得 Zero 的任意 shell。
- 磁盘清除、格式化、安装确认和 BIOS 保存必须逐批审批。

## 阶段与验收门

| 阶段 | 实施计划 | 独立产物 | 进入下一阶段的硬门槛 |
|---|---|---|---|
| 1 | `2026-08-29-ai-kvm-01-pi3-capture.md` | Pi 3 截图、短视频、信号状态和哈希 | 无信号不阻塞；有信号能生成可读图片/视频 |
| 2 | `2026-08-29-ai-kvm-02-zero-local-io.md` | USB 鼠标、本地屏幕、摇杆、紧急停止 | 键盘回归通过；KEY3 脱网可释放键鼠 |
| 3 | `2026-08-29-ai-kvm-03-zero-usb-profiles.md` | SAFE、双 ISO、OS-LINK 和 NAT | 每个配置可枚举；任意失败自动回 SAFE |
| 4 | `2026-08-29-ai-kvm-04-secure-control-approval.md` | forced-command SSH、一次性计划审批 | 未批准零动作；过期/篡改/重放均拒绝 |
| 5 | `2026-08-29-ai-kvm-05-vision-hermes-e2e.md` | 视觉动作规划、飞书/微信审批、闭环验证 | 完成一次 BIOS/安装界面受控操作闭环 |

## 文件边界

```text
work/
├── pi3-kvm/
│   ├── src/pi3_kvm/          # 采集、审批、模型与编排
│   ├── bin/                  # 人工诊断 CLI
│   ├── config/               # 无秘密的示例配置
│   ├── systemd/              # Pi 3 服务单元
│   └── tests/                # 纯本地测试和远程实机验收脚本
├── zero-kbd/                 # 保留现有名称，增量扩展，避免一次性迁移
│   ├── src/                  # HID、面板、USB 配置、kvmctl
│   ├── config/               # 白名单和示例配置
│   ├── systemd/              # Zero 服务单元
│   └── tests/                # 单元与资产测试
└── shared/
    ├── protocol/             # JSON Schema；不放可执行代码
    └── test-vectors/         # 正常、过期、篡改和重放样例
```

`work/zero-kbd` 暂不重命名。目录名不是运行时安全边界，保留它可以避免无收益的迁移；服务对外名称逐步使用 `zero-kvm-*`。

## 统一验证命令

本机静态与单元测试：

```powershell
python -m unittest discover -s work/zero-kbd/tests -p "test_*.py" -v
python -m unittest discover -s work/pi3-kvm/tests -p "test_*.py" -v
git diff --check
```

Expected: 所有测试 `OK`，`git diff --check` 无输出。

Pi 3 部署后：

```bash
sudo systemctl --no-pager --full status pi3-kvm-capture pi3-kvm-controller
journalctl -u pi3-kvm-capture -u pi3-kvm-controller -n 100 --no-pager
```

Zero 部署后：

```bash
sudo systemctl --no-pager --full status zero-kvm-gadget zero-kbd zero-kvm-panel zero-kvm-executor
journalctl -u zero-kvm-gadget -u zero-kbd -u zero-kvm-panel -u zero-kvm-executor -n 100 --no-pager
```

Expected: 服务为 `active`，日志无循环重启、卡键或 Gadget 残留错误。

## 提交纪律

- 每个任务先写失败测试，再写最小实现。
- 每个任务单独提交，提交信息使用对应子计划给出的文本。
- 实机配置修改前先创建带日期的备份。
- 不把远端机器的 `/etc`、密钥或 ISO 反向复制进仓库。
- 一个阶段的实机验收未通过，不开始下一阶段。

## 全局完成条件

- Pi 3 可按需生成截图、前后帧和 3/5/10 秒短视频。
- Zero 可稳定提供键盘、鼠标、Windows/Ubuntu 只读光驱和受限 USB 网络。
- 本地屏幕准确显示状态，KEY3 长按不依赖网络即可紧急停止。
- 每个远程动作组都绑定媒体哈希、状态版本、过期时间和一次性计划 ID。
- 飞书或微信批准与 Zero KEY2 长按批准均可用，任意批准只执行一次。
- 动作后重新观察；连续三次未达到预期即停止。
- 所有敏感操作有审计记录，但日志不包含密钥、令牌和 ISO 内容。
