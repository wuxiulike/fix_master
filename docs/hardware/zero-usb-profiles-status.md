# Zero USB Profiles 状态

> 本页保留旧版五模式验收。当前 SAFE 为单键盘，Ubuntu 使用普通磁盘，大 Windows ISO 已改为 FAT32/WIM 分卷磁盘；旧光驱枚举不等于完整介质可启动。现行结论见 [开发总览](../development/README.md)。

更新时间：2026-08-30

## 当前结论

Phase 3 已部署到 `192.168.1.134`，并完成 Zero 机器侧的 SAFE、Windows ISO、Ubuntu ISO、RNDIS 和 ECM 内部切换验收。Windows 目标电脑侧也已完成三个 HID 的实际枚举、键盘输入、两份 ISO 的只读光驱枚举，以及 RNDIS 公网访问与内网隔离验收。BIOS 启动和 Linux 目标机侧 ECM 仍需后续现场验收。

当前实现包含：

- `SAFE`：键盘、相对鼠标、绝对鼠标。
- `WIN ISO`：三个 HID 加 Windows 只读 CD-ROM。
- `UBUNTU ISO`：三个 HID 加 Ubuntu 只读 CD-ROM。
- `OS LINK / WINDOWS`：三个 HID 加 RNDIS。
- `OS LINK / LINUX`：三个 HID 加 ECM。
- 失败恢复 `SAFE`，干净停止时删除 Gadget，旧 `zero-kbd-gadget.service` 与新服务互斥。
- USB 网络固定为 `10.55.0.1/24`，只允许 `usb0 -> wlan0` 访问公网，阻断 RFC1918 和 USB IPv6。
- 小屏幕菜单已经接入上述配置。ISO 和 OS LINK 必须长按 KEY2 确认；SAFE 可立即执行；OS LINK 可选择 Windows 或 Linux。
- ISO 在后台顺序执行完整 SHA-256。校验未完成、失败、清单变化或文件元数据变化时，ISO 请求立即失败，不在 socket 线程内重新计算大文件哈希。
- ISO 后台校验每次服务启动只执行一轮，不自动重试。若启动时镜像缺失、仍在上传或校验失败，修复文件后需要重启 `zero-kvm-gadget.service`，服务会先恢复 SAFE 再重新校验。
- `profilectl` 最长等待 75 秒，覆盖配置失败后继续执行 SAFE 回退的响应窗口。
- `kbdctl` 最长等待 120 秒，覆盖 1,024 字符按 40ms 报告间隔发送的最坏合法请求；40ms 间隔用于保证 RNDIS 与 HID 并存时空格等按键仍可靠送达。客户端提前断开时服务只记录 warning，不再因 `BrokenPipeError` 退出。

## 自动验证

- Python 单元测试：共 157 项，156 项通过、1 项跳过。跳过项是 Windows 缺少可用 AF_UNIX 文件系统语义的 socket inode 清理测试；目标 Linux 上的实际 socket 已成功创建并可由 `profilectl` 访问。
- Python 语法编译：通过。
- 三个 Shell 脚本语法：通过。
- nftables 配置解析：通过。
- dnsmasq 配置检查：通过。
- 部署资产 `SHA256SUMS`：28 项全部匹配。

这些结果只证明代码和配置的静态行为，不能替代目标电脑上的 USB 枚举测试。

## ISO 只读识别结果

| 用途 | Zero 上现有路径 | 字节数 | SHA-256 |
| --- | --- | ---: | --- |
| Windows 11 | `/srv/zero-kvm/images/Win11_25H2_Chinese_Simplified_x64_v2.iso` | 8,543,608,832 | `7408581e67bc455ebaafb9230e531abf45b1c8864a22114a1b03893f897102e4` |
| Ubuntu 26.04.1 | `/srv/zero-kvm/images/ubuntu-26.04.1-desktop-amd64.iso` | 6,482,409,472 | `601e30fbf5d97759367c632e2c33630665039b7e2158fd068403da3ccf1bda1f` |

`file` 已识别 Windows 卷标 `CCCOMA_X64FRE_ZH-CN_DV9` 和 Ubuntu 卷标 `Ubuntu 26.04.1 LTS amd64`，两者均带启动信息。哈希是在 Zero 上以低 CPU/I/O 优先级只读计算得到的。

部署配置直接引用以上现有路径，没有复制镜像。部署前再次对两份完整 ISO 执行 SHA-256，结果均为 `OK`。

## 已完成的安全部署

- `/srv/zero-kvm/images` 已改为 `root:root 0755`。
- 两个 ISO 和 `SHA256SUMS` 已改为 `root:root 0444`。
- `/etc/zero-kvm` 为 `root:zero-kvm-admin 0750`，配置为 `0640`。
- `wuxiu` 已加入 `zero-kvm-admin`，只能通过 mode `0660` 的本地 socket 使用固定白名单命令。
- 当前系统已有 `dnsmasq-base` 和 `nftables`，项目调用的 `/usr/sbin/dnsmasq`、`/usr/sbin/nft` 均存在；未安装会额外启用全局服务的 `dnsmasq` 元包。
- 部署前备份：`/var/backups/zero-kvm-profile-20260830-202249`。

当前服务状态：

```text
zero-kbd-gadget.service  disabled / inactive
zero-kvm-gadget.service  enabled  / active
zero-kbd.service         enabled  / active
zero-mouse.service       enabled  / active
zero-kvm-panel.service   enabled  / active
zero-kvm-network.service static   / inactive（仅 OS LINK 时启动）
```

安全重启后新管理器默认返回 `SAFE`，状态 generation 从 0 开始；旧 Gadget 没有复活，键盘、鼠标和面板均自动恢复，相关服务 `NRestarts=0`，本次启动日志无 warning。

新管理器每次启动只执行一轮完整 ISO 后台校验。本次重启后约 11 分钟完成，校验期间 profile 进程约占一个 CPU 核的 43%；线程结束后 5 秒增量 CPU 为 0.0%。SAFE、键盘、鼠标和 OLED 在校验期间均可使用，但 ISO profile 要等对应镜像校验完成后才能激活。

## Zero 机器侧 profile 验收

- `SAFE → WIN ISO → SAFE`：Windows ISO 路径正确，`ro=1`、`cdrom=1`，返回后 mass-storage function 消失。
- `SAFE → UBUNTU ISO → SAFE`：Ubuntu ISO 路径和已验证 SHA-256 正确，`ro=1`、`cdrom=1`，返回后 function 消失。
- `SAFE → OS LINK/WINDOWS → SAFE`：创建 RNDIS 和 `usb0=10.55.0.1/24`，dnsmasq 与 nftables 正常；返回后接口和规则表清理。
- `SAFE → OS LINK/LINUX → SAFE`：创建 ECM 和 `usb0=10.55.0.1/24`；返回后接口和规则表清理。
- nftables 规则实测包含 USB IPv6 丢弃，以及对 `10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16` 的阻断。
- 上述切换过程中键盘、鼠标和 OLED 服务 PID 均未变化。

## Windows 目标机侧 USB 验收

- SAFE 实际枚举为 1 个 USB Composite Device、1 个 HID Keyboard Device、2 个 HID-compliant mouse 和 3 个 USB 输入设备，共 7 个当前设备，状态均为 `OK`。
- Zero 向空白记事本实际发送 `ZERO KVM LONG TEXT TEST 456 xyz`，空格、大小写与回车均正确；修复客户端等待时间后 `zero-kbd.service` 保持 `NRestarts=0`，warning 日志为空。
- `WIN ISO` 实际枚举为 `Linux File-CD Gadget USB Device`，盘符 `K:`，卷标 `CCCOMA_X64FRE_ZH-CN_DV9`，UDF，容量 `8,543,608,832` 字节。
- `UBUNTU ISO` 实际枚举为同一只读 USB 光驱，盘符 `K:`，卷标 `Ubuntu 26.04.1 L`，CDFS，容量 `6,476,797,952` 字节；Zero 端同时实测 `ro=1`、`cdrom=1`，文件路径指向已校验的 Ubuntu ISO。
- 两次返回 SAFE 后，目标机上的 Zero USB 光驱数均变为 0，7 个 HID/Composite 设备重新出现且状态均为 `OK`；回切后再次由 Zero 输入 `POST ISO SAFE OK` 成功。
- Windows RNDIS 使用独立的 `bcdDevice=0x0102`，避免 Windows 继续使用此前 SAFE 枚举缓存；RNDIS function 排在三个 HID function 之前，消除了驱动 `Code 10`。实际枚举为 1 个 RNDIS、1 个键盘、2 个鼠标、3 个 USB 输入设备和 1 个 USB Composite Device，共 8 个当前设备，状态均为 `OK`。
- RNDIS 网卡实际为 `Up`、426 Mbps，获得 `10.55.0.48/24`，网关和 DNS 均为 `10.55.0.1`。经该源地址访问 HTTP 和 HTTPS 均返回 200，Zero DNS 可正常解析公网域名。
- RNDIS 工作时由 Zero 实际输入 `RNDIS SPACE TEST 789 xyz`，空格全部正确，键盘服务保持 `NRestarts=0`。
- 绑定 USB 源地址访问 Zero 的 `10.55.0.1:22` 和局域网 `192.168.1.141:22` 均超时；同一 Windows 主机绑定正常局域网地址访问 `192.168.1.141:22` 成功。USB 接口没有 IPv6 默认路由。
- 最终回切 SAFE 后 generation 为 15，`zero-kvm-network` 为 inactive，`usb0`、`inet zero_kvm` 规则表、RNDIS 和 USB 光驱均消失；Windows 的 7 个 HID/Composite 设备全部为 `OK`。

## 待现场实机验收

后续仍需执行以下项目：

1. Windows 与 Ubuntu ISO 分别在 BIOS 中识别并实际启动。
2. Linux 目标机侧 ECM 获得 `10.55.0.10-50` 地址，并验证公网访问和同等隔离策略。
3. 重复拔插和目标机重启后没有卡键、残留鼠标按钮或错误 USB 状态。

长按 KEY3 的最终验收已完成：SAFE generation 从 6 增至 7，四个服务 PID 不变、`NRestarts=0`，键盘和鼠标联合释放均返回 `ok`，warning 日志为空；Windows 仍枚举 7 个状态为 `OK` 的 HID/Composite 设备且没有残留光驱。

当前状态为“Zero 机器侧、Windows HID/ISO/RNDIS 和 KEY3 急停已通过，BIOS 启动、Linux ECM 与重复拔插/目标机重启验收待完成”。
