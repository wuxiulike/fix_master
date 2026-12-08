# Zero USB Profiles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让一代 Zero WH 在 SAFE、Windows ISO、Ubuntu ISO 和目标系统 USB 网络之间安全切换，并在任意失败或重启后回到 SAFE。

**Architecture:** 一个 root-only 本地管理器拥有 ConfigFS，旧键盘与鼠标服务只写固定 HID 节点。ISO 只从固定配置读取并以只读 CD-ROM 暴露；网络按目标系统选择 RNDIS 或 ECM，dnsmasq/nftables 只在网络配置激活时启用。

**Tech Stack:** Python 3、POSIX shell、Linux ConfigFS/libcomposite、Mass Storage Gadget、RNDIS/ECM、dnsmasq、nftables、systemd

---

## 文件结构

- Create: `work/zero-kbd/config/zero-kvm.json.example` — 固定 ISO 和网络参数。
- Create: `work/zero-kbd/src/profile.py` — 请求校验和状态生成号。
- Create: `work/zero-kbd/src/zero-kvm-gadget` — ConfigFS 构建器。
- Create: `work/zero-kbd/src/profile_service.py` — root-only socket 管理器。
- Create: `work/zero-kbd/src/profilectl` — 本地客户端。
- Create: `work/zero-kbd/config/zero-kvm.nft` — USB 网络隔离/NAT。
- Create: `work/zero-kbd/config/zero-kvm-dnsmasq.conf` — DHCP/DNS。
- Create: `work/zero-kbd/systemd/zero-kvm-gadget.service`
- Create: `work/zero-kbd/src/zero-kvm-network` — 网络建立、前台 dnsmasq 和确定性清理。
- Create: `work/zero-kbd/systemd/zero-kvm-network.service`
- Modify: `work/zero-kbd/systemd/zero-kbd.service`, `zero-mouse.service`, `zero-kvm-panel.service`。
- Modify: `work/zero-kbd/src/panel_service.py` — 紧急停止在释放 HID 后恢复 SAFE。
- Create: `work/zero-kbd/tests/test_profile.py`, `test_profile_assets.py`。

### Task 1: 配置和请求白名单

**Files:**
- Create: `work/zero-kbd/config/zero-kvm.json.example`
- Create: `work/zero-kbd/src/profile.py`
- Create: `work/zero-kbd/tests/test_profile.py`

- [ ] **Step 1: 写失败测试**

```python
from unittest import TestCase

from profile import parse_request


class ProfileRequestTests(TestCase):
    def test_profiles_are_allowlisted(self):
        self.assertEqual(parse_request({"profile": "safe"}), ("safe", None))
        self.assertEqual(parse_request({"profile": "windows_iso"}), ("windows_iso", None))
        self.assertEqual(parse_request({"profile": "ubuntu_iso"}), ("ubuntu_iso", None))
        self.assertEqual(parse_request({"profile": "os_link", "target": "windows"}), ("os_link", "windows"))
        self.assertEqual(parse_request({"profile": "os_link", "target": "linux"}), ("os_link", "linux"))

    def test_paths_and_unknown_fields_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "不允许的字段"):
            parse_request({"profile": "windows_iso", "path": "/tmp/a.iso"})

    def test_os_link_requires_target(self):
        with self.assertRaisesRegex(ValueError, "target"):
            parse_request({"profile": "os_link"})
```

- [ ] **Step 2: 运行并确认失败**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest work/zero-kbd/tests/test_profile.py -v
```

Expected: `profile` 模块尚不存在。

- [ ] **Step 3: 实现严格解析**

```python
from __future__ import annotations

from typing import Any


def parse_request(request: dict[str, Any]) -> tuple[str, str | None]:
    profile = request.get("profile")
    allowed = {"safe", "windows_iso", "ubuntu_iso", "os_link"}
    if profile not in allowed:
        raise ValueError(f"未知 profile: {profile!r}")
    fields = {"profile", "target"} if profile == "os_link" else {"profile"}
    extra = set(request) - fields
    if extra:
        raise ValueError(f"不允许的字段: {sorted(extra)}")
    target = request.get("target")
    if profile == "os_link" and target not in {"windows", "linux"}:
        raise ValueError("os_link 的 target 必须是 windows 或 linux")
    return profile, target
```

- [ ] **Step 4: 创建无秘密示例配置**

```json
{
  "windows_iso": "/srv/zero-kvm/images/windows.iso",
  "ubuntu_iso": "/srv/zero-kvm/images/ubuntu.iso",
  "sha256_file": "/srv/zero-kvm/images/SHA256SUMS",
  "status_file": "/run/zero-kvm/status.json",
  "usb_address": "10.55.0.1/24",
  "dhcp_start": "10.55.0.10",
  "dhcp_end": "10.55.0.50",
  "wifi_interface": "wlan0"
}
```

- [ ] **Step 5: 运行测试并提交**

Run: `python -m unittest work/zero-kbd/tests/test_profile.py -v`

Expected: 3 tests，`OK`。

```bash
git add work/zero-kbd/config/zero-kvm.json.example work/zero-kbd/src/profile.py work/zero-kbd/tests/test_profile.py
git commit -m "feat: define Zero USB profile contract"
```

### Task 2: 原子 ConfigFS 配置构建器

**Files:**
- Create: `work/zero-kbd/src/zero-kvm-gadget`
- Create: `work/zero-kbd/tests/test_profile_assets.py`

- [ ] **Step 1: 写脚本资产测试**

```python
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class ProfileAssetsTests(TestCase):
    def setUp(self):
        self.text = (ROOT / "src/zero-kvm-gadget").read_text(encoding="utf-8")

    def test_start_default_is_safe(self):
        self.assertIn('PROFILE="${1:-safe}"', self.text)
        self.assertIn("safe|windows_iso|ubuntu_iso|os_link_windows|os_link_linux", self.text)

    def test_mass_storage_is_read_only_cdrom(self):
        self.assertIn("functions/mass_storage.usb0/lun.0/ro", self.text)
        self.assertIn("functions/mass_storage.usb0/lun.0/cdrom", self.text)
        self.assertIn("printf '1'", self.text)

    def test_udc_is_unbound_before_cleanup(self):
        unbind = self.text.index('> "$GADGET/UDC"')
        remove = self.text.index('rm "$GADGET/configs/c.1/')
        self.assertLess(unbind, remove)

    def test_request_cannot_supply_iso_path(self):
        self.assertNotIn("$2", self.text)
        self.assertIn("/etc/zero-kvm/config.json", self.text)
```

- [ ] **Step 2: 运行并确认失败**

Run: `python -m unittest work/zero-kbd/tests/test_profile_assets.py -v`

Expected: `zero-kvm-gadget` 尚不存在。

- [ ] **Step 3: 实现固定状态机脚本**

脚本开头固定为：

```sh
#!/bin/sh
set -eu
GADGET=/sys/kernel/config/usb_gadget/zero_kvm
CONFIG=/etc/zero-kvm/config.json
PROFILE="${1:-safe}"
case "$PROFILE" in
  safe|windows_iso|ubuntu_iso|os_link_windows|os_link_linux) ;;
  *) echo "invalid profile" >&2; exit 2 ;;
esac
WINDOWS_ISO=$(python3 -c 'import json; print(json.load(open("/etc/zero-kvm/config.json"))["windows_iso"])')
UBUNTU_ISO=$(python3 -c 'import json; print(json.load(open("/etc/zero-kvm/config.json"))["ubuntu_iso"])')
```

实现顺序必须固定：

1. 向所有 HID 节点写零报告，允许 `ENODEV`，其他错误失败。
2. 若 UDC 已绑定，写空字符串并确认读取结果为空。
3. 删除 `configs/c.1` 下已知符号链接，遇到非符号链接失败。
4. 删除已知 function/config/string/Gadget 目录；若残留失败。
5. 创建 Gadget 描述符、字符串和 `c.1`。
6. 始终创建键盘、相对鼠标、绝对鼠标三个 HID 函数。
7. `windows_iso` 或 `ubuntu_iso` 时创建 `mass_storage.usb0`：

```sh
mkdir -p "$GADGET/functions/mass_storage.usb0"
printf '1' > "$GADGET/functions/mass_storage.usb0/lun.0/ro"
printf '1' > "$GADGET/functions/mass_storage.usb0/lun.0/cdrom"
printf '0' > "$GADGET/functions/mass_storage.usb0/lun.0/removable"
printf '%s' "$ISO" > "$GADGET/functions/mass_storage.usb0/lun.0/file"
ln -s "$GADGET/functions/mass_storage.usb0" "$GADGET/configs/c.1/mass_storage.usb0"
```

8. `os_link_windows` 创建 `rndis.usb0`，`os_link_linux` 创建 `ecm.usb0`；MAC 地址从 `/etc/machine-id` 的 SHA-256 前 10 个十六进制字符确定生成，首字节固定 `02`。
9. 找到唯一 UDC 后绑定；确认 `/dev/hidg0`、`hidg1`、`hidg2` 存在。
10. 任一步失败时 trap 调用 cleanup，再重新构建 `safe`；若 SAFE 也失败则保持 UDC 解绑并返回非零。

- [ ] **Step 4: 运行测试和 Shell 语法检查**

```bash
python -m unittest work/zero-kbd/tests/test_profile_assets.py -v
sh -n work/zero-kbd/src/zero-kvm-gadget
```

Expected: 测试 `OK`，`sh -n` 无输出。

- [ ] **Step 5: 提交**

```bash
git add work/zero-kbd/src/zero-kvm-gadget work/zero-kbd/tests/test_profile_assets.py
git commit -m "feat: build atomic Zero USB gadget profiles"
```

### Task 3: ISO 校验与 root-only 配置服务

**Files:**
- Create: `work/zero-kbd/src/profile_service.py`
- Create: `work/zero-kbd/src/profilectl`
- Create: `work/zero-kbd/systemd/zero-kvm-gadget.service`
- Modify: `work/zero-kbd/tests/test_profile.py`

- [ ] **Step 1: 写 ISO 哈希和状态版本测试**

```python
import hashlib
import tempfile
from pathlib import Path
from unittest import TestCase

from profile import verify_iso


class IsoTests(TestCase):
    def test_hash_must_match_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "windows.iso"
            image.write_bytes(b"iso")
            expected = hashlib.sha256(b"iso").hexdigest()
            self.assertEqual(verify_iso(image, {"windows.iso": expected}), expected)

    def test_missing_manifest_entry_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "windows.iso"
            image.write_bytes(b"iso")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verify_iso(image, {})
```

- [ ] **Step 2: 运行并确认失败**

Expected: `verify_iso` 尚不存在。

- [ ] **Step 3: 实现流式哈希**

```python
import hashlib
from pathlib import Path


def verify_iso(path: Path, manifest: dict[str, str]) -> str:
    expected = manifest.get(path.name)
    if expected is None:
        raise ValueError(f"ISO 缺少 SHA-256: {path.name}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    actual = digest.hexdigest()
    if actual != expected:
        raise ValueError(f"ISO SHA-256 不匹配: {path.name}")
    return actual
```

- [ ] **Step 4: 实现 profile 服务**

`profile_service.py` 仅监听 `/run/zero-kvm/profile.sock`，mode `0660`，group `zero-kvm-admin`。每个请求先用 `parse_request` 验证；ISO profile 先校验固定镜像哈希；随后调用固定 argv：

```python
argv = ["/usr/local/sbin/zero-kvm-gadget", resolved_profile]
result = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=20)
```

成功后以先写临时文件、`fsync`、`os.replace` 的方式更新 `/run/zero-kvm/status.json`：

```json
{"profile":"safe","target":null,"generation":1,"changed_at":"2026-08-29T00:00:00Z"}
```

失败时执行 `zero-kvm-gadget safe`，记录 `profile=safe` 和递增 generation，并向客户端返回原错误。`profilectl` 只提供 `safe`、`windows-iso`、`ubuntu-iso`、`os-link-windows`、`os-link-linux`、`status`。

- [ ] **Step 5: 创建 systemd 单元**

```ini
[Unit]
Description=Zero KVM USB profile manager
After=sys-kernel-config.mount systemd-modules-load.service
Before=zero-kbd.service zero-mouse.service zero-kvm-panel.service

[Service]
Type=simple
User=root
Group=root
RuntimeDirectory=zero-kvm
RuntimeDirectoryMode=0750
ExecStartPre=/usr/local/sbin/zero-kvm-gadget safe
ExecStart=/usr/bin/python3 /usr/local/lib/zero-kbd/profile_service.py
ExecStop=/usr/local/sbin/zero-kvm-gadget stop
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
```

修改键盘、鼠标和面板单元，使其 `Requires/After=zero-kvm-gadget.service`；移除对旧 `zero-kbd-gadget.service` 的依赖。旧单元在新服务实机通过前保留文件但不启用。

同时把 Phase 2 的面板紧急停止固定为：

```python
def emergency_stop(run) -> None:
    run(["/usr/local/sbin/kvm-release-all"], check=False)
    run(["/usr/local/bin/profilectl", "safe"], check=False)
```

- [ ] **Step 6: 测试并提交**

Run: `python -m unittest discover -s work/zero-kbd/tests -p "test_*.py" -v`

Expected: 全部测试 `OK`。

```bash
git add work/zero-kbd
git commit -m "feat: verify ISO images and manage USB profiles"
```

### Task 4: USB 网络、DHCP、NAT 和局域网隔离

**Files:**
- Create: `work/zero-kbd/config/zero-kvm-dnsmasq.conf`
- Create: `work/zero-kbd/config/zero-kvm.nft`
- Create: `work/zero-kbd/src/zero-kvm-network`
- Create: `work/zero-kbd/systemd/zero-kvm-network.service`
- Modify: `work/zero-kbd/src/profile_service.py`
- Modify: `work/zero-kbd/tests/test_profile_assets.py`

- [ ] **Step 1: 写网络资产测试**

```python
    def test_network_blocks_private_lan_destinations(self):
        text = (ROOT / "config/zero-kvm.nft").read_text(encoding="utf-8")
        self.assertIn("10.0.0.0/8", text)
        self.assertIn("172.16.0.0/12", text)
        self.assertIn("192.168.0.0/16", text)
        self.assertIn("masquerade", text)

    def test_dhcp_binds_only_usb_interface(self):
        text = (ROOT / "config/zero-kvm-dnsmasq.conf").read_text(encoding="utf-8")
        self.assertIn("interface=usb0", text)
        self.assertIn("bind-interfaces", text)

    def test_dnsmasq_stays_under_systemd(self):
        text = (ROOT / "src/zero-kvm-network").read_text(encoding="utf-8")
        self.assertIn("--keep-in-foreground", text)
        self.assertNotIn("--pid-file", text)
```

- [ ] **Step 2: 运行并确认失败**

Expected: 网络配置文件尚不存在。

- [ ] **Step 3: 创建 dnsmasq 配置**

```ini
interface=usb0
bind-interfaces
dhcp-range=10.55.0.10,10.55.0.50,255.255.255.0,12h
dhcp-option=3,10.55.0.1
dhcp-option=6,10.55.0.1
domain-needed
bogus-priv
```

- [ ] **Step 4: 创建 nftables 规则**

```nft
table inet zero_kvm {
  chain input {
    type filter hook input priority 0; policy accept;
    iifname "usb0" udp dport { 53, 67 } accept
    iifname "usb0" tcp dport 53 accept
    iifname "usb0" drop
  }
  chain forward {
    type filter hook forward priority 0; policy accept;
    ct state established,related accept
    iifname "usb0" ip daddr { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 } drop
    iifname "usb0" oifname "wlan0" accept
    iifname "usb0" drop
    oifname "usb0" drop
  }
  chain postrouting {
    type nat hook postrouting priority srcnat; policy accept;
    iifname "usb0" oifname "wlan0" masquerade
  }
}
```

- [ ] **Step 5: 创建前台网络进程并绑定 profile 生命周期**

`zero-kvm-network` 的 `up` 分支先配置地址、转发和 nftables，然后用 `exec` 让 dnsmasq 留在 systemd 前台；`down` 分支删除 nftables 表并清空 USB 地址：

```sh
#!/bin/sh
set -eu
case "${1:-}" in
  up)
    /usr/sbin/ip address replace 10.55.0.1/24 dev usb0
    /usr/sbin/ip link set usb0 up
    /usr/sbin/sysctl -w net.ipv4.ip_forward=1 >/dev/null
    /usr/sbin/nft delete table inet zero_kvm 2>/dev/null || true
    /usr/sbin/nft -f /etc/zero-kvm/zero-kvm.nft
    exec /usr/sbin/dnsmasq --keep-in-foreground --conf-file=/etc/zero-kvm/zero-kvm-dnsmasq.conf
    ;;
  down)
    /usr/sbin/nft delete table inet zero_kvm 2>/dev/null || true
    /usr/sbin/ip address flush dev usb0 2>/dev/null || true
    ;;
  *) echo 'usage: zero-kvm-network {up|down}' >&2; exit 2 ;;
esac
```

`zero-kvm-network.service` 只由 `profile_service.py` 在 `os_link` Gadget 构建成功后启动；进入其他 profile 前先停止它：

```ini
[Unit]
Description=Zero KVM USB network sharing
After=network-online.target zero-kvm-gadget.service

[Service]
Type=simple
ExecStart=/usr/local/sbin/zero-kvm-network up
ExecStop=/usr/local/sbin/zero-kvm-network down
Restart=on-failure
RestartSec=2
```

- [ ] **Step 6: 测试并提交**

```bash
python -m unittest discover -s work/zero-kbd/tests -p "test_*.py" -v
git add work/zero-kbd
git commit -m "feat: share Wi-Fi through isolated USB networking"
```

Expected: 测试 `OK`；配置中无任意接口名或命令输入。

### Task 5: ISO 准备、部署、回退和实机验收

**Files:**
- Create on Zero: `/srv/zero-kvm/images/windows.iso`, `ubuntu.iso`, `SHA256SUMS`
- Deploy: `/etc/zero-kvm/`, `/usr/local/sbin/zero-kvm-gadget`, systemd units
- Create: `docs/hardware/zero-usb-profiles-status.md`

- [ ] **Step 1: 只读识别用户上传的两个 ISO**

```bash
find /home/wuxiu /srv -maxdepth 3 -type f -iname '*.iso' -printf '%p\t%s bytes\n'
```

Expected: 人工根据完整路径、大小和 `isoinfo -d -i FILE` 的 Volume id 确认哪份是 Windows、哪份是 Ubuntu；未确认前不移动。

- [ ] **Step 2: 安装为固定只读文件并生成哈希**

在已确认源路径后用 `sudo install -m 0444` 分别复制为固定目标名；不要删除原上传文件。随后：

```bash
cd /srv/zero-kvm/images
sudo sha256sum windows.iso ubuntu.iso | sudo tee SHA256SUMS >/dev/null
sudo chmod 0444 windows.iso ubuntu.iso SHA256SUMS
sudo sha256sum -c SHA256SUMS
```

Expected: 两项均 `OK`。

- [ ] **Step 3: 保存旧服务状态并部署新服务**

```bash
systemctl is-enabled zero-kbd-gadget.service > /tmp/zero-kbd-gadget.enabled || true
systemctl is-active zero-kbd-gadget.service > /tmp/zero-kbd-gadget.active || true
sudo cp -a /etc/systemd/system/zero-kbd-gadget.service /etc/systemd/system/zero-kbd-gadget.service.backup-20260829
```

部署新文件后先执行 `sh -n`、全部测试和 `zero-kvm-gadget safe`，成功才 disable 旧 gadget unit 并 enable 新 units。

- [ ] **Step 4: 逐配置验收**

依次执行，每次等待目标电脑重新枚举并记录结果：

```bash
sudo profilectl safe
sudo profilectl windows-iso
sudo profilectl safe
sudo profilectl ubuntu-iso
sudo profilectl safe
sudo profilectl os-link-windows
sudo profilectl safe
sudo profilectl os-link-linux
sudo profilectl safe
```

Expected: 键鼠始终存在；两个 ISO 为只读 CD-ROM；Windows RNDIS 和 Ubuntu ECM 获取 `10.55.0.10-50` 地址并能访问互联网但不能访问 `192.168.0.0/16`。

- [ ] **Step 5: 验证故障自动 SAFE**

临时将测试配置中的 ISO 哈希改成错误值并请求 ISO profile，然后恢复配置。

Expected: 请求失败、当前状态为 SAFE、UDC 正常绑定、无残留 mass storage function。不要修改真实 ISO。

- [ ] **Step 6: 验证重启默认 SAFE**

```bash
sudo profilectl windows-iso
sudo systemctl reboot
```

SSH 恢复后 `profilectl status`。

Expected: `profile=safe`，目标电脑只枚举键盘和鼠标。

- [ ] **Step 7: 记录验收并提交**

```bash
git add docs/hardware/zero-usb-profiles-status.md
git commit -m "docs: record Zero USB profile acceptance"
```

回退：停止新 units，恢复旧 `zero-kbd-gadget.service` 备份并 enable/start；不删除 ISO，确保回退可恢复。
