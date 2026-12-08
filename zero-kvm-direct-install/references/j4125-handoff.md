# J4125 设备交接记录

记录日期为 2026-11-27。交接时已在 HDMI 原图中确认 **Aptio Setup Utility → Main**。Ubuntu 安装器显示过 **Installation complete**，随后依用户要求重启并进入 BIOS。这轮安装后的第一次硬盘启动和登录还待验证。

| 项目 | 最近一次实测 |
| --- | --- |
| 树莓派 | `192.168.1.134`，SSH 用户 `wuxiu`，独立电源 |
| SSH 主机指纹 | `SHA256:<YOUR_PI_HOST_KEY_FINGERPRINT>` |
| Pi boot ID | `b9823de7-3088-474a-8934-0a48af5af5b0`，重连时重新读取 |
| 主板与入口键 | AMI Aptio，项目号 `1090NP-12-GMR-V142`，J4125，POST 提示按 Delete |
| HDMI | 捕获节点 `/dev/v4l-subdev0`，临时 720p EDID 保持生效 |
| USB | `3f980000.usb` 为 `configured`，配置链接仅 `hid.usb0` 与 `mass_storage.usb0` |
| 安装介质 | `boot_ubuntu` generation 3，LUN 只读，`/srv/zero-kvm/images/ubuntu-26.04.1-desktop-amd64.iso` |
| ISO SHA256 | `601e30fbf5d97759367c632e2c33630665039b7e2158fd068403da3ccf1bda1f` |
| 内部目标盘 | HITACHI HTS545025B9A300，250059350016 字节，当时为 `/dev/sda` |
| 安装参数 | Ubuntu 26.04.1 LTS、默认应用、整盘安装、无磁盘加密、English (US)、Asia/Shanghai |
| 新系统账户 | `wuxiu`，主机名 `fixmaster-j4125`，密码由操作方另走私密通道 |
| 用户提供的候选代理 | `http://<YOUR_PROXY_HOST>:7890`，未从安装后的系统验证 |

## 接手动作

1. 重新读取当前画面、Pi boot ID、USB 功能与 LUN。若沿用此状态重跑安装，ISO 已挂载，可直接从固件尝试启动。
2. 这次的已验证路径是用 **Save & Exit** 进入 UEFI Shell，执行 `connect -r`、`map -r`，从识别出的 USB 设备运行 `BOOTX64.EFI`。实测盘符为 `fs0:`，重跑时以当次映射为准。
3. 若用户改为验收已装系统，在 BIOS 阶段退出安装介质，使用 `ubuntu` 或对应内置盘启动项。若用户明确要求重跑整盘流程，先核对当前目标仍是授权的日立盘。
4. 本次重启进 BIOS 使用安装器的 **Restart now**。USB 重启探测先超时，随后 HDMI 同步消失。在这段重启窗口通过 Pi 发送 `--trigger none --duration-ms 18000 --interval-ms 250 DELETE`，最终拍到 BIOS 主页面。该方法的窗口由观测触发。

