# Raspberry Pi Zero 本地键鼠与 SH1106 OLED 当前状态

> 历史快照（2026-08-30），不是当前配置。设备身份以用户最终确认的唯一 Zero WH 一代为准；旧三 HID SAFE、KEY2 远程批准与当时资源数只代表历史。现行七模式、暂停边界见 [开发总览](../development/README.md)。

记录与实机验收日期：2026-08-30
目标主机：`192.168.1.134`（`wp-pi-zero`）

## 实际硬件与系统

当前主机的设备树和 `/proc/cpuinfo` 均报告：

```text
Model    : Raspberry Pi Zero 2 W Rev 1.0
Revision : 902120
CPU(s)   : 4
```

这与此前口头描述的“一代 Zero WH”不一致。本记录以当前机器直接返回的数据为准；已部署功能在当前硬件上通过服务级验收。

- 操作系统：Raspbian GNU/Linux 13（Trixie）
- 内核：`6.18.34+rpt-rpi-v7`
- 架构：`armv7l`
- Python：`3.13.5`
- Pillow：`11.1.0`
- GPIO/SPI Python 模块：`lgpio`、`spidev`

## HAT 引脚

实物为 1.3 寸 SH1106 OLED HAT，分辨率 128×64，使用 SPI0/CE0：

- 屏幕：DC=GPIO24、RST=GPIO25；OLED 自发光，没有背光引脚
- SPI：mode 3，1MHz
- 独立键：KEY1=GPIO21、KEY2=GPIO20、KEY3=GPIO16
- 摇杆：UP=GPIO6、DOWN=GPIO19、LEFT=GPIO5、RIGHT=GPIO26、PRESS=GPIO13

此前误按 ST7789 240×240 彩屏实现，导致屏幕始终黑屏。Waveshare SH1106 官方示例已在实机短暂点亮，证明屏幕、接线和 SPI 链路可用；示例退出后释放 RST 引脚，屏幕随即复位熄灭。生产服务必须在运行期间保持 GPIO25 为高。

`/boot/firmware/config.txt` 已启用：

```ini
dtparam=spi=on

[all]
dtoverlay=dwc2,dr_mode=peripheral
```

`[cm5]` 段中仍存在 `dtoverlay=dwc2,dr_mode=host`，但该条件不适用于当前 Zero 2 W；实际生效的是 `[all]` 的 peripheral 配置。

## USB 复合设备

Gadget 现在提供三个 HID 接口：

| 设备 | 用途 | 报告长度 |
|---|---|---:|
| `/dev/hidg0` | 键盘 | 8 |
| `/dev/hidg1` | 相对鼠标 | 4 |
| `/dev/hidg2` | 绝对鼠标 | 6 |

绝对鼠标在释放按键时保留最后坐标；服务写入失败时不提前更新内部坐标状态。联合释放会分别尝试键盘、相对鼠标和绝对鼠标，单个接口失败不会阻止其余接口释放。

本地命令：

```bash
kbdctl release-all
mousectl release-all
sudo /usr/local/sbin/kvm-release-all
```

## 状态屏与实体按键

状态页使用 128×64 单色固定布局，显示 Wi-Fi IP、CPU、温度、内存、磁盘和 USB 配置。系统状态每秒采样；数据变化、按键事件或最长 5 秒间隔时刷新。字体对象单独缓存，避免重复加载和构造字体。

- 摇杆上下：进入菜单并移动选项
- 摇杆按下/KEY2：选择当前菜单项
- KEY1/短按 KEY3：返回状态页
- 长按 KEY3 至少 1.5 秒：脱网执行本机键鼠紧急释放
- 长按 KEY2：只在存在待审批计划时产生审批动作

Phase 3 部署后，SAFE、Windows/Ubuntu ISO 和 Windows/Linux OS LINK 已通过固定白名单的 `profilectl` 接入；ISO 与 OS LINK 仍要求长按 KEY2 确认。POWER 动作仍只记录选择，不执行关机。面板不执行 SSH。

## 服务与部署

当前以下服务均已设置为 `enabled`，重启后实测均为 `active`：

```text
zero-kvm-gadget.service
zero-kbd.service
zero-mouse.service
zero-kvm-panel.service
```

其中旧 `zero-kbd-gadget.service` 已在 Phase 3 部署后改为 `disabled/inactive`；当前实际启用的是 `zero-kvm-gadget.service`、`zero-kbd.service`、`zero-mouse.service` 和 `zero-kvm-panel.service`。

此前 Phase 2 部署使用受控顺序：停止面板、鼠标和键盘服务，校验部署包，重启 Gadget，确认 `/dev/hidg0..2` 后，再启动键盘、鼠标和面板。SH1106 文件首次部署时只重启了 `zero-kvm-panel.service`；随后补齐 Phase 3 profile runtime 时，按受控顺序切换了一次 Gadget 并恢复三个消费者。仓库当前 `SHA256SUMS` 的 28 个文件已在本地逐项复算，结果为 `28/28 OK`；实机上的两个 OLED 运行文件与仓库一致：

```text
1fb2481944528a16116b750b2eb1757c6568d995988baf6d8deacac78feb7ec7  sh1106.py
8a3727a8cdcbdeebe3834a121bc629d3f82a5d4aa382976fe8ce0cbde6ece7e0  panel_service.py
```

升级前备份：

```text
/var/backups/zero-kvm-phase2-20260830-2d9e30c
/var/backups/zero-kvm-sh1106-20260830-195827
/var/backups/zero-kvm-sh1106-20260830-200839-cleanup
/var/backups/zero-kvm-profile-20260830-202249
```

## 自动化与实机验收结果

本地回归测试：

```text
157 tests
OK (skipped=1: Windows 上 AF_UNIX 不可用)
```

重启后的机器验证：

- `/dev/spidev0.0` 存在
- `/dev/hidg0`、`/dev/hidg1`、`/dev/hidg2` 均存在
- 三个 ConfigFS `report_length` 实测为 `8 4 6`
- 当前通过 USB 扩展板连接 Windows 主机，UDC 状态为 `configured`；键盘与鼠标 `release-all` 均返回 `ok`
- 四个 systemd 服务均为 `enabled`、`active`
- 面板日志没有运行时错误；`NRestarts=0`
- `GPIO24`、`GPIO25` 均为输出高电平，运行期间 RST 未被释放
- 安全重启后，主机离线并在 23 秒后恢复；键盘、鼠标、面板和三个 HID 接口均由开机流程自动恢复
- 重启后面板进程持续运行超过 75 秒，PID 未变化，日志无 warning 或 traceback
- 用户已确认 OLED 持续显示状态页、摇杆可进入并移动菜单、KEY1 可返回状态页
- Phase 3 profile runtime 部署后再次重启，默认配置为 `SAFE`，旧 Gadget 保持停用，新管理器和三个本地服务均自动恢复且 `NRestarts=0`
- Windows 实际枚举 1 个键盘、2 个鼠标和对应 3 个 HID 输入接口；Zero 向空白记事本发送带空格长文本成功
- 首次长文本验收发现 `kbdctl` 固定 1 秒超时会让客户端提前断开，并导致服务回包时触发 `BrokenPipeError`。现已将合法请求等待上限改为 120 秒并容忍客户端提前断开；键盘报告间隔从 20ms 调整为 40ms，实机长文本、ISO 回切和 RNDIS 并存时的带空格输入均通过，服务 `NRestarts=0`、warning 日志为空
- Windows 与 Ubuntu ISO 均在 Windows 上实际枚举为 `K:` 只读 USB 光驱；返回 SAFE 后光驱消失，7 个 HID/Composite 设备恢复且状态均为 `OK`
- Windows RNDIS 实际枚举后，网卡、键盘、2 个鼠标和对应 HID/Composite 共 8 个设备全部为 `OK`；网卡获得 `10.55.0.48/24`，公网 HTTP/HTTPS 返回 200，从 USB 源地址访问 Zero SSH 和局域网 3B SSH 均超时，而正常局域网到 3B SSH 成功
- RNDIS 验收后已回到 SAFE generation 15，USB 网卡、网络规则和光驱均清理，Windows 端 7 个 HID/Composite 设备全部恢复为 `OK`

Phase 3 部署并完成开机 ISO 校验后的空闲态资源快照（CPU 为 5 秒增量，不是包含哈希过程的生命周期平均值）：

```text
profile CPU     0.0%
keyboard CPU    0.0%
mouse CPU       0.0%
panel CPU       4.8%
profile RSS     15752 KiB
keyboard RSS    11308 KiB
mouse RSS       12436 KiB
panel RSS       18604 KiB
system load     1.07 1.73 1.19（哈希刚结束）
ten minutes later 0.04 0.39 0.73
memory total    425 MiB
memory used     141 MiB
memory available 283 MiB
swap used       0 MiB / 424 MiB
root filesystem 29 GiB total, 17 GiB used, 11 GiB available, 62%
CPU temperature 49.9 C
```

新 profile manager 每次启动会在后台完整读取约 15GB 的两份 ISO，各校验一轮；本次实测约 11 分钟，期间约占一个 CPU 核的 43%，结束后验证线程退出，profile manager 回到 0.0% CPU。

SH1106 与实体按键最终验收：

- 用户在 USB 主机连接状态下长按 KEY3，SAFE generation 实测从 6 增至 7
- `zero-kvm-gadget`、`zero-kbd`、`zero-mouse`、`zero-kvm-panel` 的 PID 均未变化，`NRestarts=0`
- 键盘和鼠标联合释放均返回 `ok`，四个服务从按键触发起的 warning 日志为空
- Windows 端仍枚举 7 个状态为 `OK` 的 HID/Composite 设备，光驱为 0，急停后保持 SAFE

Windows 端相对移动、绝对移动、左右中键和滚轮的最终可见效果属于 USB 输入 Phase 2 的主机侧验收，不是本次 OLED 改造的完成条件。

## 回退到升级前键盘服务

仅在确实需要回退时执行；若 `/boot/firmware/config.txt` 在 2026-08-30 后还有其他修改，不要直接覆盖整个配置文件。

```bash
sudo systemctl disable --now zero-kvm-panel.service zero-mouse.service
sudo systemctl stop zero-kbd.service zero-kbd-gadget.service
sudo install -m 0755 /var/backups/zero-kvm-phase2-20260830-2d9e30c/zero-kbd-gadget.before /usr/local/sbin/zero-kbd-gadget
sudo install -m 0755 /var/backups/zero-kvm-phase2-20260830-2d9e30c/kbdctl.before /usr/local/bin/kbdctl
sudo install -m 0644 /var/backups/zero-kvm-phase2-20260830-2d9e30c/lib-zero-kbd.before/keymap.py /usr/local/lib/zero-kbd/keymap.py
sudo install -m 0644 /var/backups/zero-kvm-phase2-20260830-2d9e30c/lib-zero-kbd.before/service.py /usr/local/lib/zero-kbd/service.py
sudo install -m 0644 /var/backups/zero-kvm-phase2-20260830-2d9e30c/zero-kbd-gadget.service.before /etc/systemd/system/zero-kbd-gadget.service
sudo install -m 0644 /var/backups/zero-kvm-phase2-20260830-2d9e30c/zero-kbd.service.before /etc/systemd/system/zero-kbd.service
sudo systemctl daemon-reload
sudo systemctl enable --now zero-kbd-gadget.service zero-kbd.service
```
