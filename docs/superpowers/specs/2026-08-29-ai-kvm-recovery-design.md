# AI 视觉抢修 KVM 设计

## 1. 目标

使用 Raspberry Pi 3B 采集目标电脑的 HDMI 画面，由 Hermes 和 `deepseek-v4-flash-vision-exp` 分析 BIOS、启动菜单、安装程序及操作系统界面。模型提出一组键鼠操作，用户通过飞书、微信或 Zero 本地实体按键批准后，由一代 Raspberry Pi Zero WH 以 USB Gadget 身份执行。

系统最终支持远程进入 BIOS、选择启动介质、操作 Windows/Ubuntu 安装程序、进入系统后继续使用键盘、鼠标和 USB 网络进行抢修。系统不尝试绕过密码、BitLocker 或其他身份认证。

## 2. 已确认硬件与现状

### Raspberry Pi 3B（`192.168.1.141`）

- 实际型号：Raspberry Pi 3 Model B Rev 1.2
- 系统：Debian 13 Trixie，64 位
- 内存：905 MiB
- TC358743 已通过 I2C 探测并绑定 Unicam
- HDMI 采集节点：`/dev/video0`
- Media Controller 节点：`/dev/media2`
- 已有稳定 HDMI 输入；实机采集为 1280×960、60 fps、UYVY

### Raspberry Pi Zero WH（一代，`192.168.1.134`）

- 系统：Raspberry Pi OS / Raspbian 13 Trixie，32 位
- 内存：425 MiB
- 现有 USB HID 键盘、`zero-kbd-service` 和 `kbdctl` 已实机验证
- microSD 可用空间约 25 GiB
- 用户正在通过 SFTP 上传一份 Windows ISO 和一份 Ubuntu ISO
- USB Gadget 内核支持 HID、Mass Storage、RNDIS、ECM、NCM、ACM、UAC、UVC、MIDI、Printer 和 FunctionFS 等函数

### Zero 本地面板

- Spotpear/Waveshare 1.3 英寸 OLED HAT
- SH1106，SPI，128×64
- 五向摇杆和三个独立按键
- 与现有 DWC2 USB Gadget 不存在 GPIO 引脚冲突

## 3. 架构选择

### 方案 A：Hermes 直接 SSH 操作 Zero

实现最快，但 Hermes 处于 YOLO 时可以绕过审批和动作限制，不采用。

### 方案 B：Hermes、审批控制器与 Zero 受限执行器分层

Hermes 负责理解用户意图和调用工具；Pi 3B 上的审批控制器绑定截图、计划和批准；Zero 只接受固定白名单动作。该方案兼顾自主性、审计性和物理紧急停止，确定采用。

### 方案 C：所有逻辑运行在 Zero

设备独立，但 Zero 资源有限，还需承担屏幕、USB、ISO 和网络功能，不采用。

## 4. 总体架构

```text
飞书 / 微信                         Zero 本地摇杆与按键
     │                                      │
     ▼                                      ▼
Pi 3B 渠道桥 ──固定审批来源──> Pi 3B 审批控制器
     ▲                              ▲       │
     │                              │       │ 一次性批准动作
Pi 3B Hermes ──仅规划接口───────────┘       ▼
     ▲                                  Zero KVM 执行器
     │ 图片/短视频                           │
TC358743 <── 目标电脑 HDMI                   ├─键盘鼠标
                                             ├─只读 ISO
                                             └─USB 网卡+NAT
```

Hermes 可以启用 YOLO，但不持有能够在 Zero 上执行任意 shell 的密钥，也不能连接审批 socket。Pi 3B 使用受限 SSH 密钥连接 Zero，该密钥通过 `authorized_keys` 强制调用 `kvmctl`，并禁用端口转发、PTY 和任意命令。Hermes、飞书/微信渠道桥和人工维护端使用不同 Unix socket 与专用组，不能用请求中的自报字符串伪造审批来源。

## 5. Pi 3B 模块

### `capture-service`

- 管理 `/dev/video0` 和 HDMI DV timings。
- 支持单张截图、连续截图、3 秒、5 秒和 10 秒短视频。
- 本地低帧率观察画面变化，不持续把视频上传给模型。
- 画面稳定时选择清晰帧；黑屏、无信号和过渡帧不生成操作计划。

### `screen-analyzer`

- 使用用户确认支持图片和视频的 `deepseek-v4-flash-vision-exp`。
- 输出页面类型、可见文字、可操作元素、当前焦点、风险和置信度。
- 静态 BIOS/安装界面优先使用截图；滚动日志、短暂错误、自动重启和动态界面使用短视频。

### `repair-controller`

- 将模型建议转换为受限的键盘、鼠标和 USB 配置动作。
- 不接受模型返回的 shell 命令。
- 动作组必须绑定输入媒体哈希和当前设备状态。
- 执行时先读取一次 Zero 状态、重新截图、再读取一次 Zero 状态；前后 generation 必须相同，截图 SHA-256 和 generation 必须与计划一致。
- 执行请求只接受计划编号，不接受调用方提供的“当前截图哈希”或“当前 generation”。

### `approval-store`

- 保存四位计划编号、输入媒体哈希、动作组、风险、创建时间、120 秒有效期和审批来源。
- 计划只能批准和执行一次。
- 截图变化、状态变化、过期、编号不符或动作被修改时拒绝执行。
- `停止` 在联系 Zero 前，先原子拒绝 `pending`、`approved` 和 `executing` 计划；迟到的执行结果不能覆盖停止记录。
- 终态计划超过 30 天后移入审计归档表，再释放四位编号；不静默丢失审计记录。

### `zero-client`

- 使用强制命令 SSH 密钥调用 Zero 的 `kvmctl`。
- 仅发送 JSON 请求并接收 JSON 结果。
- 执行完成后触发重新观察。
- SSH 只信任部署时人工核对过指纹的固定 `known_hosts`，不使用 `accept-new` 或关闭主机密钥检查。

### `hermes-repair-skill`

- 在飞书或微信中发送截图、短视频、页面判断和操作计划。
- 接受 `批准 <计划编号>`、`拒绝 <计划编号>`、`停止`、`截图`、`观察5秒` 和状态查询。
- 飞书和微信均可作为入口，不需要 Web UI。

## 6. Zero 模块

### `gadget-manager`

管理互斥的 USB 配置：

- `SAFE`：键盘＋鼠标。
- `WIN-ISO`：键盘＋鼠标＋Windows 只读虚拟光驱。
- `UBUNTU-ISO`：键盘＋鼠标＋Ubuntu 只读虚拟光驱。
- `OS-LINK`：键盘＋鼠标＋USB 网卡。

配置切换顺序固定为：释放全部键鼠、解绑 UDC、重建函数链接、绑定 UDC、验证枚举。失败时自动恢复 `SAFE`。

### `hid-service`

在现有键盘服务基础上增加：

- 相对鼠标移动。
- 绝对坐标鼠标移动。
- 左键、右键、中键。
- 滚轮。
- 全部按键和鼠标按钮释放。
- `release_all` 是高优先级取消请求：先设置取消标志，再等待写锁；长文本写入在每份 HID 报告之间检查标志并立即发送零报告退出。

相对鼠标用于 BIOS 和兼容模式；绝对鼠标用于 Windows/Ubuntu 图形界面。每个动作后都发送释放报告，异常退出也必须释放。

### `media-manager`

- 只识别配置中明确指定的 Windows 和 Ubuntu ISO。
- ISO 存放于 `/srv/zero-kvm/images/`。
- 为每份 ISO 保存并验证 SHA-256。
- 以只读 CD-ROM LUN 暴露，目标电脑不能修改镜像。
- Gadget 端无法可靠判断目标电脑是否仍在读取介质，因此 ISO 切换必须作为单独的高风险计划展示并获得明确批准；执行时先释放键鼠、解绑 UDC，再更换镜像并重新绑定。

### `usb-network`

- Windows 使用 RNDIS，Linux 使用 ECM/NCM。
- Zero USB 侧使用固定管理地址，目标电脑通过 DHCP 获取地址。
- 启用 IPv4 转发和 NAT，将 Zero 的 Wi-Fi 互联网共享给目标电脑。
- 防火墙默认禁止目标电脑主动访问局域网其他设备，只允许互联网和明确开放的 Zero 管理服务。

### `panel-service`

使用 Python、`spidev`、`lgpio` 和 Pillow 直接驱动 SH1106，不安装桌面和 FBCP。

空闲页显示：

- Wi-Fi IP。
- CPU 使用率和温度。
- 内存和磁盘占用比例。
- 当前 USB 配置和 ISO。
- 目标电脑 USB 网络地址及流量。
- Pi 3B、Hermes和互联网状态。

主菜单包含 `SAFE`、`WIN ISO`、`UBUNTU ISO`、`OS LINK`、`STATUS` 和 `POWER`。

输入映射：

- 摇杆上下：移动选择。
- 摇杆左右：切换页面或调整数值。
- 摇杆按下：进入。
- KEY1：返回。
- KEY2：确认；长按批准等待中的计划。
- KEY3：取消；长按紧急停止、释放全部键鼠并恢复 `SAFE`。

### `kvmctl`

唯一远程入口，仅接受：

```text
press
combo
type
mouse_move
mouse_click
mouse_scroll
select_windows_iso
select_ubuntu_iso
activate_network
activate_safe_keyboard
release_all
status
```

不接受路径、shell 片段、任意服务名或未注册动作。

### 抢占与执行预算

- Zero 同时最多执行一个计划；第二个执行请求立即拒绝，不在后台排队。
- `emergency_release` 可由独立连接并发进入，先持久记录停止时间并取消活动计划，再释放键鼠并请求 `SAFE`。
- 计划执行在每个动作前后检查停止 epoch；创建时间不晚于最近停止时间的迟到计划一律拒绝。
- 所有动作的最坏超时总和最多 110 秒；失败释放最多再占 10 秒，必须严格短于 forced-command 的 135 秒和 Pi 端的 140 秒超时。
- `TimeoutExpired`、`OSError`、`ValueError` 和服务退出都必须进入释放路径；控制端超时后 Zero 不得继续新的动作。
- KEY3 先向本地 executor 发送取消信号，再直接释放键鼠并请求 `SAFE`；即使 Pi 3B、网络或 executor 失效，直接释放与 `SAFE` 回退仍会尝试执行。

## 7. 审批协议

每个计划必须展示：

- 计划编号。
- 当前截图或短视频。
- 页面判断和置信度。
- 操作目的。
- 完整键鼠/USB动作列表。
- 风险等级。
- 有效期。

远程审批格式：

```text
批准 4821
拒绝 4821
```

本地长按 KEY2 可以批准同一个等待计划。远程批准和本地批准任意一种成立即可执行。KEY3 长按始终具有最高优先级，不依赖 Pi 3B、Hermes、模型或网络。

审批入口按身份隔离：

- Hermes/repair-loop 只连接规划 socket，可创建、查询和执行已批准计划，也可发出停止，但不能批准或拒绝。
- 飞书、微信、本地 KEY2 和人工维护各由受信任桥接进程连接各自固定来源的审批入口；协议中不传递可伪造的 `source` 字段。
- Hermes 不能与审批桥共用 uid、组、socket 或凭据；Hermes 即使启用 YOLO 也不能自行完成 `pending→approved`。

## 8. 视觉闭环

```text
本地观察画面
  → 等待稳定或捕获短暂事件
  → 生成截图/短视频
  → 模型分析
  → 形成动作组
  → 用户批准
  → Zero 执行
  → 重新观察并验证
```

- 静态页面使用单帧或操作前后两帧。
- 动态页面使用3–10秒短视频。
- 无法判断时从截图升级为短视频。
- 连续三次操作后画面无预期变化时停止。
- HDMI信号丢失、Zero离线或USB配置异常时不生成新计划。

## 9. 启动与故障恢复

- Zero 重启后始终进入 `SAFE`，不自动恢复 ISO 或网络配置。
- Pi 3B 重启后恢复观察和消息渠道，但不恢复待审批计划。
- Pi 3B 和 Zero 的控制服务在可靠时间同步后启动；120 秒有效期不依赖未校准的启动时钟。
- USB 重建超时或失败时恢复 `SAFE`。
- 服务退出、请求失败和通信中断均释放全部键鼠。
- 审批执行记录持久化，API密钥、聊天凭据和ISO内容不写入审计日志。
- 系统不执行未经审批的 BIOS 保存、磁盘清除、分区、格式化或系统安装确认步骤。

## 10. 开发顺序

1. Pi 3B 截图、连续帧和短视频。
2. Zero 屏幕、摇杆和按键。
3. Zero HID 鼠标扩展。
4. USB 配置切换与 `SAFE` 回退。
5. Windows/Ubuntu ISO 只读光驱。
6. RNDIS/ECM/NCM、DHCP、NAT与防火墙。
7. Pi 3B 到 Zero 的受限控制协议。
8. 图片/视频模型分析和结构化动作。
9. 飞书/微信和本地按键审批。
10. 端到端抢修闭环。

每个阶段独立测试和提交，不一次性替换现有可用键盘服务。

## 11. 验收标准

- 未批准时不产生键鼠报告或USB模式切换。
- Hermes 所在 uid/组不能连接任何审批 socket，也不能伪造飞书、微信或本地 KEY2 来源。
- 远程批准和KEY2长按均可执行同一计划，且只能执行一次。
- 过期、截图变化、状态变化和编号不符的计划被拒绝。
- 长文本和多动作执行期间，远程停止或 KEY3 长按都能抢占后续动作；键盘和两个鼠标接口收到零报告，随后恢复 `SAFE`。
- 控制器超时、SSH断连或进程异常后，Zero 不继续执行剩余动作。
- Windows和Ubuntu识别键盘与鼠标。
- 两个ISO均以只读光驱方式被目标BIOS识别。
- Windows获得RNDIS网络，Ubuntu获得ECM/NCM网络，并经Zero访问互联网。
- 静态页面可截图，动态页面可生成短视频并提交模型。
- 模型动作执行后重新观察，连续三次失败后停止。
- 小屏幕准确显示IP、CPU、温度、内存、磁盘、USB配置、ISO、网络和Hermes状态。
- 重启、USB断连和进程异常后不存在卡键或残留鼠标按钮。
- 审计记录可还原每次计划、批准来源、动作和结果，且不包含秘密。

## 12. 明确不在首版范围

- 绕过Windows密码、BitLocker、Secure Boot或其他身份认证。
- 无人审批的自动磁盘清除与系统重装。
- 持续向模型上传完整视频流。
- 音频、UVC摄像头、MIDI、打印机等与抢修无关的USB功能。
- 大型ISO镜像仓库和Pi 3B到Zero的镜像同步系统。
