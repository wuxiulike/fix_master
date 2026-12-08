# Zero USB HID Keyboard MVP 执行记录

> 最初 MVP 执行记录，保留当时原始输出；设备身份后续已由用户明确为唯一 Zero WH 一代。服务、输入法/供电状态和测试范围均已演进，现行交接请先读 [开发总览](../docs/development/README.md)。

日期：2026-08-28  
目标机：`192.168.1.134`  
硬件实测：Raspberry Pi Zero 2 W Rev 1.0  
范围：USB HID 键盘、本地 Unix Socket 服务、SSH 下的 `kbdctl` 控制；不包含鼠标、存储、USB 网络或中文输入。

## 最终结论

系统侧部署与 Windows 记事本实机验收均已完成。独立复审最终结论：Critical 0、Important 0、Ready Yes。

真实主机验收结果：USB Device Controller 状态为 `configured`。首次测试时 Windows 处于中文输入法状态，空格被输入法用于确认候选词，因此目标屏幕出现了中文转换且普通空格未保留；单独发送 `SPACE` 的对照测试能够正常产生空格，排除了 HID 键码、USB 接触和 Zero 服务故障。通过 Zero 发送 `kbdctl combo GUI SPACE` 将 Windows 切换到英文输入后，再发送 `zero keyboard test 123`，目标屏幕逐字完整显示，4 个空格全部保留。服务返回 `ok` 与目标屏幕内容已同时核验。

Windows 使用注意：HID 键盘只能发送按键，无法读取主机当前输入法。输入英文文本前若主机处于中文输入法，先执行一次 `kbdctl combo GUI SPACE`；不要在每次输入时无条件自动切换，否则可能从英文切回中文。

## 执行过的主要检查与结果

### 包与系统状态

```bash
cat /etc/os-release
uname -a
apt-cache policy util-linux libmount1 libsmartcols1 liblastlog2-2 eject fdisk mount
grep -R '^deb\|^Types:\|^URIs:\|^Suites:' /etc/apt/sources.list /etc/apt/sources.list.d 2>/dev/null
dpkg -l | grep -E 'util-linux|libmount1|libsmartcols1|liblastlog2-2|eject|fdisk|mount'
sudo dpkg --audit
sudo apt-get check
sudo dpkg -V linux-image-6.18.39+rpt-rpi-v7
vcgencmd get_throttled
```

已验证结果：

- Raspberry Pi OS / Raspbian 13 Trixie armhf，未发现混用 Bookworm/Forky/Sid 或 Debian 与 Raspbian 包源。
- 原依赖错误是 `util-linux` 同一安全更新被部分安装；相关包已统一为 `2.41.5-0+deb13u1`。
- `dpkg --audit` 无输出；`apt-get check` 成功。
- `dpkg -V linux-image-6.18.39+rpt-rpi-v7` 无输出。
- 当前运行内核：`6.18.39+rpt-rpi-v7`。
- 最终供电/降频状态：`throttled=0x0`。
- 按用户要求，没有继续追 `firmware-libertas` 更新，也没有处理未使用的 v6/v8 内核文件。

### 开发与测试

```powershell
python -m unittest discover -s work/zero-kbd/tests -v
```

```bash
cd /tmp/zero-kbd-stage-20260828
sha256sum -c SHA256SUMS
python3 -m unittest discover -s tests -v
sh -n src/zero-kbd-gadget
```

最终结果：Windows 本地与 Zero 上均为 27 tests PASS；7 个安装资产哈希全部通过；Shell 语法检查通过。

测试覆盖：

- US 键盘 ASCII、大小写、标点、F 键、别名和组合键。
- 每次按键后的全零释放报告。
- HID `EAGAIN`/`EWOULDBLOCK`/`InterruptedError` 有界重试。
- 短写、释放失败、USB 主机断开、停止信号与释放同时失败。
- 2 秒不完整请求超时，防止单个客户端永久阻塞服务。
- Gadget 严格解绑、清理失败可见性和启动失败清理 trap。

### 安装与启动配置

安装位置：

```text
/usr/local/lib/zero-kbd/keymap.py
/usr/local/lib/zero-kbd/service.py
/usr/local/bin/kbdctl
/usr/local/sbin/zero-kbd-gadget
/etc/modules-load.d/zero-kbd.conf
/etc/systemd/system/zero-kbd-gadget.service
/etc/systemd/system/zero-kbd.service
```

在 `/boot/firmware/config.txt` 的 `[all]` 末尾只增加：

```ini
# Zero USB HID keyboard gadget
dtoverlay=dwc2,dr_mode=peripheral
```

备份：`/boot/firmware/config.txt.zero-kbd-backup-20260828`

执行过一次受控重启。重启后验证：

```text
UDC: 3f980000.usb
zero-kbd-gadget.service: active
zero-kbd.service: active
/dev/hidg0: 字符设备
/run/zero-kbd.sock: socket 660 root wuxiu
ConfigFS MaxPower: 500 mA
```

`MaxPower` 的 ConfigFS 输入单位为 mA。500mA 是 USB 2.0 申报上限，不是本机峰值实测；Raspberry Pi 官方给 Zero 2 W 的裸板活动电流基线为 350mA。

### 最终文件哈希

```text
f0ee2ebba282ba4399069a60921e536d8a2e92dbb01b32d95eeebc09f75d2584  /usr/local/lib/zero-kbd/keymap.py
b50372752bb473bee6849ae94a6eef06e096b094357e403df158f1142263fcae  /usr/local/lib/zero-kbd/service.py
d135a50ccda243e8468a01d99fb359c1c38dfc418fd1cb6fdaf9294e1c5fbae3  /usr/local/bin/kbdctl
08918cacf6a9f03442e5d0b5a271490e83a93752ee0862cd808dab4359dd6cf1  /usr/local/sbin/zero-kbd-gadget
bc5457779722c7d7a0a55485d03a3ada8c4c590bf09fe3f204325f5be79919bf  /etc/modules-load.d/zero-kbd.conf
bfbbd84cf4b9060051b3b4dfb6a17e06158f18e6b6268a4bd11486131018dd01  /etc/systemd/system/zero-kbd-gadget.service
85c68d55ccfe0cc7301353441116887df489ffc0a0eaa9af8d21386bdf0eb2db  /etc/systemd/system/zero-kbd.service
2d4e26ed90484266c1a01e882d510b84aaf0503d89491b851d4740c8cbbb5f45  /boot/firmware/config.txt
```

## 使用命令

通过 SSH 登录 Zero 后：

```bash
kbdctl type "hello world"
kbdctl press ENTER
kbdctl press F2
kbdctl press DEL
kbdctl combo CTRL ALT DELETE
```

`CTRL ALT DELETE` 已验证命令构造和 HID 报告，但尚未向真实电脑发送。

## 真实连接安全要求

当前只接 PWR IN 独立电源、数据口未接电脑，这一状态安全。

接电脑时选择一种方式：

1. 先拔掉 PWR IN，再用靠近 HDMI 的 USB 数据口单线连接供电能力明确的电脑端口或有源 USB Hub；或
2. 保留独立电源，但数据线必须确认切断 5V/VBUS，只保留数据与地线。

禁止同时使用 PWR IN 独立电源和普通带 5V 的 USB 数据线。连接后先检查：

```bash
vcgencmd get_throttled
```

若不是 `throttled=0x0`，停止输入测试并处理供电。

## 回滚

```bash
sudo systemctl disable --now zero-kbd.service zero-kbd-gadget.service
sudo cp /boot/firmware/config.txt.zero-kbd-backup-20260828 /boot/firmware/config.txt
sudo systemctl daemon-reload
```

恢复后仅在启动配置和 v7 内核校验通过时重启。不要删除内核包、`rpi-usb-gadget` 或其他系统关键组件。
