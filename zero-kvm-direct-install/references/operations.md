# Zero KVM 直连操作手册

## 连接和核对

接线为「目标机 HDMI 输出 → HDMI 采集板」和「树莓派 USB 数据口 → 目标机 USB」。树莓派由独立电源供电，经网络接 SSH。能 SSH 只说明 Pi 在线，USB、HDMI 需要各自确认。若目标机重启时 Pi boot ID 改变，先修正供电。以发生重启前后的 boot ID 为证据。

从 harness 的 SSH 工具连接预先登记的主机，校验主机密钥。以下命令均在 Pi 执行，按现场授权使用 `sudo`。

```bash
cat /proc/sys/kernel/random/boot_id
sudo /usr/local/bin/profilectl status
for udc in /sys/class/udc/*; do printf '%s ' "${udc##*/}"; cat "$udc/state"; done
sudo ls -l /sys/kernel/config/usb_gadget/zero_kvm/configs/c.1
sudo v4l2-ctl -d /dev/v4l-subdev0 --query-dv-timings
```

`configured` 表示 USB 配置被主机选中。还要检查当前配置链接和画面响应。若状态是 `not attached`，从独立电源、数据口、线和主机状态查起。处于安装期时保持连接，避免盲重启 Pi。每次提示目标机重启，区分目标机和 Pi。

## 读取画面和发送输入

已部署的 Pi 提供 `CaptureService().still()`。调用下列代码时应将 SSH 标准输出直接写成本地 PNG，再送视觉判读。可用 SSH 的文件传输代替标准输出。采集或传输二进制时使用无 PTY 会话。当前帧替换上一帧即可，另留少量关键证据。每次读图记录帧时间、尺寸、阶段和动作后变化。

```bash
sudo -n env PYTHONPATH=/usr/local/lib/zero-kbd python3 - <<'PY'
import sys
from zero_capture import CaptureService

metadata, png = CaptureService().still()
sys.stdout.buffer.write(png)
PY
```

有已部署且验证的低帧率视频流时，可让人连续监看。模型可从同一流选取原分辨率帧确认文字与控件，利用相邻帧判断变化。BIOS 启动按键仍由 Pi 本地按截止时间发送。出现空白缩略图时，检查原始 PNG 和 HDMI 时序，供用户直接打开原图。

首次接入 harness 时先验证它能执行 SSH、接收原始 PNG 并识别当前页面。模型接口缺少图像输入时，接入可用的视觉识别通道。进入需要按坐标操作的阶段前，用无害控件验证视觉和输入的完整链路。

如果 HDMI 暂失，连续查询时序并核对 USB。若采集芯片有稳定同步但时序超出采集范围，可在这台 TC358743 上临时限制 EDID。附带的 [720p 脚本](../scripts/set-720p-edid.py) 适用于固件默认 EDID 与脚本预检一致的设备。先核对节点与原始 EDID，保留源文件。修改 EDID 会造成一次 HDMI 重协商。在同一台目标机曾观测到超宽信号，临时 720p 后可稳定读到 1280×720。恢复时使用部署原 EDID，重新确认采集信号。

```bash
sudo /usr/local/bin/kbdctl press DELETE
sudo /usr/local/bin/kbdctl combo CTRL ALT T
sudo /usr/local/bin/kbdctl type 'lsblk -dn -o NAME,MODEL,SIZE,TRAN'
sudo /usr/local/bin/mousectl move absolute X Y
sudo /usr/local/bin/mousectl click left
```

上面的键是语法示例，按实际界面选择。鼠标需要相应 HID 已挂载并启用。该版本绝对坐标范围为 0–32767。对于无缩放的全画面，先按 `round(x*32767/(W-1))` 和 `round(y*32767/(H-1))` 换算，再用无害控件校准。网页上若存在缩放、裁剪或留黑，先回到真实帧坐标。输入请求成功只证明 Pi 接受了请求。长文本输入耗时随字符数增长，分块并核对回显。密码字段须为掩码，凭据使用 harness 的秘密通道，避免将它带入命令行参数、截屏或日志。

有 Pi 上受保护的凭据输入时，已实测可在一个 Python 进程中通过 `runpy.run_path('/usr/local/bin/kbdctl')['call_service']` 调用键盘 UNIX socket，发送 `call_service('/run/zero-kbd.sock', {'command': 'type', 'text': secret})`。校验返回的 `ok`。把凭据作为进程内的值传入，输出仅记录成功或失败。安装器的 `Password` 和 `Confirm password` 要分别核对焦点。

## BIOS 重启与安装镜像

- 已在 BIOS 时，优先找保存与退出页中的 **Boot Override**（单次启动）。调整启动顺序时核对条目与保存内容，再用 BIOS 的 **Save & Reset** 重启。
- 从系统进入 BIOS 时，先确认主板入口键。用户不清楚时读 POST 提示。系统支持直进固件时，可用 Linux 的 `systemctl reboot --firmware-setup` 或 Windows 的 `shutdown.exe /r /fw /t 0`。本机原 Windows 是 Legacy 启动，实测后一命令报固件 UI 不支持。使用普通系统重启和本地按键窗口可恢复。
- 确认界面已经等 Enter 时，用 `confirm_usb_reset` 在 Pi 本地提交 Enter，等待 USB 支持的重连信号，再循环短按。重启已由另一条正常路径发起时可提前用 `usb_reset` 等待。**`confirm_usb_reset` 自己会发 Enter**。
- USB 可能不出现预期的重连，或关机比探测窗口久。超时后读取 HDMI 和 USB。已观测进入重启窗口时，使用 `--trigger none` 对确认过的按键做一次短时间窗。看见系统桌面代表错过窗口，可从系统正常重启一次，再核实；遇到不同主板或 RAID 组合键时，优先向用户确认或读实际固件提示。
- Live 环境下若安装器出现 **Restart now**，优先用它执行正常重启。介质移除提示出现后按下一节处理。Ctrl+Alt+Delete 只在该画面明确支持、且没有正在写盘的安装任务时使用。Pi 一直在线、HDMI 已灭且目标仍无反馈时，才排查需不需要现场按电源。

```bash
# 读取本次 profile、generation 和 Pi boot ID，替换示例变量。
sudo /usr/local/bin/kbdctl boot-entry --trigger confirm_usb_reset \
  --expected-profile "${profile}" --expected-generation "${generation}" \
  --expected-boot-id "${pi_boot_id}" \
  --delay-ms 0 --duration-ms 18000 --interval-ms 250 DELETE

# 已观察到主机进入重启窗口时，使用同一个已确认的入口键。
sudo /usr/local/bin/kbdctl boot-entry --trigger none \
  --delay-ms 0 --duration-ms 18000 --interval-ms 250 DELETE
```

按用户指定的系统选择 `profilectl boot-ubuntu` 或 `profilectl boot-windows`。当前手册实测安装步骤覆盖 Ubuntu。切换会重建 USB，完成后核对 `profilectl status` 中的版本、generation 和整文件摘要，再核对 LUN。

```bash
sudo /usr/local/bin/profilectl boot-ubuntu
sudo /usr/local/bin/profilectl status
lun=/sys/kernel/config/usb_gadget/zero_kvm/functions/mass_storage.usb0/lun.0
sudo cat "$lun/file" "$lun/ro"
```

大镜像校验可能耗时。CLI 超时时应先查看服务在做什么和最新状态，避免堆叠重复切换。LUN 的 `ro` 应为 `1`。从已有 Windows 检测到虚拟盘但系统提示格式化时，关闭该提示。

## AMI 看不到虚拟 USB 的处理

当 UDC 已 `configured`、LUN 指向正确镜像并只读、键盘也有效时，先查固件启动项和 UEFI Shell 的设备映射。该 AMI 上包含键盘、双鼠标和 ISO 的复合配置下，UEFI Shell 没列出安装盘。改成键盘加 ISO 后列出了 USB 安装文件系统。

1. 在 BIOS 或 UEFI Shell 中，记录 ConfigFS 的 UDC 值、全部配置链接、profile 及 generation、LUN 路径与只读标志。
2. 只在已确认属于此 Pi 且正在固件阶段时，通过管理权限释放按键，停止 `zero-mouse`，解绑该 gadget 的 `UDC`。用已记录的链接名称仅移除额外的 `hid.usb1` 与 `hid.usb2`。保留 `hid.usb0`、`mass_storage.usb0` 及 LUN 内容，再绑定原 UDC。确认主机重新枚举、实际链接和只读挂载。失败时恢复记录的链接、原绑定及鼠标服务。
3. 若 UEFI Shell 已打开，运行 `connect -r`、`map -r`，依照 USB 设备路径识别它的 `fsN:`。运行 `ls fsN:\EFI\BOOT`，确认后启动 `fsN:\EFI\BOOT\BOOTX64.EFI`。盘符以当次输出为准。这是单次启动。能走 Boot Override 时优先使用。
4. 这种临时调整不会改变 profile 的状态字段，也不持久。始终核对实际链接，并在 Live 读盘阶段保持现有挂载。

## 安装界面和 Live 临时触控

进入 Live 后，用终端执行 `lsblk -bd -o NAME,SIZE,MODEL,TRAN,TYPE`。按型号、容量、总线确认目标内置盘，单独识别 USB 安装介质。默认应用选项、文件系统、时区和账户以用户明确配置为准。根据安装器当前画面推进。在 **Ready to install** 核对 **Installation disk** 和各分区，确认 EFI 分区和根分区都位于授权的磁盘，USB 介质显示 **Unchanged**，再提交。

最小 USB 复合配置只提供键盘。若 Tab 与 Enter 无法推进 Flutter 界面，可在 Ubuntu Live 环境借助 [临时触控脚本](../scripts/live-tap.py)。要求 Live 有 `/dev/uinput`、`sudo -n` 和 1280×720 的单显示画面。脚本只在 Live 创建单次触控设备，退出即释放。步骤如下。

1. 通过 Pi HID `Ctrl+Alt+T` 打开 Live 终端。
2. 在 harness 本地按下列方式生成一条 ASCII 命令。通过 Pi 的 `kbdctl type` 发送到 Live 终端，给予长输入足够时间，再按 Enter。脚本实际落在目标机 Live 的 `/tmp`。核对终端显示的 SHA256 和本地文件一致。
3. 关闭 Live 终端。每次需要点击，确认最新帧和目标坐标，打开 `Alt+F2` 并输入 `sudo -n /usr/bin/python3 /tmp/fixmaster-tap.py X Y`，按 Enter，等待输入初始化及页面稳定后看结果。有些页面的 Next 同坐标，可用 Alt+F2 历史重复上一个触控命令，前提是页面和控件已看清。

```python
import base64
import hashlib
from pathlib import Path
import zlib

raw = Path("scripts/live-tap.py").read_bytes()
payload = base64.b64encode(zlib.compress(raw)).decode("ascii")
line = (
    "import base64,pathlib,zlib;"
    "pathlib.Path('/tmp/fixmaster-tap.py').write_bytes("
    f"zlib.decompress(base64.b64decode('{payload}')))"
)
print(f'python3 -c "{line}" && sha256sum /tmp/fixmaster-tap.py')
print(hashlib.sha256(raw).hexdigest())
```

## 安装等待、重启与验收

- 安装时间根据日志判断。可打开安装器右下角的日志视图。文件复制阶段看 `/target` 与 `rsync`。自动更新可能先长时间算依赖，随后才下载、解包和配置。用 `ps` 和 `/target/var/log/unattended-upgrades/` 的日志核对。软件包正在配置时保持供电和镜像稳定。
- 代理地址有明确授权时，从目标系统发一条只读请求验证代理能访问发行版软件源。代理只影响网络取包，现场进度由实际日志判定。
- 安装完成标志为 **Installation complete**。正常交付点击 **Restart now**。看到 **Please remove the installation medium** 后，将 Pi 切回 `profilectl runtime` 或经核实可以工作的 `safe`，确认安装 LUN 已退出且键盘枚举，然后按提示 Enter。若安装器已自动重启，从实际启动页判断。进入的是安装介质时，先退出介质，再用 BIOS 的 `ubuntu` 启动项或内置盘启动。
- 正常验收要看到登录页，使用私密凭据登录，并验证 `lsb_release -ds`、`findmnt -no SOURCE,FSTYPE /`、`lsblk` 和账户。用户要求停在 BIOS 时，核对 BIOS 画面、Pi 状态和镜像实际挂载情况，把首次启动状态明确交给下一位执行者。

