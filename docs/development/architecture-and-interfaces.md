# 架构、模块与接口开发手册

适用版本：2026-09-03 归档代码。最新状态/暂停要求见 [总览](README.md)。本页描述实现，不是立即执行硬件命令的授权。

## 1. 两代架构

```text
历史已验证链路：
微信/飞书 → Pi 3 Hermes → 固定 MCP → repair-loop / controller
                          ↑                ↓ 受限 SSH
目标 HDMI → Pi 3 TC358743 → 视觉分析       Zero → USB → 目标电脑

最新端点实测链路：
独立开发机 Agent ──受限采集 SSH──→ Zero TC358743 ← 目标 HDMI
        └────维护/受限执行──────→ Zero Gadget ──USB──→ 目标电脑

已批准、待完整实现的产品控制面：
Web/微信/飞书 → WSL2 任务/授权/视觉/审计 → 同一个 Zero 端点
```

最新实测由开发 Agent 调度，不等于完整 WSL2 产品服务已经上线。新拓扑不让正在被抢修的电脑运行控制面；目标关机或重装不得中断 Agent。Zero 不持有模型/平台密钥。

## 2. 源码职责索引

路径均相对仓库根目录，GitLab 可直接打开。

### Zero 端点

| 文件/目录 | 职责与关键约束 |
| --- | --- |
| [keymap.py](../../work/zero-kbd/src/keymap.py) | US HID 键码、ASCII、别名、组合键、8 字节键盘报告 |
| [service.py](../../work/zero-kbd/src/service.py)、[kbdctl](../../work/zero-kbd/src/kbdctl) | Unix socket 键盘服务与 CLI；有界请求/写入/释放 |
| [mouse.py](../../work/zero-kbd/src/mouse.py)、[mouse_service.py](../../work/zero-kbd/src/mouse_service.py)、[mousectl](../../work/zero-kbd/src/mousectl) | 相对/绝对鼠标编码、状态与本地命令 |
| [kvm-release-all](../../work/zero-kbd/src/kvm-release-all) | 分别释放所有存在的 HID，缺失鼠标不阻碍单键盘模式 |
| [profile.py](../../work/zero-kbd/src/profile.py) | 七模式白名单、清单解析、代际递增 |
| [profile_service.py](../../work/zero-kbd/src/profile_service.py) | 后台完整摘要校验、身份缓存、串行切换、状态发布/失败 SAFE |
| [profilectl](../../work/zero-kbd/src/profilectl) | 固定 CLI 到 JSON/socket，不能传介质任意路径 |
| [zero-kvm-gadget](../../work/zero-kbd/src/zero-kvm-gadget) | ConfigFS 建立/解绑/清理、固定 USB 标识、按模式选 HID/存储/网络 |
| [media_policy.py](../../work/zero-kbd/src/media_policy.py) | CD-ROM 内核容量门槛、Windows raw disk 的 MBR/FAT32 有界结构校验 |
| [zero-kvm-network](../../work/zero-kbd/src/zero-kvm-network) | dnsmasq/nftables、USB 公网转发与内网隔离、原转发状态恢复 |
| [zero-kvm-service-stop](../../work/zero-kbd/src/zero-kvm-service-stop) | 区分干净停止与异常恢复的 Gadget 清理路径 |
| [kvm_executor.py](../../work/zero-kbd/src/kvm_executor.py) | 固定动作、Profile 能力检查、代际/过期/反重放、并发取消、旧批准同步 |
| [kvmctl-ssh](../../work/zero-kbd/src/kvmctl-ssh)、[kvmctl-shell](../../work/zero-kbd/src/kvmctl-shell) | `request` forced-command，不开放 shell/SFTP |
| [zero_capture.py](../../work/zero-kbd/src/zero_capture.py) | 1280×720 按需 PNG；状态/截图分开，信号与格式边界 |
| [kvm-capture-ssh](../../work/zero-kbd/src/kvm-capture-ssh) | 只允许 status/still，flock 非阻塞互斥 |
| [zero-kvm-capture-setup](../../work/zero-kbd/src/zero-kvm-capture-setup) | 开机等待节点，写入 EDID，有界重试 |
| [panel_model.py](../../work/zero-kbd/src/panel_model.py)、[panel_service.py](../../work/zero-kbd/src/panel_service.py) | 菜单状态机、GPIO、显示刷新、Profile 请求与本地急停 |
| [sh1106.py](../../work/zero-kbd/src/sh1106.py) | 128×64 SPI OLED 驱动与页面缓冲 |
| [build_windows_usb.py](../../work/zero-kbd/tools/build_windows_usb.py) | 仅在开发机执行的 Windows ISO → FAT32 raw image 构建/回读校验 |
| [build-driver-iso](../../work/zero-kbd/src/build-driver-iso) | 构建离线 RNDIS ISO；小介质尾部扩展到 1 MiB |
| [install-secure-control.sh](../../work/zero-kbd/install-secure-control.sh)、[systemd](../../work/zero-kbd/systemd) | 安装账户、公钥、权限、程序、EDID、服务；不是无影响的更新命令 |

`zero-kbd-gadget` 与同名旧 unit 仍保留为最初键盘实现，正式 Profile 服务与其互斥，不同时启动。

### 旧 Pi 3 控制面（迁移基础，不是新端点依赖）

| 模块 | 职责 |
| --- | --- |
| [capture.py](../../work/pi3-kvm/src/pi3_kvm/capture.py)、[capture_server.py](../../work/pi3-kvm/src/pi3_kvm/capture_server.py) | 信号探测、still/短 clip、限权 Unix socket、受控产物路径 |
| [context_observer.py](../../work/pi3-kvm/src/pi3_kvm/context_observer.py) | 服务端读取 Zero 代际与当前画面，分离内容摘要和视觉指纹 |
| [media_prepare.py](../../work/pi3-kvm/src/pi3_kvm/media_prepare.py)、[vision_client.py](../../work/pi3-kvm/src/pi3_kvm/vision_client.py) | 受限图片/抽帧媒体、真实字节校验、固定视觉 API、结构化结果 |
| [plan_validator.py](../../work/pi3-kvm/src/pi3_kvm/plan_validator.py) | 模型动作 schema、风险/范围验证，拒绝未知字段/动作 |
| [approval.py](../../work/pi3-kvm/src/pi3_kvm/approval.py) | 计划、一次批准、过期、原子领取、审计存储 |
| [controller_server.py](../../work/pi3-kvm/src/pi3_kvm/controller_server.py) | 分离 planner/approver/emergency 权限，执行前再次核对上下文 |
| [zero_client.py](../../work/pi3-kvm/src/pi3_kvm/zero_client.py) | 固定主机/身份/known_hosts 的 forced-command 请求，有限生命周期 |
| [repair_loop.py](../../work/pi3-kvm/src/pi3_kvm/repair_loop.py) | 观察→计划→等待批准→执行→再观察；三次验证失败持久化停止 |
| [peer_heartbeat.py](../../work/pi3-kvm/src/pi3_kvm/peer_heartbeat.py) | 受限健康发布和旧本地批准同步，有超时/锁/停止边界 |
| [hermes_tool_server.py](../../work/pi3-kvm/src/pi3_kvm/hermes_tool_server.py) | 五个固定 MCP 工具、单 JSON 信封与媒体读取 |
| [bin](../../work/pi3-kvm/bin)、[Hermes skill](../../work/pi3-kvm/hermes/skills/visual-repair/SKILL.md) | 运维 CLI、固定 repair-tool 包装和模型使用说明 |

共享契约：[kvm-plan.schema.json](../../work/shared/protocol/kvm-plan.schema.json)，相应合法/过期/未知动作/额外字段测试向量位于 [test-vectors](../../work/shared/test-vectors)。

## 3. USB Profile：现行七模式

USB VID 为实验用 `0x1d6b`，PID/设备版本按模式固定。它们是实验标识，不代表合法量产 USB 身份。

| CLI 参数 | 状态名称 / 屏幕标签 | USB functions | PID / bcdDevice |
| --- | --- | --- | --- |
| `safe` | `safe` / SAFE | 键盘 | 0104 / 0200 |
| `boot-windows` | `boot_windows` / WIN BOOT | 键盘 + Windows 只读存储 | 0105 / 0201 |
| `boot-ubuntu` | `boot_ubuntu` / UBU BOOT | 键盘 + Ubuntu 只读磁盘 | 0106 / 0202 |
| `runtime` | `runtime` / RUNTIME | 键盘 + 相对鼠标 + 绝对鼠标 | 0107 / 0203 |
| `net-driver` | `net_driver` / NET DRIVER | 键盘 + 相对鼠标 + 驱动只读光驱 | 0108 / 0204 |
| `net-windows` | `net_windows` / NET WIN | 键盘 + 相对鼠标 + RNDIS | 0109 / 0205 |
| `net-linux` | `net_linux` / NET LINUX | 键盘 + 相对鼠标 + ECM | 010a / 0206 |

键盘始终 `/dev/hidg0`、报告 8 字节。相对鼠标在提供时为 `/dev/hidg1`、报告 4 字节。绝对鼠标只在 RUNTIME 中提供 `/dev/hidg2`、报告 6 字节。NET 模式不接受绝对鼠标动作。

无网卡模式使用接口级设备类别 `00/00/00`；RNDIS/ECM 模式使用 `EF/02/01`。旧版把 IAD 类别放到 BIOS 无网卡模式导致 HID 不兼容，已修正。网络 function 顺序与独立 PID/版本避免 Windows 复用旧错误缓存。

### 切换事务

```text
写 switching 标志 → 拒绝新输入 → 释放当前 HID
→ 停止按需服务 → 解绑 UDC → 清理旧 functions
→ 创建新组合 → 绑定并核对节点 → 启动所需服务
→ 原子写状态/递增 generation → 清除 switching 标志
失败 → 尝试释放/清理并恢复 SAFE → 返回错误（不无限循环）
```

没有主机连接时避免向未连接 HID 等待释放；单键盘模式没有鼠标不是错误。失败 SAFE 本身若失败，错误仍应可见，不能宣称已安全恢复。`generation` 是运行上下文标记，不是永久设备版本；Profile 切换、恢复等会使旧计划失效。

## 4. 介质策略和配置

配置模板：[zero-kvm.json.example](../../work/zero-kbd/config/zero-kvm.json.example)。受管配置位于 `/etc/zero-kvm/config.json`，介质在 `/srv/zero-kvm/images`。

- `images.boot_windows / boot_ubuntu / net_driver` 是 root 管理的固定路径；远程请求不能指定路径。
- `windows_media_type` 只允许 `cdrom` 或 `disk`；旧配置缺省仍为 `cdrom`。
- 当前部署显式 `disk`，指向 `windows-uefi.img`；Ubuntu 固定普通磁盘，驱动盘固定 CD-ROM。
- 所有 LUN 只读 `ro=1`；本次 Windows 固定 `cdrom=0 / removable=0`。
- CD-ROM 允许范围为 `300×2048=614400` 到 `(256×60×75−1)×2048=2359293952` 字节。大 ISO 不能通过改后缀绕过。
- disk 小块检查要求普通文件、512 字节对齐、MBR 签名、唯一 `0xEF` 分区/LBA2048、边界刚好到文件尾、FAT32 BPB 和容量一致。读取使用无缓冲 `512+512` 字节；这是结构门槛，不代替全文件树验证。
- 后台完整 SHA256 校验绑定 `dev/ino/size/mtime_ns/ctime_ns` 与清单；未完成、已变更或失败均拒绝激活。
- **现实现仍每次 Profile 服务启动校验整批介质一次**，通过 `IOSchedulingClass=idle` 降低 I/O 竞争。早期设计的“只在导入/空闲复核、不在开机全读”尚未实施，不能写为现状。
- 公共状态字段仍名为 `iso_sha256`，即使指向 raw `.img` 也承载当前介质整文件摘要，没有改协议字段名。

## 5. 键鼠命令与语义

本地维护 CLI（获准操作窗口内执行，当前暂停不运行）：

```sh
kbdctl type 'hello world'
kbdctl press ENTER
kbdctl press DEL
kbdctl press F2
kbdctl combo CTRL ALT DELETE
kbdctl release-all
mousectl move relative 20 -10
mousectl move absolute 10000 12000
mousectl click left
mousectl scroll -1
mousectl release-all
```

`type` 最长 1024 字符；支持的是 US ASCII 按键映射，不是粘贴 Unicode。输入法是目标机状态，HID 不知道它是否为中文；`GUI SPACE` 只在看图确认需要切换时使用，不能每次无条件发送。

键盘请求由 `/run/zero-kbd.sock` 提供，每个动作后发送释放报告。服务处理 EAGAIN/EWOULDBLOCK/InterruptedError 的有界重试；短写、断连及释放错误可见。客户端 120 秒等待覆盖长文本/40ms 报告间隔。鼠标 socket 为 `/run/zero-mouse.sock`；绝对鼠标释放保留最后坐标，写失败不提前更新坐标。

CLI 返回 `ok` 只证明本地请求/发送成功，不证明目标按预期响应。必须用动作后画面验证；不知道当前焦点时不盲发 Enter、Delete 或组合键。

## 6. 截图与传输契约

### Zero 当前实现

- 开机 oneshot `zero-kvm-capture-ready.service`：等待 V4L 节点并加载 `/usr/local/share/zero-kvm/two-lane.edid`；总启动预算 40 秒，setup 最多三轮。
- 每次 status 查询 `/dev/v4l-subdev0 --query-dv-timings`，命令超时 5 秒。
- still 先查信号，再设置 `/dev/video0 --set-dv-bt-timings query`，使用 FFmpeg `uyvy422 / 1280x720`，跳过前 30 帧，取一帧 PNG；FFmpeg 限时 10 秒。
- PNG 必须有签名/IHDR、尺寸正好 1280×720，最大 8 MiB。
- 不常驻转码，不向调用方开放设备节点、路径、分辨率、任意 FFmpeg 参数。
- `flock -n` 对 status/still 共享互斥，忙时返回 `ok=false`、`error="capture_error"`、`detail="capture_busy"`，退出码1；不要把capture_busy当成顶层error值，也不要启动并发探测抢占正常截图。

SSH 用户 `zero-kvm-capture` 只允许原始命令：

```text
kvm-capture status
kvm-capture still
```

still 成功的 stdout 为 **一行 JSON + 换行 + 二进制 PNG**，不是纯 JSON，也不是 PNG 文件本身。元数据字段为 `ok`、`signal`、`width`、`height`、`bytes`、`sha256`、`captured_at_ns`。客户端分开解析，检查退出码、长度、PNG、尺寸和 SHA256 后才能保存/使用；PowerShell 文本重定向不适合原样保存二进制 stdout。

错误应区分 `no_signal`、`capture_error`/`capture_busy`、SSH 传输/认证错误。当前 `status()` 将非零 DV timings 查询统一映射为无信号，因此该响应本身不能细分物理断线与底层探测失败；需要日志交叉核对，不能自动编造“纯黑画面”。

### Pi 3 历史实现

Unix socket 采集支持 still 与有限秒数 clip。有效输入曾为 1280×960p60，显式 UYVY422；通用 EDID 导致 1080p60 请求四 lane，而物理只有两 lane。定制 EDID 不再宣传不合适时序。Zero 当前固定 720p 接口不能与旧 Pi 3 可变输入接口直接互换。

## 7. 控制协议与信任边界

受限执行 SSH 用户为 `zero-kvm`，只允许 `request`，stdin/stdout 为换行结束的 JSON，单条上限 64 KiB。桥接到 `/run/zero-kvm-executor/executor.sock`；SSH wrapper 等待上限 135 秒，执行器动作预算 110 秒。

v1 计划字段：

| 字段 | 约束/含义 |
| --- | --- |
| `version` | 固定 1 |
| `plan_id` | 四位数字字符串；服务端产生，执行后不能重放 |
| `created_at / expires_at` | 非负时间；控制面限制计划有效期 120 秒 |
| `media_sha256` | 64 位十六进制；旧控制面用于视觉上下文指纹，不可当 PNG 字节摘要 |
| `state_generation` | 至少 1，与 Zero 当前代际一致 |
| `actions` | 1–32 项，禁止额外字段/未知动作 |

动作包括 `press`、`combo`、`type`、`mouse_move`、`mouse_click`、`mouse_scroll`、固定 ISO/网络/SAFE 选择和 `release_all`。schema 只是第一层；执行器还验证键码、取值、耗时和当前 Profile 能力。SQLite `/var/lib/zero-kvm/executed.sqlite3` 保存领取/执行身份及停止状态；不能通过断线后重复发同一计划“确认是否成功”。

执行 SSH 与采集 SSH 使用不同密钥/账户，不允许 shell、SFTP 或任意路径。公钥文件 root 管理，服务账户仅有读取其自身密钥授权所需权限。固定主机指纹校验不可关闭。

旧 Pi 3 的 planner、approver、media、emergency 通过独立账户/组/socket 分离。Hermes 不拥有 Zero 私钥，不拥有批准/执行 socket；模型不能通过声明 `approved_by` 或把请求描述成“低风险”获得权限。

## 8. 视觉模型与 Hermes

现有视觉客户端固定模型 `deepseek-v4-flash-vision-exp`，API `https://api.deepseek.com/chat/completions`，响应上限 4 MiB、HTTP 等待 120 秒、禁止跳转到任意端点。模型认证通过受限 env 文件提供，不向日志输出值。

图片内容完整性与上下文稳定性是两个不同概念：

- 原 PNG SHA256：校验给模型看的确实是采集到的字节。
- 视觉指纹：容忍桌面时钟等微小变化，绑定动作计划；旧实现为 256 位结构/亮度指纹，执行边界最多容忍 1 位差，2 位即拒绝。
- 视觉结果/动作要过 schema 与风险验证；看图成功不等于执行成功。

旧 repair-loop 有持久化 idle/待计划/待验证/停止状态，连续三次验证未达预期进入 stopped；隔离测试证明重建实例后仍停止。无信号、错误 JSON、模型认证异常时不能沿用旧画面继续执行。

Hermes 结构化 MCP 只暴露：

| 工具 | 能力 |
| --- | --- |
| `kvm_status` | 读状态 |
| `kvm_screenshot` | 获取并校验当前截图 |
| `kvm_observe` | 请求一次视觉观察 |
| `kvm_plan_status` | 查询四位计划号 |
| `kvm_stop` | 独立急停边界 |

没有 approve/execute、任意终端、文件路径或 argv。MCP wrapper 接受末尾有换行的单个 JSON 文档（允许缩进），仍严格拒绝多文档、超 64 KiB、坏信封/非零退出等。旧设计“只能一行 JSON”已被修复，不适用于当前适配器。Hermes 媒体读取范围是固定采集目录，最大 4 MiB；这与 Zero PNG 最大 8 MiB 是不同层的上限，迁移客户端需统一处理，不能直接假设兼容。

历史部署使用 `/opt/pi3-kvm-hermes`、`/var/lib/pi3-kvm-hermes` 和 root 只读主配置；飞书/微信变量在 `/etc/pi3-kvm/hermes-platforms.env`，模型变量在 `/etc/pi3-kvm/deepseek.env`。网关 systemd 必须加载二者；登录 shell 可用不代表服务进程读到了凭据。新 WSL2 网关未在本次归档中部署或登录验证。

## 9. OLED 与实体键

实际 HAT 为 SH1106，128×64 单色 OLED，不是 ST7789 240×240 LCD。SPI0/CE0，mode 3，1 MHz；DC GPIO24、RST GPIO25，OLED 自发光无背光。服务必须持有 RST 高电平，示例退出释放引脚会熄屏。

| 输入 | BCM GPIO |
| --- | --- |
| KEY1 / KEY2 / KEY3 | 21 / 20 / 16 |
| 摇杆上/下/左/右/按下 | 6 / 19 / 5 / 26 / 13 |

历史状态页每秒采样系统数据，在变化/按键或最长 5 秒间隔刷新，字体缓存。KEY2 是本机选择/确认，KEY3 长按至少 1.5 秒走本地急停/释放，不依赖网络。当前仓库仍保留旧远程 pending/local-approval 同步代码；完整移除必须和任务授权控制面一同完成，不能只删按键而使已部署闭环失去授权入口。

## 10. 已批准但尚未完整实施的行为

- Web 一体化布局：画面 + AI 对话 + 授权卡 + 时间线 + 暂停/终止。
- Web/微信/飞书统一任务号、owner 身份、scope digest、过期、撤销 epoch、幂等；原始消息钩子处理授权，不能让模型代替用户批准。
- 一次任务授权自动推进范围内动作，越权/目标盘歧义必须重新申请；不使用 KEY2 批准远程任务。
- 语义截图节奏：文本整段后看图，方向键默认最多四次一批；先验证选中项再单独 Enter。1→2→4→8 秒退避、长期安装约 10 秒/只在变化时调用模型属于设计值，不是 Zero 后台定时器已实现的频率。
- WSL2 systemd 与 Windows 开机唤醒、防控制机睡眠、设备注册、跨渠道任务服务尚需独立实现/验收。

完整规范见 [任务控制台设计](../superpowers/specs/2026-09-01-ai-kvm-task-console-design.md) 与 [单 Zero 设计](../superpowers/specs/2026-09-02-single-zero-wsl2-kvm-design.md)。旧规范中的硬件型号、光驱布局、校验周期与部署位置以本文现行边界及更新后的实机记录为准。
