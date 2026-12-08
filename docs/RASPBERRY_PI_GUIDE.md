# Fix Master 树莓派端代码说明与硬件部署指南

本说明面向 **Raspberry Pi Zero 2 W 物理 KVM 节点**，详细介绍硬件连接、树莓派端代码结构、系统环境与内核配置、USB 复合外设（键盘 / 双鼠标 / Xbox 手柄 / 虚拟安装盘）部署、`uStreamer` 低延迟硬件视频推流调优及常见问题排查。

> 独立控制机/Docker Web 工作台与 AI 副驾的部署，请阅读 **[服务端代码说明与使用指南](SERVER_GUIDE.md)**。

---

## 一、硬件清单与物理接线

### 1.1 推荐硬件清单

| 组件 | 规格建议 | 作用 |
| --- | --- | --- |
| **主控板** | Raspberry Pi Zero 2 W（亦兼容 Zero WH，但 Zero 2 W 推流与多外设更稳） | 运行 Linux USB Gadget 与视频采集推流 |
| **HDMI 采集桥** | **TC358743** HDMI-to-CSI 采集模块（带 CSI 排线） | 将目标主机 HDMI 信号直采进树莓派 CSI 接口 |
| **USB OTG 数据线** | Micro-USB（支持数据传输）→ USB-A 线 | 将树莓派 `USB` 数据口接到目标主机的 USB 接口 |
| **独立供电** | 5V 2.5A 独立电源 + Micro-USB 供电线（接 `PWR IN` 口） | **强烈建议独立供电**，避免目标机重启/断电时树莓派跟着掉电 |
| **MicroSD 卡** | 32GB / 64GB 高速卡（A1/A2） | 存放系统与只读 Ubuntu / Windows 安装镜像 |

### 1.2 物理接线拓扑

```text
[被控目标主机]
   ├── HDMI OUT  ────(HDMI线)────▶ [TC358743 采集板] ──(CSI排线)──▶ [Pi Zero 2 W CSI口]
   └── USB-A 口  ────(数据线)────▶ [Pi Zero 2 W "USB" OTG数据口]

[5V 独立电源]   ────(供电线)────▶ [Pi Zero 2 W "PWR IN" 供电口]
[WiFi 局域网]   ◀──(SSH + HTTP 8080)──▶ [Fix Master 服务端主机]
```

> [!CAUTION]
> **切勿将 USB 数据线插错到 `PWR IN` 口**（只有靠中间的 `USB` 口支持 OTG Device 模式）；同时务必使用**带数据线的正宗 Micro-USB 线**，纯充电线会导致目标机无法识别任何 USB 外设。

---

## 二、树莓派端代码结构说明

树莓派端代码位于仓库的 `work/zero-kbd/` 目录，分为 **核心底座（v0.1 稳定层）** 与 **v0.2 增强扩展（`v02-addons/`）** 两部分：

```text
work/zero-kbd/
├── src/                                # 核心外设、Profile、采集与命令行工具
│   ├── service.py / kbdctl / keymap.py # 键盘 HID 守护进程 (/dev/hidg0 <-> /run/zero-kbd.sock) 与 CLI
│   ├── mouse_service.py / mousectl / mouse.py # 双鼠标 HID 服务 (/dev/hidg1 相对 + /dev/hidg2 绝对 <-> /run/zero-mouse.sock)
│   ├── profile_service.py / profilectl / profile.py # USB Profile 热切换与 ISO 后台 SHA256 完整性校验服务
│   ├── zero-kvm-gadget                 # USB OTG ConfigFS 复合设备构建脚本（含安全回退机制）
│   ├── kvm-release-all                 # 急停/切模式前释放全部卡住按键的保护脚本
│   ├── zero_capture.py / zero-kvm-capture-setup # TC358743 HDMI 采集初始化与静态抓图工具
│   ├── media_policy.py                 # ISO/IMG 介质策略校验（只读/光驱/磁盘模式判定）
│   ├── kvm_executor.py                 # 受限动作本地执行器
│   ├── panel_service.py / sh1106.py    # 可选 SH1106 OLED 硬件状态小屏驱动
│   └── zero-kvm-network                # 可选 USB RNDIS/ECM 虚拟网卡配置脚本
├── systemd/                            # 核心 systemd 服务单元
│   ├── zero-kvm-gadget.service         # 启动并守护 profile_service.py（默认开机进入 safe 安全态）
│   ├── zero-kbd.service                # 键盘 Unix Socket 服务
│   ├── zero-mouse.service              # 鼠标 Unix Socket 服务
│   ├── zero-kvm-capture-ready.service  # 开机初始化 TC358743 /dev/v4l-subdev0 与 EDID
│   └── zero-kvm-executor.service       # 受限执行器服务
├── config/
│   ├── zero-kbd.modules.conf           # 内核模块加载清单（dwc2 + libcomposite）
│   ├── zero-kvm.json.example           # 镜像路径与 SHA256SUMS 配置文件模板
│   └── zero-kvm-dnsmasq.conf / zero-kvm.nft # 可选隔离网络规则
├── v02-addons/                         # 【v0.2 增强组件】
│   ├── zero-kvm-gadget                 # 升级版 Gadget 脚本：修复绝对鼠标 Physical Min/Max + 在 runtime 新增 hid.usb3 Xbox 手柄
│   ├── gamepad_service.py              # USB HID Xbox 手柄守护进程 (/dev/hidg3 <-> /run/zero-gamepad.sock，12 字节 17 键 4 轴报表)
│   ├── systemd/
│   │   ├── zero-gamepad.service        # 手柄服务单元
│   │   ├── zero-kvm-ustreamer.service  # uStreamer 硬件 M2M JPEG 低延迟视频流服务（20 FPS / quality 60）
│   │   └── zero-wifi-lowlatency.service# 开机禁用 wlan0 省电模式，消除 WiFi 延迟抖动
│   └── udev/
│       └── 99-zero-gamepad.rules       # 检测到 /dev/hidg3 出现时自动拉起 zero-gamepad.service
├── tools/build_windows_usb.py          # Windows UEFI 只读磁盘镜像构建工具
└── tests/                              # 树莓派端 Python 单元测试
```

---

## 三、树莓派端分步部署指南

### 第 1 步：开启内核 USB OTG 与 TC358743 支持

在树莓派（Raspberry Pi OS Bookworm / Trixie 64-bit Lite）上执行：

1. 编辑 `/boot/firmware/config.txt`（旧版系统为 `/boot/config.txt`），在末尾确认或添加：
   ```ini
   dtoverlay=dwc2,dr_mode=peripheral
   dtoverlay=tc358743
   ```
2. 启用开机自动加载 `dwc2` 与 `libcomposite` 模块：
   ```bash
   sudo cp work/zero-kbd/config/zero-kbd.modules.conf /etc/modules-load.d/zero-kbd.conf
   ```
3. 重启树莓派后验证 UDC 与视频节点是否存在：
   ```bash
   ls /sys/class/udc/          # 应看到如 3f980000.usb
   ls -l /dev/video0 /dev/v4l-subdev0 /dev/video31
   ```

---

### 第 2 步：安装系统基础软件包与 `uStreamer`

```bash
sudo apt update
sudo apt install -y python3 v4l-utils iw ustreamer
```

---

### 第 3 步：部署核心外设服务与 v0.2 增强脚本

以下示例假设你的树莓派登录用户为 `pi`（若使用其他用户名，请将命令与 service 文件中的 `--group pi` 替换为你的实际用户名）：

```bash
# 1. 创建安装目录
sudo mkdir -p /usr/local/lib/zero-kbd /usr/local/share/zero-kvm /etc/zero-kvm /srv/zero-kvm/images

# 2. 部署核心库与 CLI 工具
sudo cp work/zero-kbd/src/*.py /usr/local/lib/zero-kbd/
sudo cp work/zero-kbd/v02-addons/gamepad_service.py /usr/local/lib/zero-kbd/
sudo install -m 0755 work/zero-kbd/src/kbdctl work/zero-kbd/src/mousectl work/zero-kbd/src/profilectl /usr/local/bin/
sudo install -m 0755 work/zero-kbd/src/kvm-release-all work/zero-kbd/src/zero-kvm-capture-setup work/zero-kbd/src/zero-kvm-service-stop /usr/local/sbin/

# 3. 部署 v0.2 升级版 USB Gadget 脚本（含修复后的 1:1 绝对鼠标与 runtime Xbox 手柄）
sudo install -m 0755 work/zero-kbd/v02-addons/zero-kvm-gadget /usr/local/sbin/zero-kvm-gadget

# 4. 复制 EDID 文件（用于 720p 兼容性协商）
sudo cp work/pi3-kvm/edid/two-lane.edid /usr/local/share/zero-kvm/two-lane.edid

# 5. 部署配置文件模板并按实际镜像路径编辑
sudo cp work/zero-kbd/config/zero-kvm.json.example /etc/zero-kvm/config.json
```

---

### 第 4 步：准备只读系统镜像与 `SHA256SUMS`

将 Ubuntu / Windows 安装镜像放到 `/srv/zero-kvm/images/`，设为只读并生成 `SHA256SUMS`（`profile_service.py` 强制校验哈希后才允许挂载）：

```bash
cd /srv/zero-kvm/images
sudo chmod 0444 *.iso *.img 2>/dev/null || true
sha256sum ubuntu-*.iso windows-*.img | sudo tee /srv/zero-kvm/images/SHA256SUMS
```

随后检查 `/etc/zero-kvm/config.json` 中的 `images.boot_ubuntu` 与 `images.boot_windows` 路径是否与实际文件名一致。

---

### 第 5 步：安装 systemd 服务与 udev 规则

```bash
# 1. 安装核心与 v0.2 服务单元（请按实际用户名核对 --group 参数）
sudo cp work/zero-kbd/systemd/zero-kvm-gadget.service \
        work/zero-kbd/systemd/zero-kbd.service \
        work/zero-kbd/systemd/zero-mouse.service \
        work/zero-kbd/systemd/zero-kvm-capture-ready.service \
        work/zero-kbd/v02-addons/systemd/zero-gamepad.service \
        work/zero-kbd/v02-addons/systemd/zero-kvm-ustreamer.service \
        work/zero-kbd/v02-addons/systemd/zero-wifi-lowlatency.service \
        /etc/systemd/system/

# 如你的登录用户不是 wuxiu/pi，请统一替换为你的用户名（示例替换为 $USER）：
sudo sed -i "s/--group wuxiu/--group $USER/g; s/--group pi/--group $USER/g" \
    /etc/systemd/system/zero-kbd.service \
    /etc/systemd/system/zero-mouse.service \
    /etc/systemd/system/zero-gamepad.service

# 2. 创建 uStreamer 专用采集用户（若尚未创建）
id zero-kvm-capture >/dev/null 2>&1 || sudo useradd -r -s /usr/sbin/nologin -G video zero-kvm-capture

# 3. 安装 Xbox 手柄热插拔 udev 规则
sudo cp work/zero-kbd/v02-addons/udev/99-zero-gamepad.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules

# 4. 启用并启动全部服务
sudo systemctl daemon-reload
sudo systemctl enable --now zero-wifi-lowlatency.service \
                            zero-kvm-capture-ready.service \
                            zero-kvm-gadget.service \
                            zero-kbd.service \
                            zero-kvm-ustreamer.service
```

---

## 四、树莓派端自检与验收命令

部署完成后，在树莓派上执行以下命令确认 4 条核心链路全部正常：

```bash
# 1. 查看 USB Profile 与 UDC 枚举状态（应为 configured）
profilectl status
cat /sys/class/udc/*/state

# 2. 查看 uStreamer 视频流状态（应返回 ok: true 且 captured_fps > 0）
curl -s http://127.0.0.1:8080/state

# 3. 检查 WiFi 省电是否已关闭（应输出 Power save: off）
sudo /sbin/iw dev wlan0 get power_save

# 4. 查看当前激活的 HID 节点与 Unix Socket 权限（应为 root:<你的用户> 660）
ls -la /dev/hidg* /run/zero-*.sock

# 5. 获取 SSH 主机指纹（填入服务端「系统配置 -> 树莓派 KVM -> 期望的主机指纹」）
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

切换到运行态测试键盘、双鼠标与 Xbox 手柄全部就绪：

```bash
sudo profilectl switch runtime
ls -la /dev/hidg0 /dev/hidg1 /dev/hidg2 /dev/hidg3
ls -la /run/zero-kbd.sock /run/zero-mouse.sock /run/zero-gamepad.sock
```

---

## 五、树莓派端性能调优与常见排障

1. **为什么 `uStreamer` 推荐 `--desired-fps=20 --quality=60`？**
   - Raspberry Pi Zero 2 W 仅有单天线 2.4GHz WiFi（实测有效 TCP 吞吐约 20–25 Mbps）。
   - 如果设为 60 FPS / quality 80，在 3D 游戏等全屏动态画面下码率可达 34 Mbps 以上，会打满 WiFi 队列导致 SSH 键鼠/手柄包严重堆积超时；限制在 `20 FPS / quality 60`（约 6 Mbps）可同时保证流畅 720p 画面与 **6–20 ms** 的超低操控延迟。
2. **开机刚重启时提示 `ISO 后台校验尚未完成`**
   - 树莓派每次冷启动，`profile_service.py` 会在后台低优先级对配置的所有镜像做 SHA256 校验，校验通过前拒绝挂载以防损坏介质；14GB 镜像在 SD 卡上约需 8–10 分钟，完成后即可正常切换。
3. **绝对鼠标无响应（`Errno 11`）**
   - 确认已部署 `v02-addons/zero-kvm-gadget`（为 `hid.usb2` 补齐了 `Physical Min/Max (0..32767)` 描述符，兼容 Ubuntu GNOME/Wayland 与 Windows）；若目标机仍在 BIOS 等不支持绝对坐标的环境，在工作台点 **`🕹️ 相对鼠标`** 或用键盘操作即可。
4. **AMI 主板 BIOS 看不到虚拟安装盘**
   - 在服务端工作台 **`💿 装系统 → ③ 兼容性工具`** 开启 **`AMI 精简 USB`**（临时解绑鼠标，只保留 `hid.usb0` 键盘 + `mass_storage.usb0` 安装盘），进系统后再关闭恢复鼠标。

---

## 六、树莓派端本地单元测试

在 Linux / WSL 环境的仓库根目录运行（不操作真实硬件）：

```bash
PYTHONPATH=work/zero-kbd/src python3 -m unittest discover -s work/zero-kbd/tests
```
