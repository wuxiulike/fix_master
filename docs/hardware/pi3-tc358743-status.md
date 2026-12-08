# Raspberry Pi 3B + TC358743 当前状态

> 本页为旧 Pi 3 采集基线；现 TC358743 已移到 Zero，不能把本页服务/输入时序当作当前单 Zero 状态。迁移关系见 [开发总览](../development/README.md)。

记录日期：2026-08-29；有效 HDMI 与服务验收：2026-08-30
目标主机：`192.168.1.141`（`wp-pi-3b`）

## 硬件与系统

- 系统实际识别型号：Raspberry Pi 3 Model B Rev 1.2
- 操作系统：Debian GNU/Linux 13（Trixie），64 位
- 内核：`6.18.34+rpt-rpi-v8`
- TC358743 接口：标准摄像头接口、双通道 CSI-2

## 已执行配置

在 `/boot/firmware/config.txt` 的 `[all]` 段加入：

```ini
dtoverlay=tc358743
```

原配置备份：

```text
/boot/firmware/config.txt.backup-before-tc358743-20260829
```

## 重启后核验结果

内核成功识别采集芯片：

```text
tc358743 10-000f: tc358743 found @ 0x1e (i2c-11-mux (chan_id 1))
```

已加载模块：

```text
tc358743
bcm2835_unicam_legacy
```

采集设备：

```text
unicam (platform:3f801000.csi):
    /dev/video0
    /dev/media1
```

媒体拓扑已建立：

```text
tc358743 10-000f (/dev/v4l-subdev0)
    -> unicam-image (/dev/video0) [ENABLED, IMMUTABLE]
```

`/dev/video0` 支持：

- BGR3：24-bit BGR
- UYVY：4:2:2
- RGB3：24-bit RGB
- 最大 DV timings 能力：1920×1200，最大像素时钟 165 MHz

无 EDID 时的初始状态：

```text
Video input: Camera 0: no signal, no sync lock
VIDIOC_QUERY_DV_TIMINGS: failed: Link has been severed
power_present=1
```

这表示 HDMI 端检测到了 5V，但采集芯片没有 EDID，Hotplug 尚未启用，信号源不会输出 TMDS 视频。TC358743 的 I2C 探测、驱动绑定、CSI 链路和 V4L2 节点均已通过。

## 有效 HDMI 与带宽验证

`v4l2-ctl` 自带的通用 HDMI EDID 会使当前信号源选择 `1920x1080p60`。该模式无法由 Pi 3B 的双通道 CSI-2 接口承载，内核给出的直接证据是：

```text
unicam 3f801000.csi: Device has requested 4 data lanes, which is >2 configured in DT
```

部署的 `/usr/local/share/pi3-kvm/two-lane.edid` 不再宣传 1080p50/60，并以 720p60 作为详细时序。当前信号源最终选择：

```text
Detected format: 1280x960p60.00 (1800x1000)
Pixelclock: 108000000
Lanes needed: 2
Lanes in use: 2
Color space: YCbCr 422 16-bit
```

必须显式使用 UYVY422；BGR24 在该时序下会出现带宽导致的错位或不完整画面。截图和视频还会丢弃输入启动后的前 30 帧，再从稳定画面开始输出。

## 采集服务部署与验收

- FFmpeg：`7.1.5-0+deb13u1+rpt2`
- systemd：`pi3-kvm-capture.service`，状态 `enabled`、`active`
- 运行账户：`pi3-kvm`，组 `video`
- 本地接口：`/run/pi3-kvm/capture.sock`，仅 AF_UNIX，不监听 TCP
- 产物目录：`/var/lib/pi3-kvm/captures`

2026-08-30 的服务端到端验收：

```text
capturectl status -> signal=true, device=/dev/video0
still -> 145842 bytes
         sha256=80d8167b79c9df2de57319c74415a17675da9dd08e452894d6285df2a4f65b58
clip 3 -> 321261 bytes, 1280x960, 5 fps, 15 frames, 3.000000 seconds
          sha256=139215216846a9f503d513caec48c51041f05d0c0b8e37b982e8589cc5a8f417
```

截图已拉回本地肉眼检查，画面完整，无半绿、错位或截断。捕获媒体未提交到仓库。

仍未覆盖：

- 音频采集（本阶段未启用）
- 长时间连续录像稳定性
- 局域网媒体传输（当前只提供本地 Unix socket）

## 常用检查命令

```bash
v4l2-ctl --list-devices
v4l2-ctl -d /dev/video0 --all
v4l2-ctl -d /dev/video0 --query-dv-timings
media-ctl -d /dev/media1 -p
capturectl status
capturectl still
capturectl clip 3
```

## 回退

```bash
sudo cp -p /boot/firmware/config.txt.backup-before-tc358743-20260829 /boot/firmware/config.txt
sudo systemctl reboot
```
