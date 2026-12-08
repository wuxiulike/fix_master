# AI KVM 端到端状态

> 历史双树莓派链路验收：其中 KEY2 审批、OS LINK、Pi 3 服务和资源数字是当时状态。新单 Zero 测试不依赖 Pi 3，任务级授权台仍未完整实施；最新 Windows 暂停点见 [开发总览](../development/README.md)。

更新时间：2026-09-01

## 当前结论

Pi 3 与 Zero 的受限控制链路、Hermes 隔离运行环境、飞书/微信适配器、Zero USB 键鼠与 Windows RNDIS 已部署。2026-08-31 已用真实 HDMI 输入完成“截图 → DeepSeek 视觉分析 → 计划 → Zero KEY2 实体批准 → 单次执行 → 执行后截图”低风险闭环，并验证同一计划不能重放。飞书和微信均已完成文字入站、模型响应和文字出站；飞书 `kvm_status`、微信 `kvm_screenshot` 和微信 `kvm_observe` 的真实聊天调用均已通过。Windows/Ubuntu ISO 的 KEY2 审批、Zero generation 变化拒绝旧计划和 KEY3 急停也已完成实机验收。2026-09-01 又在真实 ASUS UEFI BIOS 中完成一次经 KEY2 批准的 F7 无损页面切换，并通过执行后截图确认从 EZ Mode 进入 Advanced Mode；尚未进行 BIOS 参数修改、保存或系统安装实战。

## 设备分工

- Pi 3：`wp-pi-3b`，负责 TC358743 采集、DeepSeek 视觉分析、计划存储、Hermes 飞书/微信网关和受限控制器。
- Zero：`wp-pi-zero`，负责 USB 键盘、相对/绝对鼠标、RNDIS/ECM、只读 ISO、小屏幕展示、KEY2 本地批准和 KEY3 急停。
- Pi 3 到 Zero 只使用受限 SSH forced-command；Hermes 账户没有规划、批准或直接 SSH 权限。

## 已部署服务

Pi 3 在线服务：

```text
pi3-kvm-capture.service         active
pi3-kvm-controller.service      active
pi3-kvm-repair-loop.service     active
pi3-kvm-peer-heartbeat.service  active
pi3-kvm-hermes-gateway.service  active
```

Hermes 以独立账户 `pi3-kvm-hermes` 运行，运行时位于 `/opt/pi3-kvm-hermes`，状态目录位于 `/var/lib/pi3-kvm-hermes`。主配置以只读 bind mount 提供；平台凭据由 root 管理的 `/etc/pi3-kvm/hermes-platforms.env` 注入，文件权限为 `root:pi3-kvm-hermes 0640`。模型配置位于 `/etc/pi3-kvm/deepseek.env`，验证过程没有输出密钥值。

Zero 在线服务：

```text
zero-kvm-gadget.service   active
zero-kbd.service          active
zero-mouse.service        active
zero-kvm-panel.service    active
zero-kvm-executor.service active
zero-kvm-network.service  active（仅 OS LINK 时）
```

2026-08-31 Zero 安全关机并通过 USB 2.0 延长线重新启动后按设计进入 SAFE generation 0；完成后续验收后已恢复 USB profile 为（当次 `generation` 为 6，安全切换计数不作为稳定配置记录）：

```json
{"profile":"os_link","target":"windows","usb_profile":"OS LINK"}
```

## Hermes 渠道修复与验证

隔离部署最初没有加载旧 Hermes 的平台环境，因此飞书适配器报 `config validation failed`，微信也没有被加入运行配置。根因是 `FEISHU_*` 和 `WEIXIN_*` 变量仍只存在于旧用户的 `.hermes/.env`。

修复后只迁移飞书/微信前缀的 19 个平台变量，不迁移浏览器、语音或其他无关环境；同时迁移原有 pairing 批准清单。网关日志已验证：

```text
Connecting to feishu...
Connecting to weixin...
[Feishu] Connected in websocket mode (feishu)
[Weixin] Connected account=3cf533bc
Gateway running with 2 platform(s)
Channel directory built: 2 target(s)
```

相关修复提交：`e0995eb fix: load Hermes messaging platform credentials`。

两个渠道随后都出现 `Provider authentication failed`。根因不是平台连接，而是 systemd 网关进程没有加载 `/etc/pi3-kvm/deepseek.env`。服务单元现已通过 `EnvironmentFile` 注入模型配置；验证只检查了密钥非空和长度，没有输出密钥内容。显式 DeepSeek 单次调用返回 `OK`，飞书和微信也都实际收到模型回复。相关修复提交：`4200d42 fix: load Hermes provider credentials`。

首次从聊天中调用 `kvm_status` / `kvm_screenshot` 时，Hermes 报“响应无效”并在连续四次失败后把 MCP 标记为不可达。服务账号直接调用同一后端一直能返回合法结果；根因是 MCP 适配层要求 stdout 只能有一个换行，而 `/usr/local/bin/repair-tool` 输出的是带缩进的单个 JSON 文档。适配层现允许单个格式化 JSON，同时仍保留 64 KiB 上限、末尾换行、严格 JSON 单文档解析、退出码、信封字段和截图完整性校验。部署后以 `pi3-kvm-hermes` 身份实测：状态返回 `idle`，截图对象读取成功。相关修复提交：`537d4dd fix: accept formatted KVM tool responses`。

飞书真实调用 `kvm_status` 后正常返回 `idle` 和上一轮 Windows 桌面分析，日志未出现 MCP 错误；微信真实调用 `kvm_screenshot` 成功取得 336 KB still 帧并通过 SHA-256 校验。随后 `kvm_observe` 暴露出另一处摘要职责混用：用于容忍桌面时钟变化的视觉指纹被错误传给原始 PNG 字节校验，因此 repair-loop 在线程中抛出“图片 SHA-256 与受信截图摘要不一致”并关闭连接。现在上下文同时携带视觉指纹和原始内容 SHA-256：前者只用于计划上下文绑定，后者只用于模型输入前的字节完整性校验。修复加载后，`repair-tool observe` 与 Hermes MCP 适配层均真实返回 `no_action`。微信随后真实调用 `kvm_observe` 和 `kvm_screenshot`，两者都正常返回 `no_signal`；Pi 3 上以采集服务账号复核 `capturectl status` 得到 `signal=false`，证明这是 HDMI 输入确实消失，不是协议或服务故障。相关修复提交：`323108d fix: separate visual and content digests`。

HDMI 源恢复后，`capturectl status` 重新返回 `signal=true`，真实视觉分析识别到 Windows 桌面并返回 `no_action`。随后又连续执行两次只读 `observe`，两次均返回 `no_action`；最终 repair-loop 为 `idle`、`verification_failures=0`、`pending_plan_id=null`，没有创建或执行计划。Pi 3 的 capture、controller、repair-loop、peer-heartbeat、Hermes gateway 五个服务均为 `active + enabled`；Zero 保持 `OS LINK / Windows` generation 45，gadget、keyboard、mouse、panel、executor 均为 `active + enabled`，network 为按 profile 动态启动的 `active + static`。

## Zero USB 实机验证

Windows 当前枚举到同一个 `VID_1D6B&PID_0104` USB Composite Device 下的：

- Remote NDIS Compatible Device
- HID Keyboard Device
- 两个 HID-compliant mouse 接口
- 对应 USB 输入设备接口

RNDIS 网卡名称为“以太网 2”，状态 `Up`、链路速率 426.0 Mbps，地址为 `10.55.0.48/24`。Zero 的 `usb0` 为 `10.55.0.1/24`，dnsmasq 已向 Windows 发出 DHCPACK。Windows 绑定 `10.55.0.48` 访问 `1.1.1.1` 成功，证明 USB 网络转发有效；Zero 本机 ICMP 输入被防火墙策略阻断，不影响转发。

急停、控制器启动恢复和 repair-loop 停止钩子会按设计把 Zero 切回 SAFE。完成安全回退后，需要重新选择 `OS LINK / WINDOWS` 才会恢复 RNDIS。

## HDMI 与视觉模型当前证据

采集设备与驱动在线：`/dev/video0` 为 unicam，媒体链路连接 `tc358743 10-000f`，采集服务为 active。真实输入时 `capturectl status` 返回 `signal=true`，DV timings 为 1280×960p60，像素时钟 108 MHz。

```text
执行后截图：still-20260831T001019-ba883a7c.png
文件大小：1143178 bytes
原始文件 SHA-256：1ba95ffad8ebd92d6022b596b49a79daed54881c777f6f70ec139a8870940535
```

静态截图真实 API 调用成功，模型返回合法 JSON 并判断当前 Windows 桌面无需动作。5 秒动态片段真实 API 调用也成功，模型返回 `page_type=os`、`confidence=0.95`、`actions=[]`；本地 MP4 只在 Pi 3 上转换为模型媒体，没有直接上传 MP4。

首次执行测试暴露出原始 PNG SHA-256 对桌面时钟和光标过敏：两张相隔 6 秒、肉眼内容相同的截图只有 0.09798177083333334% 像素变化，平均通道绝对差为 0.06164225260416667，但原始 SHA-256 完全不同。控制器现改用 256 位灰度结构和亮度视觉指纹绑定计划。后续静止桌面连续 5 次采样发现指纹会在同一位上出现 0/1 位抖动，导致两个已由 KEY2 批准的 Ubuntu ISO 计划被安全拒绝；执行边界现仅允许最多 1/256 位汉明距离，2 位及以上仍拒绝。新增边界测试后 Pi 3 全套 212 项测试通过，真实 Ubuntu ISO 计划随后成功执行。Zero generation、120 秒有效期、原始内容 SHA-256 和实体审批校验保持不变。相关修复提交：`8a5e737 fix: tolerate one-bit visual fingerprint jitter`。

## KEY2 本地批准与单次执行

计划 `9570` 绑定真实 Windows 桌面视觉指纹和 Zero generation 40，动作只有 `release_all`。用户在 Zero 小屏幕旁长按 KEY2 后，Pi 3 记录：

```text
status=executed
approved_by=local_key2
result.executed=true
result.plan_id=9570
```

第二次请求执行 `9570` 返回“计划不是已批准状态”，Zero 没有再次执行，证明防重放有效。此前计划 `2927` 和 `3136` 虽然均获得 `local_key2` 批准，但因原始截图哈希变化被安全拒绝，没有向目标电脑发送输入；这两次失败是视觉指纹修复的实机复现证据。

执行后重新截图成功，视觉指纹与计划前一致。控制器重启触发 SAFE 回退后，已重新选择 `OS LINK / Windows`；最终状态为 generation 41，Zero 的 gadget、panel、executor、keyboard 和 mouse 服务均为 active。

另创建了未批准计划 `8701`，等待超过有效期后再尝试软件批准，系统返回“计划已过期”并保持 rejected，未执行任何输入，证明 120 秒有效期校验有效。

## ISO、generation 与 KEY3 实机验收

- 计划 `3142` 绑定 Zero generation 45，动作只有 `release_all`；Zero 切到 SAFE generation 46 后再批准执行，控制器返回“计划上下文已变化”并把计划置为 rejected，没有向 Zero 发送动作。
- Windows ISO 计划 `8176` 由 `local_key2` 批准并单次执行。Zero 进入 `windows_iso` generation 48；Windows 枚举 K: `Linux File-CD Gadget USB Device`、三个 HID、Mass Storage 和 Composite，全部为 OK；Gadget LUN 指向 `Win11_25H2_Chinese_Simplified_x64_v2.iso` 且 `ro=1`。
- KEY3 长按后两条独立安全路径依次把 generation 49 推进到 50、51：执行器并发取消先释放 HID 并进入 SAFE，面板本地固定命令再次确保 SAFE。gadget、keyboard、mouse、panel、executor 的 PID 均不变，`NRestarts=0`；RNDIS 和光驱被清理，Windows 只保留三个 HID 与 Composite。
- Zero 安全关机后通过 USB 2.0 延长线重新启动，默认进入 SAFE generation 0；三个 HID 与 Composite 均为 OK，六个相关服务状态符合 profile 设计。
- Ubuntu ISO 计划 `6955` 在 1 位视觉抖动修复后由 `local_key2` 批准并单次执行。Zero 进入 `ubuntu_iso` generation 5；Windows 枚举 K: 只读光驱，LUN 指向 `ubuntu-26.04.1-desktop-amd64.iso` 且 `ro=1`，光驱、三个 HID、Mass Storage 和 Composite 全部为 OK。
- 最终已恢复 `OS LINK / Windows` generation 6；Windows 的 RNDIS、三个 HID 与 Composite 全部为 OK。
- Pi 3B 上以已部署代码和实际 `pi3-kvm-agent` 服务账号、独立临时状态文件执行三次验证失败故障注入，返回依次为 `retry`、`retry`、`stopped`；持久文件记录 `verification_failures=3`、`stopped=true`，重建 RepairLoop 后仍保持 stopped。隔离测试没有连接真实控制器或 Zero；在线 repair-loop 保持 idle、失败数 0。

## BIOS 实机 F7 验收（2026-09-01）

- Pi 3 采集到 ASUS PRIME Z690-P D4 的 UEFI BIOS EZ Mode，画面清晰且 `capturectl status` 返回 `signal=true`。
- 最初两个经 KEY2 批准的 F7 计划在 Zero 写入层返回 `Errno 108: Cannot send after transport endpoint shutdown`，执行后截图仍为 EZ Mode，因此没有把命令返回或批准状态误报为成功。
- SAFE/ISO 等无网卡 profile 原先仍在 USB 设备顶层声明 `0xEF/0x02/0x01`。现改为标准的接口级类别 `0x00/0x00/0x00`；只有带 RNDIS/ECM 的 OS LINK profile 保留 IAD 复合设备类别 `0xEF/0x02/0x01`。
- Zero 重启后 profile 服务原先只在内存中返回 SAFE generation 0，没有创建 `/run/zero-kvm/status.json`。现会在服务启动时写入 SAFE generation 1，不调用 Gadget 命令、不重建 USB。
- 部署启动状态修复时使用一次性 systemd 运行时覆盖，只重启 profile 管理进程。UDC 在重启前后均保持 `configured`；覆盖随后已删除，正常的安全启动/停止钩子已恢复。
- 数据接触恢复后，Zero UDC 为 `configured / high-speed`。计划 `0718` 绑定 generation 1，动作仅为单次 F7；记录为 `approved_by=local_key2`、`status=executed`、`result.executed=true`。
- 执行后截图明确显示 `ASUS UEFI BIOS Utility - Advanced Mode`，证明按键实际到达目标 BIOS。再次执行 `0718` 返回“计划不是已批准状态”，防重放有效；Zero 最终仍为 SAFE generation 1，UDC 为 `configured / high-speed`，五个核心服务全部 active。
- 目标电脑在一次 USB 重新插入期间出现无响应并被重启；现有证据不能确定原因，未把该现象归因于某一软件修改。后续热插拔测试应继续逐次观察，不做连续快速重绑。

## 自动测试

2026-09-01 在当前工作树运行：

```text
Pi 3：212 tests，OK
Zero：229 tests，OK（5 skipped）
git diff --check：通过（用户已有文档的换行警告除外）
```

跳过项是目标平台限定的测试；Zero 实机服务、Unix socket 和 USB 枚举另有在线证据。

## 资源采样

采样时间：Zero 为 2026-08-31 08:10，Pi 3 为 2026-08-31 04:17（均为空闲状态）。

Zero：

```text
内存：425 MiB 总量，168 MiB used，256 MiB available
Swap：424 MiB 总量，0 B used
根分区：29 GiB 总量，17 GiB used，11 GiB available，62%
```

Pi 3：

```text
内存：905 MiB 总量，524 MiB used，380 MiB available
Swap：904 MiB 总量，33 MiB used
根分区：58 GiB 总量，9.1 GiB used，47 GiB available，17%
Hermes 主进程 RSS：280432 KiB
Hermes MCP 工具进程 RSS：75528 KiB
Hermes 主进程 1 秒空闲 CPU 采样：1.0%
```

`ps` 的进程生命周期平均 CPU 曾显示较高数值，不能代表空闲瞬时负载；这里记录的是 `top` 第二次采样值。

## 剩余验收

1. 真实目标电脑上的“动作后连续三次未达到预期”故障注入；已部署代码的服务账号隔离测试和持久化恢复均通过，但尚未故意向目标电脑制造三次失败。
2. BIOS 无损导航已通过；BIOS 参数修改、保存以及系统安装/抢修实战仍待验收，这些步骤会重启并可能修改目标电脑，需单独明确授权。
3. Linux 目标机 ECM、目标电脑重启和多轮重复拔插验收。
