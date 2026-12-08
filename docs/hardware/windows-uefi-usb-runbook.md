# Windows UEFI 只读 USB 安装盘操作记录

日期：2026-09-03（Asia/Hong_Kong）。项目：`H:\py\fix_master`。

## 状态与边界

用户已确认设计与实施。运行时及构建器已完成本地 TDD、独立复审；正式 8 GiB 镜像构建、开发机独立整盘 SHA256、Zero 完整读回 SHA256 及结构检查均通过。镜像和最小运行时已部署。**16:17 BIOS 已识别 USB/UEFI 启动项，16:19 已从该项启动到 Windows 11 安装程序，但正常安装首页尚未通过**：首次交互页面提示“安装驱动程序以显示硬件”“缺少计算机需要的媒体驱动程序”。未继续点击安装、修复、浏览驱动或分区。用户随后确认已看到安装程序，明确要求暂停测试，待准备另一块硬盘再继续。最后实测状态为 16:20 `WIN BOOT` / generation 8、只读磁盘与键盘；收到暂停要求后不再发送按键、重启、切换 USB 模式或继续诊断，只整理本地记录。不把引导成功记为安装介质已完全可用。

实现提交：`c9f6f7d`（显式 Windows disk 运行时）、`e4a73ad`（开发机构建器与回归测试）。

- 设备为用户确认的唯一 Raspberry Pi Zero WH 一代，地址 `192.168.1.134`；不依赖 Pi 3B。
- Agent 与镜像构建均在独立开发机；Zero 不增加转换工具或常驻服务。
- 保留 Windows、Ubuntu、网卡驱动原 ISO。新镜像最大 `9126805504` 字节，部署完成后至少保留 `1073741824` 字节可用空间。
- Windows 启动 Profile 仅键盘和一个只读磁盘，保持开机 SAFE，不启用鼠标或 USB 网络。
- 实机只允许一次性 UEFI 启动选择，到 Windows 安装首个交互页面停止；不执行安装、修复、分区或格式化，不保存 BIOS 配置。

设计：[Windows UEFI 只读 USB 安装盘设计](../superpowers/specs/2026-09-03-windows-uefi-usb-image-design.md)。实施清单：[计划](../superpowers/plans/2026-09-03-windows-uefi-usb-image.md)。

## 输入与开发机依赖

本地源 ISO：`F:\迅雷下载\Win11_25H2_Chinese_Simplified_x64_v2.iso`。

```text
bytes  = 8543608832
sha256 = 7408581e67bc455ebaafb9230e531abf45b1c8864a22114a1b03893f897102e4
```

以上来自本地 `Get-Item`、完整 `Get-FileHash -Algorithm SHA256`。摘要与 Zero 的原 `/srv/zero-kvm/images/SHA256SUMS` 匹配；直接使用本地源，不从 Zero 再下载。源文件只读访问，不原地修改。

WSL Ubuntu 为 22.04 Jammy。仅在开发机执行：

```powershell
wsl -d Ubuntu -u root --exec env http_proxy=http://192.168.1.11:7897 https_proxy=http://192.168.1.11:7897 apt-get -s install p7zip-full wimtools mtools xorriso
wsl -d Ubuntu -u root --exec env http_proxy=http://192.168.1.11:7897 https_proxy=http://192.168.1.11:7897 apt-get install -y --no-remove p7zip-full wimtools mtools xorriso
```

模拟输出为 `0 upgraded, 11 newly installed, 0 to remove and 159 not upgraded`；实际安装返回 0。使用已有有效包索引，未另跑计划中的 `apt-get update`；没有升级、删除包或执行 autoremove。安装发生在 WSL，不在 Zero。

工具包版本：p7zip-full `16.02+dfsg-8`、wimtools `1.13.5-1build1`、mtools `4.0.33-1+really4.0.32-1build1`、xorriso `1.5.4-2`。已有 dosfstools 可用，命令运行版本另保存在构建日志。

## 构建命令与产物

只有不存在的输出和工作目录才可使用；程序拒绝覆盖。以下命令已启动，成功与否必须查看退出码和最终校验报告：

```powershell
wsl -d Ubuntu --exec python3 /mnt/h/py/fix_master/work/zero-kbd/tools/build_windows_usb.py --iso /mnt/f/迅雷下载/Win11_25H2_Chinese_Simplified_x64_v2.iso --sha256 7408581e67bc455ebaafb9230e531abf45b1c8864a22114a1b03893f897102e4 --output /mnt/h/py/fix_master/artifacts/windows-uefi/windows-uefi.img --work-dir /mnt/h/py/fix_master/artifacts/windows-uefi/build-20260903
```

- 完整命令与工具输出：`H:\py\fix_master\artifacts\windows-uefi\build-20260903\commands.log`。
- 通过全部校验后生成报告：同目录 `build-report.json`，包含源及磁盘 SHA256、长度、WIM 全部索引的 XML 元数据、文件树逐文件大小/摘要。
- 最终镜像：`H:\py\fix_master\artifacts\windows-uefi\windows-uefi.img`。
- 失败保留工作目录用于诊断，不生成最终镜像；不要递归清理或重用旧输出路径。
- 最终文件用同文件系统硬链接无覆盖发布，指向工作目录中的只读 `disk.img`。不要修改任何一个硬链接指向的内容。
- 所有大型产物已由 `/artifacts/windows-uefi/` 定点忽略，不提交 Git。

流水线只操作新建普通文件：7z 安全列表检查与解包 → 原 WIM 完整性校验 → 3800 MiB 目标分卷 → 分卷全量校验及全部索引元数据比对 → 实际单文件大小检查 → FAT32 写入 → fsck 只读检查 → 文件树回读逐项摘要比对 → MBR/FAT32 结构与长度检查 → 再次确认源 ISO SHA256 → 全磁盘摘要 → 无覆盖发布。不会挂载或格式化真实块设备。

### 正式产物结果

构建进程返回 0，报告 `checks=passed`，最终文件 `IsReadOnly=True`。当前运行时 `media_policy.py boot_windows ... disk` 再检返回 0，stdout 为磁盘模式 `0`。

```text
image_bytes  = 8589934592 (8 GiB)
image_sha256 = d3b740eef954c0dc574d6f773e61ea11309096747c302a225c5a7b2e6f60c7aa
source_sha256 = 7408581e67bc455ebaafb9230e531abf45b1c8864a22114a1b03893f897102e4
partition_start_lba = 2048
partition_sectors = 16775168
bytes_per_sector = 512
bytes_per_cluster = 4096
```

分卷实际大小均小于 FAT32 上限：

| 文件 | 字节数 | SHA256 |
| --- | ---: | --- |
| sources/install.swm | 3545050187 | `e20c3ef89be8b92a974394cd37ce9da002fe203c3791d27069ecb283fff36798` |
| sources/install2.swm | 3967896490 | `054b30f5f35d05f6ee44347e87b6ad5023c81a2eee293e953b1df25e49d691b2` |
| sources/install3.swm | 25329480 | `8a8af8a20023eac45b346e603f002c5779ec9c8a677f6c846ffe91b04fe9691c` |

全部 6 个索引及 XML 元数据与原 WIM 一致：1 Windows 11 Home；2 Windows 11 Home Single Language；3 Windows 11 Education；4 Windows 11 Pro；5 Windows 11 Pro Education；6 Windows 11 Pro for Workstations。

FAT32 回读清单包含 1066 个文件、102 个目录，逐项与待写入清单一致。`fsck.fat 4.2` 只读检查返回 0，输出 `1169 files, 2075192/2092804 clusters`；该工具计数口径包含根项，与清单不直接等同。最终镜像仍需 Zero 上传后的全文件 SHA256 核对和目标机启动验收。

## 本地测试与复审

TDD 红阶段已实际运行：显式 disk 参数尚不存在、严格配置拒绝新字段、gadget 未传递字段、构建器尚未实现，均按预期失败。新增无预读测试先观察到真实 `BufferedReader`，改为 `buffering=0` 后通过。

```powershell
# Windows，cwd H:\py\fix_master\work\zero-kbd
$env:PYTHONPATH='src'
& C:\Python313\python.exe -m unittest discover -s tests
& C:\Python313\python.exe -m compileall -q src tools tests

# WSL
wsl -d Ubuntu --exec sh -c 'cd /mnt/h/py/fix_master/work/zero-kbd && PYTHONPATH=src python3 -m unittest discover -s tests && python3 -m compileall -q src tools tests && sh -n src/zero-kvm-gadget && sha256sum -c SHA256SUMS'
```

已获得的结果：

- 加入构建器前：Windows 307 项运行，9 项跳过，其余通过；WSL 307 项运行，1 项跳过，其余通过。
- 构建器定点：Windows 14 项运行，5 项平台/依赖跳过，其余通过；WSL 14 项全部通过，包括真实 7z/WIM/FAT32 工具回读测试。该测试镜像不是可启动操作系统。
- 修正缓冲后：Windows disk 模块 12 项运行，2 项平台跳过，其余通过；WSL 12 项全部通过。
- 最终 WSL 全量：325 项运行，全部通过，无跳过（7.758 秒）；Python 编译、shell 语法、44 项发布摘要通过。
- 最终 Windows 全量：325 项运行，18 项平台/依赖跳过，其余通过（38.556 秒）；Python 编译通过。

运行时独立复审：无新增 Critical/Important。唯一 Minor 为默认 Python 文件缓冲实际读取 `4096 + 4096` 字节，已修复并独立用 strace 验证为 `512 + 512` 字节，总计 1024 字节。清单已同步。

复审还记录到一个预存 Windows 偶发测试问题：SAFE 回退测试的文件身份 ctime 10 ms 分桶偶尔差 1；当前代码重复 50 次失败 1 次，内存加载 BASE `bd1b059` 重复 200 次失败 2 次，其余身份字段一致。不是新增 disk 回归，未为消除测试抖动而削弱 Linux 文件身份校验。

构建器独立复审已通过。复审发现的 WIM 内应答文件遗漏已通过 TDD 修复：分别把 `Unattend.xml` 放入 boot/install WIM 的第 3 个索引，先复现错误发布，再验证新检查拒绝发布。新增真实三卷与缺卷回归，后者实际移出第二卷，完整性检查失败且不发布；源 ISO 摘要保持不变。复审者独立运行构建器 17 项全部通过。

本次正式构建在这一修复之前已启动，运行的构建器 SHA256 为 `ee14dece41189440acb6652f361b7cd026b7df7b10ff18d802a6234bb51bbb17`。没有把旧进程当作已加载新检查：单独用当前构建器的同一 `validate_wim_listing` 对正式载荷补充校验，2 个 boot 索引及 6 个 install.swm 索引全部通过；日志已由独立复审者重放核对。当前构建器 SHA256 为 `3a5de7950d668248b4972868da69246219eaea9c3dfbf38a33ed984711ac2e56`。

补充证据：`H:\py\fix_master\artifacts\windows-uefi\build-20260903\wim-answer-check.json`、同目录 `wim-answer-check.log`。路径计数分别为 boot：26668、27265；install：178382、178383、180526、180525、180528、180530。该检查覆盖两个标准应答文件名，不宣称能审计任意改造介质中的自定义脚本或恶意程序；源摘要证明本地文件与既有清单一致，不代表独立验证过微软发布摘要。

## Zero 部署门槛与回退

以下为门槛清单，实际执行结果见末节，不可把清单本身当作完成记录。

1. 所有本地校验及独立复审通过后，再固定 SSH ED25519 指纹 `SHA256:<YOUR_PI_HOST_KEY_FINGERPRINT>` 检查当前 SAFE、服务、配置和可用空间。
2. 重新运行 `df -B1 /srv/zero-kvm/images`，要求 available 至少为镜像实际逻辑长度加 `1073741824`。13:39:37 的只读快照为 `10578821120` 字节；该快照不代替上传前检查。该次状态为 SAFE / generation 1，五核心服务 active，I/O 调度仍为 idle（数值 3）。
3. 本次唯一备份目录只备份受管代码、配置和摘要清单，不重复备份整份 ISO。
4. 同目录专用暂存文件上传后核对完整 SHA256 和空间，再无覆盖发布为新镜像，设置 `root:root`、`0444`。不能额外复制第二份镜像，也不能覆盖已有文件。
5. 保持 SAFE，部署最小运行时改动；配置仅将 `images.boot_windows` 指向新镜像并增加 `windows_media_type=disk`，摘要清单保留原 ISO 条目。保留 idle I/O 调度和所有授权/完整校验逻辑。
6. 重启必要 Profile 服务，完成后台全量校验才允许激活；记录 `ro=1`、`cdrom=0`、完整容量、单键盘、无鼠标/网络。设备侧挂载不等于目标机启动成功。
7. 目标机首屏测试需先告知；遇到 USB 掉电回 SAFE 或 BIOS 重枚举阻塞，停下协调接线，不改开机默认挂载。
8. 回退先 SAFE 卸载存储，再恢复本次备份的代码、配置和清单。原 ISO 与新镜像均保留，不删除；旧大 ISO 在旧配置下仍应安全拒绝。

上传、备份、部署与 configfs/服务结果见末节。待完成：目标重新枚举与 Windows 首个交互页面截图，以及用户协调下结束测试、恢复 SAFE。

### 上传阶段记录

- 13:55:34 重新检查：SAFE / generation 1；available `10578821120` 字节；原配置与原清单摘要仍匹配。
- 最低上传前空间为 `8589934592 + 1073741824 = 9663676416` 字节，检查通过；按快照减法，上传后余量为 `1988886528` 字节，仍须实际复测。
- 最终路径 `/srv/zero-kvm/images/windows-uefi.img` 检查不存在。
- 本次专用镜像暂存文件：`/srv/zero-kvm/images/.windows-uefi-20260903.Gipf6O`。上传前确认普通文件、非 symlink、0 字节、`0600 wuxiu:wuxiu`。
- 小文件暂存目录：`/home/wuxiu/zero-win-upload.uJ4iWy`，`0700 wuxiu:wuxiu`。只暂存三个运行时文件、新配置与新清单，不直接覆盖受管路径。
- 首次远端暂存命令完成上述检查和创建后，PowerShell 管道末尾 CRLF 造成额外 `sh: 15: \r: not found`，命令整体返回 127。已只读核实实际创建结果，不重复创建；后续 sudo 脚本入口增加 CR 去除。没有受管文件因该错误改变。
- 镜像使用 PuTTY SFTP、固定主机指纹上传到上述已有专用空文件；不启用压缩、不删除原 ISO。上传返回 0，客户端计时 `3674.418156` 秒；14:57:36 核验暂存长度为 `8589934592` 字节。
- 三个运行时文件、新配置和新清单已上传，SFTP 返回 0；远端 SHA256 与本地逐一一致。新配置 SHA256 为 `10294cfc9667b8f9ec08f94e710e62a681d687e876c1411057311627bd714b4d`，新清单为 `d61c728c2aa5e1d11913f2e3c971de925e0966100e519dac12faf7b071dc989a`，尚未替换生效文件。
- 14:03:38 镜像暂存长度 `865935360` 字节，SAFE / generation 1 未改变。过程中一次受限 HTTP 直传探测仅允许 `.134` 读取此镜像，16,777,216 字节耗时 8.630795 秒，curl 报 `1943878 bytes/s`；未据此更换传输通道。临时开发机服务 PID 3508 已停止，端口 17098 已无监听；未改防火墙或 Zero 网络配置。
- 本地旧配置/清单只读快照：`H:\py\fix_master\artifacts\windows-uefi\pre-deploy-20260903\`。它不是远端部署备份，远端受管文件仍须在替换前备份。

上传命令（密码不入文档）：

```powershell
& 'C:\Program Files\PuTTY\pscp.exe' -sftp -q -batch -noagent -hostkey 'ssh-ed25519 255 SHA256:<YOUR_PI_HOST_KEY_FINGERPRINT>' -pw $zeroPw 'H:\py\fix_master\artifacts\windows-uefi\windows-uefi.img' wuxiu@192.168.1.134:/srv/zero-kvm/images/.windows-uefi-20260903.Gipf6O
```

14:58:15 上传后检查：普通文件且不是符号链接；执行 `sync -f` 后 available 为 `1988833280` 字节，高于 `1073741824` 下限；SAFE / generation 1。随后以 `ionice -c 3 nice -n 10` 调用既有 `_verify_open_iso`，核对完整摘要及读取前后文件身份；校验完成前不发布镜像。

### 远端校验、发布与备份

14:58:15 至 15:04:28 的完整读回校验返回 0：SHA256 为 `d3b740eef954c0dc574d6f773e61ea11309096747c302a225c5a7b2e6f60c7aa`，文件身份为 `[45826,260102,8589934592,1788418652702285957,1788418652702285957]`。随后运行暂存版本 `media_policy.py boot_windows <镜像暂存路径> disk`，返回 0、stdout `0`。

15:06:26 发布前重新确认以上文件身份没有变化；设置 `0444 root:root` 后，通过同文件系统 `mv -T -n` 无覆盖发布 `/srv/zero-kvm/images/windows-uefi.img`，原镜像暂存路径已不存在。没有额外复制第二份镜像，没有删除原 ISO。发布后 available 为 `1988780032` 字节。

受管旧文件备份目录为 `/var/backups/zero-windows-uefi-20260903.hMklAw`，root 私有目录，使用 `cp -a` 保留文件属性。15:23 再次读取备份摘要一致：

| 备份文件 | SHA256 |
| --- | --- |
| SHA256SUMS | `326bfb0e2f83086b813c299a7b6c1a36faaf8a00bcccf22c5604e13b9885a4ac` |
| config.json | `a7f1c9d38f0f5154de90df36acf8cac304dd40b8547ec9600916af411c4bc891` |
| media_policy.py | `88c21a2bef4b1294519b3d719c04ae5230e6c2b57a5d40644ace12ffb13675d1` |
| profile_service.py | `1461a5ec723af839bde7f3aa54dad6f08df9ab7ca794fa54ff509dfc6629e2fc` |
| zero-kvm-gadget | `cf22f8e88603f53b7ff3e86b9b3bc1b00b63eacf04fb5f269cb51a776f350927` |
| zero-kvm-gadget.service | `254ab8d58595f3b4ce5fa89f951f17def3ad312e83263d6980c29c48aba240dc` |

### 最小部署与依赖恢复

15:07 先验证新配置、Python 编译和 shell 语法，再保持 SAFE 停止 Profile 服务，安装三个运行时文件、新配置与新清单。安装后编译、语法和受管文件摘要检查通过，再启动 Profile 服务。服务启动后第一次查询尚无 socket，1 秒后重试成功，状态为 SAFE / generation 1。主 PID 为 `10780`，`IOSchedulingClass=3`（idle），没有改 unit。

新配置只将 `images.boot_windows` 改为 `/srv/zero-kvm/images/windows-uefi.img` 并新增 `windows_media_type=disk`。Ubuntu、网卡驱动路径和其他字段不变；清单保留三个原 ISO 的摘要并增加新镜像。实际生效文件摘要：

| 受管路径 | SHA256 |
| --- | --- |
| /usr/local/lib/zero-kbd/media_policy.py | `873e351c9f82c6ead298802b9b835940923935d0485f0c935a382f2ed1799dc4` |
| /usr/local/lib/zero-kbd/profile_service.py | `95054e074748080d99edf7d2ab14054278c0fdbf9614b27a759ff37174be6c63` |
| /usr/local/sbin/zero-kvm-gadget | `3b395b900d24d205a9f9b1e156524fe00cac7cc9ba9c86d6e625774199604103` |
| /etc/zero-kvm/config.json | `10294cfc9667b8f9ec08f94e710e62a681d687e876c1411057311627bd714b4d` |
| /srv/zero-kvm/images/SHA256SUMS | `d61c728c2aa5e1d11913f2e3c971de925e0966100e519dac12faf7b071dc989a` |

权限：Python 库 `0644 root:root`、gadget `0755 root:root`、配置 `0640 root:zero-kvm-admin`、清单 `0444 root:root`。15:23 复核上述摘要及未改变的 unit 摘要全部一致。

部署健康检查发现 keyboard、panel、executor 为 inactive，检查 journal 和 unit 后确认：停止它们 `Requires=` 的 Profile 服务会连带停止依赖者，单独启动 Profile 不会反向拉起它们。不是实现启动崩溃。按以下顺序恢复：

```sh
systemctl is-active --quiet zero-kvm-gadget.service
systemctl start zero-kbd.service zero-kvm-executor.service
systemctl is-active --quiet zero-kbd.service zero-kvm-executor.service
systemctl --job-mode=ignore-dependencies start zero-kvm-panel.service
```

最后一条只在已验证 gadget/keyboard/executor active 后执行，避免旧 panel unit 的 `Wants=zero-mouse.service` 拉起本 Profile 不需要的鼠标服务。未修改任何 unit、授权或永久依赖策略。15:14:56 与 15:23:03 两次核实五核心服务全部 active/enabled，mouse/network 均 inactive。

停止顺序还出现既有 cleanup 警告：executor 已释放 HID、keyboard 已停后，gadget 再次释放找不到键盘 socket，随后继续 UDC reset 并成功重建。没有将该过程记为“全程无警告”。

### 磁盘激活与设备侧验收

独立 SHA 校验不能代替服务内部缓存。Profile 服务自 15:07:45 后重新完整校验；15:15 检查 `/proc/10780/fd` 已转到 Ubuntu ISO，表明 Windows 一轮读取结束。15:16:13 通过既有 `profilectl boot-windows` 的 `digest_for` 门槛成功激活，未绕过缓存或身份检查。

```text
profile=boot_windows
usb_profile=WIN BOOT
generation=2
iso_sha256=d3b740eef954c0dc574d6f773e61ea11309096747c302a225c5a7b2e6f60c7aa
UDC=3f980000.usb
state=configured
current_speed=high-speed
functions=hid.usb0 + mass_storage.usb0
lun.0: ro=1 cdrom=0 removable=0
lun.0.file=/srv/zero-kvm/images/windows-uefi.img
file_bytes=8589934592
file_mode=0444 root:root
zero-mouse=inactive
zero-kvm-network=inactive
```

以上来自 `profilectl status`、configfs 软链接及 LUN 文件读取、`stat`、`systemctl is-active` 与 UDC sysfs。内核日志显示 15:16:13 重新绑定、high-speed、新地址 17；本次检查窗口没有内核错误。初始化阶段的 `LUN: removable file: (no medium)` 是赋予 backing file 前的日志，实际最终文件与只读参数以上述 configfs 读取为准。

### 15:18–15:23 BIOS 首轮：热重枚举未显示存储启动项

捕获使用固定指纹及受限 `zero-kvm-capture` 身份；每张原始流的 JSON 首行与 PNG 分离后，核对字节数/SHA256，并实际打开图像确认内容。没有使用视觉模型的文字回复代替截图证据。

实际按键序列为：`F8` → 截图 → `ESC` → 截图 → `F7` → 截图 → `RIGHT` 两次 → 截图 → `DOWN` 十次 → 截图确认高亮 USB Configuration → `ENTER` → 截图 → `ESC` → `F7` → 最终截图。每次 `kbdctl press` 均返回 0 / `ok`；`ENTER` 只进入 USB 配置子页，没有选中任何启动盘或更改设置。没有按 F10、重启目标或执行安装器。

- F8 菜单仅列出 Ubuntu 与原有 SATA/NVMe 磁盘，没有 USB 启动项。
- USB Configuration 页显示 `3 Keyboards, 2 Mice, 1 Hub`，没有列出存储；这是目标机所有 USB 设备的页面统计，不表示 Zero 暴露了鼠标。Legacy USB Support 与 XHCI Hand-off 均为 Enabled，只读查看，没有改值。
- 回到 EZ Mode；没有保存 BIOS 设置，没有安装、修复、分区或格式化。
- 设备侧 USB configured 只证明枚举状态，不能证明主机固件已使用存储接口，也不能证明 UEFI 引导载荷已运行。热重枚举未刷新、存储识别或固件兼容仍需区分；尚未把其中一个判断为确定根因。

关键已查看证据（均为 1280×720；路径根为 `H:\py\fix_master\outputs\`）：

| 画面 / 文件 | 字节数 | SHA256 |
| --- | ---: | --- |
| 部署前 / zero-win-pre-deploy-20260903.png | 412079 | `5a8c97dc91da578a3d6106e441c01512c4c7df9f6eb4f0aba14dc12558a49943` |
| F8 菜单 / zero-win-f8-20260903.png | 255550 | `16fd54c9f9243fbe6ff66de896dac5e84ab943aadc3bfa443b083e58151b681a` |
| USB 设备页 / zero-win-usb-info-20260903.png | 344410 | `5faa6a26cb0e7fd207172289c9b714651099cc2e58f3406c22872f0a1c3428a0` |
| 最终 EZ Mode / zero-win-final-bios-20260903.png | 412199 | `fc6d9a42224960a0318981852ea4b5b24f900a9d3f75642fd0e63784a832b32e` |

15:23:03 最终快照：五核心服务 active/enabled，`WIN BOOT` / generation 2，USB configured/high-speed，mouse/network inactive，`throttled=0x0`，available `1988730880` 字节（高于 1 GiB 下限）。原 ISO、新镜像、备份均保留，未恢复旧代码，也尚未切回 SAFE；开机默认 SAFE 没有改变。

此阶段暂停点是持续供电与目标重新枚举。后续用户确认、暖重启结果见下节；开机默认 SAFE 没有改变，也没有增加双路供电。

### 暖重启与 Windows 安装程序实机结果

用户明确确认 Zero 只由目标电脑 USB 供电，并已实测目标暖重启时 USB 不掉电；随后批准重启、要求连续发送 Delete 进入 BIOS，并在看到 Windows“可能丢失尚未保存工作”的提示后再次确认继续。没有要求修改开机默认 SAFE、关机断电、登录账户或执行安装。

早期一次 `CTRL ALT DELETE` 返回 HID 写入重试耗尽，但目标确实重启，USB 端点曾中断后恢复。随后短时间发送 F8 没有截住启动菜单，目标进入原 Windows 登录页，不能把该次记录为进入 BIOS 成功。登录页电源菜单导航曾因焦点/时序未保持而返回密码页；用户确认没有同时操作。中间一次快速导航后出现“重置密码”链接，不能保证没有触发空密码提交；没有输入密码、没有成功登录，也没有点击重置密码。最终以带 UI 等待的已验证导航序列选中重启，Windows 的未保存工作警告出现后暂停，并取得用户明确确认。

16:11 的一段本地 PowerShell 单引号包装与远端 shell 单引号冲突，出现 `Out-File ... H:\dev\null` 等错误；其客户端退出码 0 不能代表重启已执行。只读核验当时无新的 USB 内核事件。改为 PowerShell 单引号 here-string 传递完整远端脚本；JavaScript 替换正文使用回调以保留 shell 的 `$$`，不能用 replacement string 把它缩成 `$`。连续两次捕获失败的实际载荷是 `no_signal`，不是 SSH 认证失败；单独发送不输入文字的 Shift 后，抓图恢复为 Windows 锁屏。这一干预支持待机/输出唤醒相关，但没有据此宣称已查明全部根因。

16:14:41–16:14:49 实际执行登录页重启与确认：

```sh
kbdctl combo CTRL ALT DELETE
sleep 2
kbdctl combo SHIFT TAB
sleep 1
kbdctl press ENTER
sleep 1
kbdctl press DOWN
sleep 0.3
kbdctl press DOWN
sleep 0.3
kbdctl press ENTER
sleep 1
kbdctl press ENTER
# 紧接着进入有时限的 DELETE 循环，不在重启与按键之间等待截图。
```

这次使用普通重启，不再走 Shift+重启；各调用返回 `ok`，实际截图显示“正在重新启动”。远端连续 Delete 循环每次使用 `timeout 2 kbdctl press DELETE`，两次之间等待 0.25 秒。第一段持续 75 秒（成功 87、失败 29），错误包含 HID 重试耗尽和端点 shutdown；结束时画面仍是 ASUS POST 的 `DEL or F2` 提示，因此继续第二段最多 45 秒（成功 71、失败 0）。第二段截图确认已进入 BIOS；发出停止请求时循环已自然结束，随后 `kbdctl release-all` 返回 `ok`。没有留下后台循环或按键按住状态。

暖重启前后 Zero 的 boot ID 都是 `ea735e81-f9d5-4243-941b-55f440016af4`，服务没有随目标重启；符合用户提供的持续供电信息。此次 16:12 基线已是 `WIN BOOT` / generation 8，变更时间字段为 `2026-09-03T07:36:20Z`；不是早先 15:23 的 generation 2。该变化来源未在本轮证据中确认，不能归因于本轮重启；16:12 至 16:20 的测试期间 generation 8、镜像路径和摘要保持一致。

16:17 BIOS EZ Mode 首次明确显示：

- USB：`Linux File-Stor Gadget0618 (8.5GB)`。BIOS 的十进制容量显示与实际 `8589934592` 字节采用不同口径。
- 新启动项：`UEFI OS (Linux File-Stor Gadget0618)`，另有不带 UEFI 的同名磁盘项。
- `F8` 后从首项向下四次，截图确认高亮 **UEFI OS**，没有选择裸磁盘/传统启动项。
- 16:18:47 仅执行一次 Enter 选择该 UEFI 项；没有按 F10 或修改、保存 BIOS 参数。

16:19:47 首次交互截图显示 **Windows 11 安装程序**，主标题为“安装驱动程序以显示硬件”，下方提示缺少媒体驱动程序、可能涉及 DVD/USB/硬盘驱动。列表为空，安装按钮灰色。本轮在这里停止，不进入命令提示符、不浏览/加载驱动、不选择目标分区、不执行安装或修复。该画面证明 UEFI/Windows 安装环境已运行，但不能据此判定安装源已被正确识别，也不能直接断言缺少 NVMe 驱动。

只读检查同时记录到以下内核事件，尚未证明它们是驱动提示的根因：

```text
16:15:56 configfs-gadget.zero_kvm gadget.0: error in submission: ep2out --> -11
16:15:59 configfs-gadget.zero_kvm gadget.0: error in submission: ep2out --> -11
16:19:23 configfs-gadget.zero_kvm gadget.0: error in submission: ep2out --> -11
# 各事件之后都有 high-speed / new address 2 重新枚举日志。
```

关键新增证据（根路径 `H:\py\fix_master\outputs\`，均已实际打开查看并复核载荷 SHA256）：

| 画面 / 文件 | 字节数 | SHA256 |
| --- | ---: | --- |
| 正在重启 / zero-win-delete-loop-frame1-20260903.png | 804084 | `27353d77c2baedbfbd2e6e40312ddffbaea7cea05d58465a9c78a1b07987e514` |
| BIOS 已识别 USB / zero-win-delete-loop-frame3-20260903.png | 423904 | `2c67da25cc9f3f181d961517ac58a668c9a0afba93ac21f1027ec844e9c8c037` |
| 选中 UEFI 项 / zero-win-uefi-selected-20260903.png | 266554 | `d710f3f950137c618aa89aa53659374c24b709946066f91aab0f6c1168f6cd90` |
| 安装程序媒体驱动提示 / zero-win-usb-boot-loading-20260903.png | 69681 | `761e4c7d81885c528ac03fcd06da2162bf456a7ed6810d7d1d47295b0d6cd7f4` |

16:20:54 最终只读快照：五核心服务全部 active/enabled；`WIN BOOT` / generation 8；`ro=1`、`cdrom=0`、`removable=0`；文件 `/srv/zero-kvm/images/windows-uefi.img` 为 `8589934592` 字节、`0444 root:root`；UDC configured/high-speed；mouse/network inactive；`throttled=0x0`；available `1988730880` 字节。没有修改本轮的镜像、运行时代码、服务或配置；原 ISO 与新镜像均保留。

**本轮结论：目标暖重启时 Zero 持续运行、连续 Delete 进入 BIOS、BIOS USB 存储识别、一次性 UEFI 启动、Windows 安装程序显示均有实机证据；正常安装首页与安装介质完整可用性仍未通过。** 用户已确认看到安装程序，并明确暂停硬件测试，等准备另一块硬盘后再继续；不要自行恢复诊断、重启或切换到 SAFE。后台按键循环已经结束，保持最后观察到的只读安装盘状态。本次没有实际安装、修复、格式化或选择目标分区。

恢复测试后再考虑只读确认安装环境能否枚举该 8 GiB 磁盘、分区和安装源，区分 USB 移交、分区挂载与控制器驱动问题；不凭通用媒体驱动提示直接下载驱动或改盘。实际装盘必须重新确认目标硬盘身份、数据保留要求和具体授权；退出安装环境、卸载介质与恢复 SAFE 也尚未执行。
