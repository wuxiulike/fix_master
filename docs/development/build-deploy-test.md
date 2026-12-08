# 构建、部署、测试与运维手册

本页用于可复现开发与后续交接。**2026-09-03 用户已暂停硬件测试**；下面涉及 SSH、Profile、重启、输入和安装的命令都是未来经授权窗口的操作参考，本次文档归档没有执行它们。

## 1. 开发环境与发布单元

Windows 仓库根目录 `H:\py\fix_master`，WSL 对应 `/mnt/h/py/fix_master`。正式 Windows 镜像构建使用 WSL Ubuntu 22.04；不在 Zero 上安装 WIM/FAT32 转换工具。运行时使用系统 Python 3，GPIO/OLED 需要 `lgpio`、`spidev`、Pillow；采集需要 FFmpeg、v4l-utils 和受支持内核/设备树。

三个开发单元：

| 单元 | 测试目录 | 验证重点 |
| --- | --- | --- |
| Zero | `work/zero-kbd/tests` | HID、Profile、存储策略、采集、SSH/安装资产、面板、真实小镜像构建 |
| 旧控制面 | `work/pi3-kvm/tests` | 采集、视觉、审批、上下文、MCP、隔离/权限、闭环与故障恢复 |
| 共享协议 | `work/shared` | JSON schema 与正反测试向量，被双方测试引用 |

没有“执行安装器就是本地测试”的流程。两个 `install-secure-control.sh` 会创建账户、安装配置/服务和改变运行环境，不能在开发电脑或已工作的 Zero 上随意运行。

### 可复现本地检查

Linux/WSL：

```sh
cd /mnt/h/py/fix_master
PYTHONPATH=work/zero-kbd/src python3 -m unittest discover -s work/zero-kbd/tests
PYTHONPATH=work/pi3-kvm/src python3 -m unittest discover -s work/pi3-kvm/tests
python3 -m compileall -q work/zero-kbd/src work/zero-kbd/tools work/pi3-kvm/src
cd work/zero-kbd
sha256sum -c SHA256SUMS
sh -n install-secure-control.sh src/zero-kvm-gadget src/zero-kvm-network src/zero-kvm-capture-setup src/kvm-capture-ssh src/build-driver-iso
cd ../pi3-kvm
sh -n install-secure-control.sh verify-zero-host-key.sh
```

Windows（仓库根目录）：

```powershell
$previousPythonPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = 'H:\py\fix_master\work\zero-kbd\src'
    & C:\Python313\python.exe -m unittest discover -s work/zero-kbd/tests
    if ($LASTEXITCODE -ne 0) { throw 'Zero tests failed' }
    $env:PYTHONPATH = 'H:\py\fix_master\work\pi3-kvm\src'
    & C:\Python313\python.exe -m unittest discover -s work/pi3-kvm/tests
    if ($LASTEXITCODE -ne 0) { throw 'Pi 3 tests failed' }
    & C:\Python313\python.exe -m compileall -q work/zero-kbd/src work/zero-kbd/tools work/pi3-kvm/src
    if ($LASTEXITCODE -ne 0) { throw 'Compile failed' }
} finally {
    $env:PYTHONPATH = $previousPythonPath
}
git diff --check
```

Windows AF_UNIX、文件身份时间粒度以及 WIM 工具可用性与 Linux 不同，跳过必须记原因。真实小 fixture 的 WIM/FAT32 集成测试会创建临时普通文件，不操作真实块设备；它不是可启动 Windows 镜像，不能替代 8 GiB 真载荷验收。

`.gitattributes` 固定 Linux 脚本、配置、systemd 和 Python 为 LF，Windows RNDIS 资产为 CRLF。要测试 `git archive` 发布包，不能只相信 Windows 工作区：脚本可执行位、shebang 与字节摘要必须在归档中保持。SHA256SUMS 当前 44 项包括共享 EDID；单独搬走 zero-kbd 会丢失 `../pi3-kvm/edid/two-lane.edid` 依赖。

## 2. 受管配置与服务位置

| 位置 | 作用 |
| --- | --- |
| `/usr/local/lib/zero-kbd/` | Zero Python 库、采集/执行器/面板 |
| `/usr/local/bin/kbdctl`, `mousectl`, `profilectl` | 本地固定 CLI |
| `/usr/local/sbin/zero-kvm-gadget` 等 | 特权受管入口，不能给模型任意 argv |
| `/etc/zero-kvm/config.json` | 三类介质路径、Windows介质类型、状态/切换标记路径 |
| `/srv/zero-kvm/images/` | root 管理的只读 ISO/IMG 与介质摘要清单 |
| `/usr/local/share/zero-kvm/two-lane.edid` | TC358743 受控 EDID |
| `/etc/systemd/system/zero-*.service` | 服务持久化定义 |
| `/run/zero-kbd.sock`, `/run/zero-mouse.sock` | 本地 HID socket |
| `/run/zero-kvm/profile.sock`, `status.json`, `switching` | Profile 接口/运行上下文/输入屏障 |
| `/run/zero-kvm-executor/executor.sock` | 受限计划执行接口 |
| `/var/lib/zero-kvm/executed.sqlite3` | 反重放/停止持久状态 |
| `/var/lib/zero-kvm-ssh/.ssh/authorized_keys` | 执行身份公钥，root 管理 |
| `/var/lib/zero-kvm-capture/.ssh/authorized_keys` | 采集身份公钥，root 管理 |
| `/var/lib/zero-kvm-capture/capture.lock` | 采集互斥锁 |

五个核心持久服务为 `zero-kvm-gadget`、`zero-kbd`、`zero-kvm-panel`、`zero-kvm-executor`、`zero-kvm-capture-ready`。鼠标/网络随 Profile 动态启停；不能用“所有服务都 active”作为健康标准。

默认启动 SAFE 来自 gadget unit 的 `ExecStartPre=... safe`。`enabled` 只证明已设置自启；需要实际重启后的服务/USB/截图记录才能声明自启验收。最近实际重启回归已记录在 [单 Zero 状态](../hardware/zero-single-endpoint-status.md)。

`remote-config.txt` 是保存的模板/参考，不应覆盖整份现场 config.txt。只在正确 `[all]` 下增量配置 `dtoverlay=dwc2,dr_mode=peripheral`、`dtoverlay=tc358743`；接 OLED 时保留现场 `dtparam=spi=on`。旧板型条件段不能机械照抄为本机生效配置。

## 3. 更换 IP、Zero 或控制端

1. 在维护窗口确认设备身份、物理拓扑、目标电脑与控制电脑独立，记录新 SSH 主机指纹。旧 `.134` 指纹只属于原设备。
2. 采集与执行分别生成/使用 Ed25519 密钥；只把公钥交给 Zero。模型/渠道账户拿不到执行私钥。
3. Zero 安装器当前参数为两个公钥文件：`EXECUTOR_ED25519_PUBLIC_KEY_FILE CAPTURE_ED25519_PUBLIC_KEY_FILE`。公钥需单行合法 Ed25519，脚本先验证，再安装 root 管理的 forced-command 授权。
4. 不关闭 StrictHostKeyChecking、不把旧 known_hosts 自动删除后盲信任；通过已核验来源确认新 fingerprint，再更新维护客户端/控制端连接信息。
5. 保留介质清单并按新设备真实容量检查空间；旧文件路径与本机权限不可假定相同。
6. 更改控制端连接配置后，先做只读状态/截图，再在明确窗口做无损按键闭环。当前暂停期间不做这些步骤。
7. 当前尚无完成的统一产品设备注册表；不得声称只改某个不存在的 `devices.json` 就完成换机。WSL2 后续要把 IP、fingerprint、两身份收敛为可信配置，禁止业务硬编码。

密码可以由维护者交互登录时使用，但不进入脚本、文档、命令历史示例或 Git。Agent 产品链路使用 forced-command 密钥，不沿用维护账号全权限。

## 4. Windows 只读安装盘构建

### 输入与格式

用户原 ISO 在 `F:\迅雷下载\Win11_25H2_Chinese_Simplified_x64_v2.iso`，本次实测：

```text
8543608832 bytes
SHA256 7408581e67bc455ebaafb9230e531abf45b1c8864a22114a1b03893f897102e4
```

这与已有 Zero 清单一致，不代表独立验证了微软官方发布摘要。原安装 WIM 为 7,578,937,450 字节，大于 FAT32 单文件 `4,294,967,295` 字节限制。

依赖是 `7z`、`wimlib-imagex`、`mkfs.fat`、`fsck.fat`、`mcopy`，驱动 ISO 另需 xorriso。开发机历史通过指定代理安装 p7zip-full/wimtools/mtools/xorriso，未升级 Zero；包版本和命令见 runbook。

### 构建入口

已有输出拒绝覆盖。复建时选新的输出文件与私有工作目录，不能直接重复下面已执行的路径：

```powershell
wsl -d Ubuntu --exec python3 /mnt/h/py/fix_master/work/zero-kbd/tools/build_windows_usb.py --iso /mnt/f/迅雷下载/Win11_25H2_Chinese_Simplified_x64_v2.iso --sha256 7408581e67bc455ebaafb9230e531abf45b1c8864a22114a1b03893f897102e4 --output /mnt/h/py/fix_master/artifacts/windows-uefi/windows-uefi.img --work-dir /mnt/h/py/fix_master/artifacts/windows-uefi/build-20260903
```

构建器拒绝块设备、非普通源文件、链接/路径越界、覆盖、输入输出冲突、工作区与输出跨文件系统；预先要求充足工作空间。它只写新普通文件，不挂载/格式化真实盘。

固定布局：512B 扇区，MBR 一个 `0xEF` 分区，从 LBA2048 开始，FAT32，4KiB 簇；首版只面向当前 x64 UEFI，不实现 Legacy BIOS 引导。保留微软 EFI/boot.wim 等文件，不修改 Secure Boot，不添加自动分区应答文件。

流水线：安全列表→完整解包/目录核验→boot/install WIM 全部索引标准应答文件检查→原 WIM verify→3800MiB 目标分卷→分卷完整性与全部元数据一致性→单文件上限→FAT32→fsck只读→全部文件回读→MBR/FAT32结构→源摘要复核→整盘SHA→硬链接无覆盖发布。

标准 `autounattend.xml`/`unattend.xml` 在 ISO 或 WIM 任一索引出现会停止。这个检查不是对任意改造 ISO 恶意脚本的完整安全审计。

### 正式产物

```text
本地 H:\py\fix_master\artifacts\windows-uefi\windows-uefi.img
远端 /srv/zero-kvm/images/windows-uefi.img
8589934592 bytes = 8 GiB
SHA256 d3b740eef954c0dc574d6f773e61ea11309096747c302a225c5a7b2e6f60c7aa
partition_start_lba=2048 / partition_sectors=16775168
```

三卷实际字节数 `3545050187`、`3967896490`、`25329480`；6 个 Windows 索引完整保留，文件树回读为 1066 文件/102 目录。分卷摘要、版本名称与 fsck 计数口径见 [runbook](../hardware/windows-uefi-usb-runbook.md)。构建结束的 `.img` 与工作目录 `disk.img` 是同一内容的硬链接，不修改其中任何一份。

正式进程启动于 WIM 内应答文件检查修复前；后来用新检查对真实载荷的 2 个 boot 索引和 6 个安装索引补验通过，不能把运行中的旧进程写成自动加载了新代码。原始 build-report、命令日志及补充 JSON 见 [证据索引](evidence-index.md)。

## 5. 上传、部署与回滚门槛

这是已经执行过的工作流，不是暂停时可立即重跑的脚本：

1. 确认指纹、SAFE、配置和完整介质清单；备份将被替换的小文件，不重复备份大 ISO。
2. 镜像逻辑上限 8.5GiB=`9126805504` 字节，部署后至少保留 1GiB=`1073741824` 字节。以逻辑长度而非稀疏文件占用计算。
3. 上传到同一镜像目录专用暂存文件；完整 SHA256、文件身份与结构全通过后再发布。不能在 Zero 额外复制第二份镜像。
4. 设置 `0444 root:root`，同文件系统无覆盖发布新文件名；保留原 Windows/Ubuntu/驱动 ISO。
5. 仅更新三个运行时文件、Windows配置类型/路径与清单新条目；保留其他配置和 `IOSchedulingClass=idle`。
6. Profile 重启后等待内部全量校验，不用独立 sha256sum 代替内部已校验缓存。确认所需服务、HID、UDC和介质参数后才进入主机窗口。

实际上传前 available=`10578821120`，8GiB 镜像最低空间门槛为 `8589934592+1073741824=9663676416` 字节，检查通过。SFTP 传输 `3674.418156` 秒；完整回读 SHA 与开发机相同。最后实际 available=`1988730880` 字节，不能再引用旧 9.9GiB 余量。

重要依赖问题：停止 Profile 服务会通过 `Requires=` 连带停止键盘、executor、panel；单独再启动 Profile 不会反向拉起所有消费者。必须核验并恢复所需服务。历史曾在确认前置服务 active 后，用一次 `--job-mode=ignore-dependencies` 启动 panel，避免旧 Wants 拉起无用鼠标；这只是当次处置，不是通用部署建议，不修改永久安全依赖。

### 保留的恢复点

| 备份目录 | 用途 |
| --- | --- |
| `/var/backups/zero-kvm-phase2-20260830-2d9e30c` | 旧键鼠/面板阶段 |
| `/var/backups/zero-kvm-sh1106-20260830-195827` | OLED 驱动迁移 |
| `/var/backups/zero-kvm-sh1106-20260830-200839-cleanup` | OLED 清理修复 |
| `/var/backups/zero-kvm-profile-20260830-202249` | 旧 Profile 阶段 |
| `/var/backups/zero-single-endpoint-20260902-164916` | 单端点部署 |
| `/var/backups/zero-mass-storage-a2e35c4`、`zero-media-policy-49a8871`（同一父目录） | 介质容量策略修复 |
| `/var/backups/zero-capture-io-priority-20260903.a8xkAt` | I/O 优先级 unit 修改前 |
| `/var/backups/zero-windows-uefi-20260903.hMklAw` | Windows部署前6个受管小文件 |

Windows回滚先协调退出介质使用，进入SAFE卸载存储，再恢复该备份代码/配置/清单。不要覆写被gadget持有的镜像，不删除原ISO/新镜像。恢复旧CD-ROM配置后，大Windows ISO依旧应被拒绝，不算回滚失败。具体旧/新文件摘要在runbook，不凭文件名选择错误备份。

## 6. 检查与故障定位顺序

以下为未来获准窗口的只读模板：

```sh
profilectl status
systemctl is-active zero-kvm-gadget zero-kbd zero-kvm-panel zero-kvm-executor zero-kvm-capture-ready
systemctl is-enabled zero-kvm-gadget zero-kbd zero-kvm-panel zero-kvm-executor zero-kvm-capture-ready
systemctl is-active zero-mouse zero-kvm-network
cat /sys/class/udc/3f980000.usb/state
cat /sys/class/udc/3f980000.usb/current_speed
vcgencmd get_throttled
df -B1 /srv/zero-kvm/images
```

UDC路径必须由新设备实际情况确认，这里是原设备路径。`systemctl is-active` 对按设计关闭的服务返回非零，不表示系统异常。读 LUN 参数比“no medium”启动中间日志更能证明最终挂载状态。

分层定位：

1. SSH认证/主机指纹 → 受限身份与命令 → 信号探测 → FFmpeg/介质完整性 → 模型 → 计划/授权 → HID → 动作后画面。
2. `no_signal` 不等于纯黑有效图；记录DV timings、TMDS/sync等现有证据。
3. `Provider authentication failed` 查实际服务环境是否加载密钥，不仅检查交互式shell。
4. MCP“响应无效”先区分包装器与后端，不能仅由措辞判定服务没起来。
5. 截图超时先查进程等待点和I/O竞争，不能一律增大超时、跳过完整校验。
6. HID `EAGAIN`、endpoint shutdown或configured但BIOS无启动项，要区分设备侧和主机侧证据；不能持续快速解绑重绑。

## 7. BIOS/安装环境测试纪律

在下一次明确测试窗口重新抓当前画面，不把历史坐标/焦点当成当前状态。当前主板暖重启用持续 Delete 可进入 BIOS；实际使用过有界75秒和45秒两段，不无限发送。进入 BIOS 后结束循环并释放全部按键。

F8 是这台 ASUS 固件的一次性启动菜单，不是所有机器通用键。确认选中 `UEFI OS (Linux File-Stor Gadget0618)` 后单独 Enter，不用 F10 改永久启动顺序。不要把导航和最终提交盲打包。

如果目标重启使Zero掉电，Zero会回SAFE，已挂载安装盘不再存在。必须协调稳定供电/启动顺序，不能改成开机常挂安装盘来掩盖问题；不能未经核验同时接两路5V电源。

最新媒体驱动提示仍待诊断；可在用户许可后考虑只读核对安装环境的磁盘/分区/安装源，但现在不执行。安装授权必须绑定备用盘，而不能复用“只到首屏”的旧授权。

## 8. 归档与Git操作

- GitLab远端是现有项目，保持普通推送，不强推、不改其他分支。
- 发布前同时扫描当前内容和尚未推送的历史；测试里的真实密码字符串也算凭据，不能因用途是断言就保留明文。
- 发现历史敏感内容时先暂停推送，备份并取得历史脱敏授权；只修改HEAD无法消除旧提交泄露。
- 不批量 `git add .`，不把用户已有未提交修改、`.superpowers/`临时浏览器状态、RAW流、ISO或IMG顺手带入。
- 原始日志复制归档前检查敏感信息并核对摘要；大产物仅记录路径、字节数、摘要和复现方法。
- 推送后用 `git ls-remote origin refs/heads/main` 与本地HEAD核对；仅本地commit不等于已同步。
