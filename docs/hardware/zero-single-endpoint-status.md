# Single Zero KVM Endpoint 状态

更新时间：2026-09-03（Asia/Hong_Kong）

## 目标设备

- 固定目标：`192.168.1.134`
- 用户确认的实物：Raspberry Pi Zero WH 一代，也是现场唯一的 Zero
- SSH 主机 ED25519 指纹：`SHA256:<YOUR_PI_HOST_KEY_FINGERPRINT>`
- 后续部署和文档均以该确认作为设备身份，不再重新推断型号。

## 当前结论

**用户已暂停硬件测试**：已亲眼确认进入 Windows 安装程序，计划准备另一块硬盘后再继续。收到暂停要求后不再按键、重启、切换 USB Profile 或继续诊断；保持最后实测的只读安装盘状态。实际安装、介质识别问题诊断和退出恢复 SAFE 均未继续执行。

单 Zero 端点的软件部署已完成。键盘、双鼠标、HDMI 截图、Ubuntu 启动盘、离线网卡驱动盘、Windows RNDIS 和 Linux ECM Profile 均完成设备侧实机验证；服务已持久化并默认回到 SAFE。

2026-09-03 主机端键盘闭环通过；同日启动截图超时修复已部署，并在一次真实重启、ISO 校验持续读盘期间连续三次抓图通过。修改仅为 Profile 服务的 `IOSchedulingClass=idle`，未放宽截图超时或减少校验。

Windows 原安装 ISO 不能作为 CD-ROM 暴露：文件为 8,543,608,832 字节，而 Linux USB gadget 的 CD-ROM 模式允许范围为 614,400 至 2,359,293,952 字节。CD-ROM 模式仍会在进入内核前明确拒绝并自动回 SAFE，不让内核静默截断。上限公式与内核实现见 [Linux `storage_common.c`](https://github.com/torvalds/linux/blob/master/drivers/usb/gadget/function/storage_common.c)。2026-09-03 已按用户批准方案保留原 ISO，构建并部署 8 GiB FAT32/WIM 分卷只读磁盘；运行时 `c9f6f7d` 与构建器 `e4a73ad` 已完成本地测试和独立复审，开发机及 Zero 全文件 SHA256 一致。**16:17 BIOS 已识别 USB/UEFI 项，16:19 已从 USB 启动到 Windows 11 安装程序；正常安装首页尚未通过**，当前提示“缺少计算机需要的媒体驱动程序”。目标暖重启前后 Zero boot ID 相同，持续供电与连续 Delete 入 BIOS 均已实测。16:20 保持 WIN BOOT / generation 8、单键盘与只读磁盘，未继续安装、修复或分区，也尚未恢复 SAFE。过程与截图见 [操作记录](windows-uefi-usb-runbook.md)。

## 已部署组件（2026-09-02 快照）

以下服务均为 `enabled` 且 `active`：

```text
zero-kvm-gadget.service
zero-kbd.service
zero-kvm-panel.service
zero-kvm-executor.service
zero-kvm-capture-ready.service
```

SAFE 状态下：

```text
profile=safe
generation=14
usb_profile=SAFE
zero-mouse.service=inactive
zero-kvm-network.service=inactive
/dev/hidg0 存在
```

USB gadget 已绑定 `3f980000.usb`。最终检查时 UDC 状态为 `not attached`，表示当时没有可用的 USB 主机链路；因此最后一轮只验证到设备侧配置，未把主机端重新枚举标记为已通过。

以上为 2026-09-02 快照。2026-09-03 用户重新连接后，主机枚举与键盘闭环已通过，见下节。

## 2026-09-03 连接复测

- USB：`state=configured`、`current_speed=high-speed`，主机已成功枚举。
- 五个核心服务均为 `active`；最终 `profile=safe`、`usb_profile=SAFE`、`generation=1`。
- HDMI：实时检测到 1280×720、60 fps，三次有效 PNG 均完成本地 SHA-256 核验和画面检查。
- 键盘：通过 SSH 执行一次 `kbdctl press F7`，截图确认 ASUS BIOS 从 EZ Mode 进入 Advanced Mode；第二次 F7 后截图确认返回 EZ Mode。两次命令均返回 `ok`。
- 没有修改/保存 BIOS 参数，没有重启、切换 USB Profile 或修改系统配置；最终 `throttled=0x0`。

| 画面 | 文件 | 字节数 | SHA-256 |
| --- | --- | ---: | --- |
| 操作前 EZ Mode | `outputs/zero-kvm-20260903-before.png` | 412419 | `ff45c681601835b72eb904db10145ab17bab90700435591b850d1d754ba0a02e` |
| F7 后 Advanced Mode | `outputs/zero-kvm-20260903-after-f7.png` | 370365 | `e811db611e404ad7023fabd3c91cfbfa4ef0543332134e9572da337966cb053a` |
| 第二次 F7 返回 EZ Mode | `outputs/zero-kvm-20260903-return.png` | 412378 | `a5ccaa79b339d028cda1849413fc0395e2e1c99afd47d63cdc7ea6ec6fb91d39` |

本次发现启动阶段截图稳定性问题，尚未修改代码：

- 首次 `kvm-capture still` 返回 `capture_error`，FFmpeg 超过现有 10 秒限时；随后直接 FFmpeg 诊断也超过 15 秒限时。
- HDMI 检查显示线缆、电源、TMDS、同步均正常。没有其他进程持有采集设备。
- 诊断 `ffmpeg -version` 时，进程状态为 `D`，等待点 `folio_wait_bit_common`；当时只有标准输入输出文件描述符，尚未打开视频设备。`vmstat` 样本显示磁盘读取 22264/22816 KiB/s、I/O wait 36%/34%。
- 同时 Profile 服务正在执行启动后的 ISO 校验。首次观察时磁盘竞争/冷启动加载仅为假设；同日后续对照诊断确认了此竞争可复现超时，见下节。
- 未改配置、未重启后，连续三次正常截图。截图过程中设备格式已由默认 `BGR3` 变为所请求的 `UYVY`，本次证据不支持将默认格式差异判定为故障原因。

关键命令（只读检查与两次 F7 测试）：

```sh
cat /sys/class/udc/3f980000.usb/state
cat /sys/class/udc/3f980000.usb/current_speed
v4l2-ctl -d /dev/v4l-subdev0 --query-dv-timings
v4l2-ctl -d /dev/video0 --get-fmt-video
v4l2-ctl -d /dev/v4l-subdev0 --log-status
timeout 25 /usr/bin/ffmpeg -version
ps -C ffmpeg -o pid,ppid,stat,wchan:30,pcpu,pmem,etime,args
vmstat 1 3
ssh zero-kvm-capture@192.168.1.134 kvm-capture still
sudo timeout 10 /usr/local/bin/kbdctl press F7
# 抓图并确认 Advanced Mode 后，才执行第二次 F7 并再次抓图。
sudo timeout 10 /usr/local/bin/kbdctl press F7
sudo /usr/local/bin/profilectl status
vcgencmd get_throttled
```

### 冷启动超时的对照诊断（2026-09-03）

只运行诊断进程，没有改部署代码、服务配置或 BIOS，没有重启服务和设备。模拟校验使用已安装的 `_verify_open_iso` 只读校验 Windows ISO；诊断结束后只终止自己启动的校验子进程。

冷态模拟对 `/usr/bin/ffmpeg` 和 `ldd` 返回的现存依赖文件调用 `os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)`，不清理全机缓存、不修改文件内容。共 212 个文件，合计 172,068,496 字节；这不是 FFmpeg 常驻内存或本次实际读盘字节数。测试期间持有现有 capture lock，避免并发抓图。

| 条件 | 总耗时（秒） | 结果 |
| --- | ---: | --- |
| 空闲热态，第 1 次 | 2.256 | PNG 有效 |
| 空闲热态，第 2 次 | 2.292 | PNG 有效 |
| 冷态，无并行 ISO 校验 | 4.193 | PNG 有效 |
| 冷态，普通优先级 ISO 校验 | 10.500 | FFmpeg 10 秒超时 |
| 停止诊断校验后 | 3.792 | PNG 有效 |
| 冷态，`ionice -c 3` ISO 校验，第 1 次 | 5.467 | PNG 有效 |
| 冷态，`ionice -c 3` ISO 校验，第 2 次 | 5.411 | PNG 有效 |

SD 卡调度器输出：`none [mq-deadline] kyber bfq`。临时校验进程经 `ionice -p <诊断进程PID>` 核验为 `idle`。

结论：在本设备上，ISO 普通优先级读盘与 FFmpeg 冷加载并行可复现截图超时；将诊断校验降为空闲 I/O 优先级后，两次相同冷态对照均成功。真实重启的开机回归尚未执行，不能用模拟结果替代该验收。

对照后提出的最小修复：在 `zero-kvm-gadget.service` 中设置 `IOSchedulingClass=idle`，保留完整 ISO SHA-256 校验、截图 10 秒超时和既有权限边界。该设置影响 Profile 服务及其子进程的 I/O 优先级，不影响独立运行的键盘/截图服务；代价是系统繁忙时 ISO 就绪更慢。用户随后批准，部署与回归结果如下。

### 修复部署与真实重启回归

- 实现提交：`9ab0afe`。只新增一行 unit 设置、对应回归测试和发布摘要；截图程序及 ISO 校验程序的远端摘要保持原值。
- TDD：新增测试首先出现预期失败 `None != 'idle'`；设置正确后，29 项 assets 测试通过。
- Windows 全量运行 294 项：287 通过、7 按平台条件跳过；WSL 全量运行 294 项：293 通过、1 跳过。两端 Python 编译通过。
- 44 项发布摘要全部匹配；远端 `systemd-analyze verify` 通过。独立复审无 Critical、Important、Minor 问题。
- 原 unit SHA-256：`5e38b4890af57d631c9ea447679883c5947179e8bf6ed504522b188a46e8c078`。
- 新 unit SHA-256：`254ab8d58595f3b4ce5fa89f951f17def3ad312e83263d6980c29c48aba240dc`。
- 备份：`/var/backups/zero-capture-io-priority-20260903.a8xkAt/zero-kvm-gadget.service`。
- 只替换 `/etc/systemd/system/zero-kvm-gadget.service`，没有运行完整安装器、修改权限、升级系统或改动 ISO。

用户批准后仅重启 `.134`，没有向被控电脑发送任何按键。

```text
重启前 boot ID：3726a032-eab5-4aea-a05a-8e1b582d81b5
重启后 boot ID：ea735e81-f9d5-4243-941b-55f440016af4
首次运行态检查 uptime：126.05 秒
Profile 主进程 599：ionice=idle
校验线程 615：ionice=idle
五核心服务：enabled / active
profile=safe，usb_profile=SAFE，generation=1
UDC=configured，speed=high-speed
```

首次截图前未手动预热 FFmpeg。校验进程文件描述符指向 Windows ISO，累计 `read_bytes` 从 2,349,662,208 增长至最终检查的 5,260,509,184，确认截图测试期间后台校验仍在推进。

| 截图文件 | SSH 请求墙钟耗时（秒） | 字节数 | SHA-256 |
| --- | ---: | ---: | --- |
| `outputs/zero-kvm-20260903-boot-1.png` | 8.30 | 411720 | `00d6485de71ce24e8cba4fa535f905847ea8061bdb476390b77f7b76aec7bf30` |
| `outputs/zero-kvm-20260903-boot-2.png` | 5.65 | 412094 | `332df8aca48b89ad876568c1102c5351ad4329d12ed9f2cca31646370f8cedf0` |
| `outputs/zero-kvm-20260903-boot-3.png` | 5.31 | 411807 | `39774a72065e033a7cd1a27af032b83909562ddfac00070e367de6144c751692` |

这些耗时来自 `time -p ssh ... kvm-capture still`，包含 SSH 与传输，不等同于 FFmpeg 单独耗时，也不能与前节 Python 进程内计时直接计算加速比。三张 PNG 均为 1280×720，本地长度/摘要匹配远端元数据，逐张看图确认是 ASUS BIOS EZ Mode。

最终检查时五核心服务本次启动无 warning 及以上日志，`throttled=0x0`；内存 425 MiB 总计、156 MiB 已用、268 MiB available；Swap 424 MiB 总计、0 MiB 已用。

覆盖边界：完成一次软件重启后的首次截图及后续两次截图；未进行多次断电启动或长时间压力测试。本次验收结束时整批 ISO 校验尚未完成，没有将“持续推进”表述为“全批已校验完成”。

开发端 SSH 等待脚本曾遇到 shell 引号解析错误及临时 known_hosts 缺失；重新扫描并严格比对固定 ED25519 指纹后恢复，没有关闭主机密钥校验。并发状态探测曾返回一次预期的 `capture_busy`，不属于上述三次 still 请求，探测进程已结束。

回滚命令（本次未触发）：

```sh
sudo install -o root -g root -m 0644 \
  /var/backups/zero-capture-io-priority-20260903.a8xkAt/zero-kvm-gadget.service \
  /etc/systemd/system/zero-kvm-gadget.service
sudo systemctl daemon-reload
# 在获准的维护窗口重启 Zero，随后用 ionice 核验新进程/线程。
sudo systemctl reboot
```

## 实机验收

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| SAFE | 通过 | 仅 `hid.usb0`；鼠标和网络服务关闭 |
| Windows 安装 ISO | 安全拒绝 | 返回 `outside kernel CD-ROM size bounds`；状态自动回 SAFE；内核 `file too big` 计数未增加 |
| Ubuntu 启动盘 | 通过 | `cdrom=0`；完整文件 6,482,409,472 字节；SHA-256 `601e30...bda1f` |
| Runtime | 通过 | `hid.usb0,hid.usb1,hid.usb2`；鼠标服务 active |
| 离线网卡驱动盘 | 通过 | `cdrom=1`；完整文件 1,048,576 字节；内核 `file too small` 计数未增加 |
| Windows 网卡 | 通过 | `rndis.usb0`；`usb0=10.55.0.1/24`；dnsmasq/nftables 生效 |
| Linux 网卡 | 通过 | `ecm.usb0`；`usb0=10.55.0.1/24`；dnsmasq/nftables 生效 |
| 网络回退 | 通过 | 回 SAFE 后 `ip_forward` 从临时值恢复到原始 `0`，状态文件和服务清理完成 |
| 受限执行 SSH | 通过 | 返回 `SAFE / generation 14` |
| HDMI 状态 | 通过 | 1280×720、60 fps、有信号 |
| HDMI still | 通过 | PNG 1280×720、413,207 字节；远端/本地 SHA-256 均为 `b7b267...cc65` |
| 画面人工检查 | 通过 | 截图为目标机 ASUS UEFI BIOS，文字清晰可读 |

## 驱动 ISO

驱动镜像：`/srv/zero-kvm/images/windows-rndis-driver.iso`

```text
size=1048576
volume=ZERO_KVM_NET
sha256=58dff169b58df014a71a61805f24083795100390c8bc01c12ec8f39059f64eaf
```

镜像内容：

```text
README.txt
install.cmd
zero-kvm-rndis.inf
```

构建器先正常生成 ISO，仅在输出小于 1 MiB 时扩展尾部；大于 1 MiB 的输出不会被截断。

## 测试与复审

- Windows 开发机：293 项通过，7 项按平台条件跳过。
- WSL：驱动构建与介质策略 16 项通过，1 项因本机没有 `/usr/bin/xorriso` 跳过。
- `.134` 全新 `git archive` 发布包：293 项通过，2 项因发布包没有 Git checkout 元数据跳过。
- `.134` 的 `xorriso 1.5.6` 集成测试实际生成 ISO、核验卷标、解包并逐文件字节比对，全部通过。
- `SHA256SUMS`、shell 语法和 `git diff --check` 均通过。
- 独立复审结论：ACCEPT，无 Critical、Important 或 Minor 问题。

## 备份与回滚点

没有删除 ISO、用户文件或关键系统包。保留以下远端备份：

```text
/var/backups/zero-single-endpoint-20260902-164916
/var/backups/zero-mass-storage-a2e35c4
/var/backups/zero-media-policy-49a8871
```

## 最终资源快照

```text
throttled=0x0
内存：425 MiB 总计，167 MiB 已用，257 MiB available
Swap：424 MiB 总计，0 B 已用
根分区：29 GiB 总计，18 GiB 已用，9.9 GiB 可用，65%
load average：0.17, 0.68, 1.32
核心服务自 19:28 起无 warning 级日志
```

## 本次关键命令记录

```sh
# 发布包校验
sha256sum -c SHA256SUMS
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py'
sh -n install-secure-control.sh src/build-driver-iso src/zero-kvm-gadget

# Profile 验收
profilectl boot-windows
profilectl boot-ubuntu
profilectl net-driver
profilectl runtime
profilectl net-windows
profilectl net-linux
profilectl safe

# 截图验收（受限 SSH 身份）
ssh zero-kvm-capture@192.168.1.134 kvm-capture status
ssh zero-kvm-capture@192.168.1.134 kvm-capture still
```

## 待办

1. Windows 镜像构建、全量校验、最小部署、暖重启不断电、BIOS USB/UEFI 枚举及启动到 Windows 11 安装程序均已有证据。继续 [Windows UEFI 只读 USB 安装盘设计](../superpowers/specs/2026-09-03-windows-uefi-usb-image-design.md) 的异常诊断：当前首个交互页为媒体驱动提示，正常安装首页未通过。下一步先在用户确认的范围内只读核对安装环境的磁盘/分区/安装源识别，不直接装驱动、重装或改分区；退出测试与恢复 SAFE 仍需协调。16:20 实际可用空间为 `1988730880` 字节；该快照取代上方旧资源快照的磁盘值。
