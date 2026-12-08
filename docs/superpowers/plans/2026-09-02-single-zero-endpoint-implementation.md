# Single Zero Endpoint Implementation Plan

> 历史实施方案中的型号以用户最终确认的 Zero WH 一代为准。最终代码/实测包含后续安全修正，不能仅照本计划代码块覆盖现场；当前状态见 [开发总览](../../development/README.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 Raspberry Pi Zero 2 W 改造成可独立验收的 KVM 端点，提供固化 HDMI 截图、最小 BIOS USB 启动 Profile、桌面键鼠、两阶段紧急网卡和受限 SSH。

**Architecture:** Zero 每次启动先进入键盘-only `SAFE`，Profile 管理器串行重建 ConfigFS，并按能力启停鼠标和网络服务。截图由独立只读 SSH 身份按需产生 PNG；动作由现有受限执行身份处理，两个身份都没有 Shell、SFTP 或任意路径权限。

**Tech Stack:** 系统 Python 3、POSIX shell、Linux ConfigFS/libcomposite、TC358743/V4L2、ffmpeg、systemd、OpenSSH forced command、unittest

**Scope Gate:** 本计划只交付并实机验收 Zero 端点。WSL2 控制中心、统一 Web/微信/飞书任务台和最终端到端迁移分别在后续计划中展开；只有本计划的截图协议与七个 Profile 通过实机门槛后才编写后续实现细节，避免把未验证的硬件假设扩散到上层。

---

## 文件结构

- Modify: `work/zero-kbd/src/profile.py` — 新 Profile 白名单。
- Modify: `work/zero-kbd/src/zero-kvm-gadget` — 按 Profile 创建最小 USB function 集合。
- Modify: `work/zero-kbd/src/profile_service.py` — 串行切换、能力服务生命周期和 SAFE 恢复。
- Modify: `work/zero-kbd/src/profilectl` — 固定 CLI 命令。
- Modify: `work/zero-kbd/src/kvm_executor.py` — 根据活动 Profile 拒绝不可用动作。
- Modify: `work/zero-kbd/src/panel_model.py` — 本地 Profile 菜单。
- Modify: `work/zero-kbd/src/panel_service.py` — 新 Profile 状态与本地动作。
- Create: `work/zero-kbd/src/zero_capture.py` — 固定 TC358743 状态与 PNG 截图。
- Create: `work/zero-kbd/src/kvm-capture-ssh` — 只读 forced-command 入口。
- Create: `work/zero-kbd/src/zero-kvm-capture-setup` — 有界等待采集节点并加载固定 EDID。
- Create: `work/zero-kbd/systemd/zero-kvm-capture-ready.service` — EDID 与采集就绪状态。
- Reuse: `work/pi3-kvm/edid/two-lane.edid` — 已验证的两 lane EDID 唯一仓库副本。
- Create: `work/zero-kbd/drivers/windows-rndis/zero-kvm-rndis.inf` — 实验 VID/PID 的 RNDIS INF。
- Create: `work/zero-kbd/drivers/windows-rndis/install.cmd` — Windows 离线安装入口。
- Create: `work/zero-kbd/src/build-driver-iso` — 固定内容驱动盘构建器。
- Modify: `work/zero-kbd/systemd/zero-kbd.service`
- Modify: `work/zero-kbd/systemd/zero-mouse.service`
- Modify: `work/zero-kbd/systemd/zero-kvm-executor.service`
- Modify: `work/zero-kbd/systemd/zero-kvm-gadget.service`
- Modify: `work/zero-kbd/install-secure-control.sh`
- Modify: `work/zero-kbd/config/zero-kvm.json.example`
- Modify: `work/zero-kbd/SHA256SUMS`
- Modify/Create tests under `work/zero-kbd/tests/`.

哈希纪律：每个 Task 只要修改或新增 `src/`、`config/`、`systemd/`、驱动资产或安装脚本，就在同一提交中用 `sha256sum` 计算真实值，并通过 `apply_patch` 更新 `work/zero-kbd/SHA256SUMS` 对应条目；测试文件和文档不进入该清单。每个提交前都从 `work/zero-kbd` 目录运行 `sha256sum -c SHA256SUMS`，不能提交失效清单。

### Task 1: 定义七个固定 Profile

**Files:**
- Modify: `work/zero-kbd/src/profile.py`
- Modify: `work/zero-kbd/src/profilectl`
- Modify: `work/zero-kbd/tests/test_profile.py`
- Modify: `work/zero-kbd/tests/test_profilectl.py`

- [ ] **Step 1: 写失败测试**

在 `test_profile.py` 用以下测试替换旧 `os_link` 契约：

```python
from unittest import TestCase

from profile import parse_request


class ProfileRequestTests(TestCase):
    def test_profiles_are_allowlisted(self):
        for profile in (
            "safe",
            "boot_windows",
            "boot_ubuntu",
            "runtime",
            "net_driver",
            "net_windows",
            "net_linux",
        ):
            self.assertEqual(parse_request({"profile": profile}), profile)

    def test_target_and_paths_are_rejected(self):
        for request in (
            {"profile": "net_windows", "target": "windows"},
            {"profile": "boot_windows", "path": "/tmp/windows.iso"},
        ):
            with self.assertRaisesRegex(ValueError, "不允许的字段"):
                parse_request(request)

    def test_unknown_profile_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "未知 profile"):
            parse_request({"profile": "os_link"})
```

在 `test_profilectl.py` 断言固定映射：

```python
def test_cli_commands_map_to_fixed_profiles(self):
    expected = {
        "safe": "safe",
        "boot-windows": "boot_windows",
        "boot-ubuntu": "boot_ubuntu",
        "runtime": "runtime",
        "net-driver": "net_driver",
        "net-windows": "net_windows",
        "net-linux": "net_linux",
    }
    for command, profile in expected.items():
        self.assertEqual(self.module["request_for"](command), {"profile": profile})
```

- [ ] **Step 2: 运行测试并确认失败**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest work/zero-kbd/tests/test_profile.py work/zero-kbd/tests/test_profilectl.py -v
```

Expected: FAIL，旧代码仍返回 `(profile, target)` 且不认识新名称。

- [ ] **Step 3: 实现最小请求解析**

`profile.py` 保持以下完整契约：

```python
from __future__ import annotations

from typing import Any


PROFILES = frozenset(
    {
        "safe",
        "boot_windows",
        "boot_ubuntu",
        "runtime",
        "net_driver",
        "net_windows",
        "net_linux",
    }
)


def parse_request(request: dict[str, Any]) -> str:
    profile = request.get("profile")
    if not isinstance(profile, str) or profile not in PROFILES:
        raise ValueError(f"未知 profile: {profile!r}")
    extra = set(request) - {"profile"}
    if extra:
        raise ValueError(f"不允许的字段: {sorted(extra)}")
    return profile
```

`profilectl` 的命令映射固定为：

```python
COMMANDS = {
    "safe": "safe",
    "boot-windows": "boot_windows",
    "boot-ubuntu": "boot_ubuntu",
    "runtime": "runtime",
    "net-driver": "net_driver",
    "net-windows": "net_windows",
    "net-linux": "net_linux",
}


def request_for(command: str) -> dict[str, str]:
    try:
        return {"profile": COMMANDS[command]}
    except KeyError as error:
        raise ValueError(f"未知命令: {command}") from error
```

保留现有 `load_manifest`、`verify_iso`、`next_generation`、`status` 只读分支和固定 Unix socket；只替换请求解析和命令映射，删除 `target` 参数处理。

- [ ] **Step 4: 运行测试并提交**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest work/zero-kbd/tests/test_profile.py work/zero-kbd/tests/test_profilectl.py -v
```

Expected: 全部 `OK`。

```bash
git add work/zero-kbd/src/profile.py work/zero-kbd/src/profilectl work/zero-kbd/tests/test_profile.py work/zero-kbd/tests/test_profilectl.py work/zero-kbd/SHA256SUMS
git commit -m "feat: define minimal Zero KVM profiles"
```

### Task 2: 按 Profile 构建最小 ConfigFS 组合

**Files:**
- Modify: `work/zero-kbd/src/zero-kvm-gadget`
- Modify: `work/zero-kbd/config/zero-kvm.json.example`
- Modify: `work/zero-kbd/tests/test_profile_assets.py`
- Modify: `work/zero-kbd/tests/test_gadget_assets.py`

- [ ] **Step 1: 写 function 矩阵失败测试**

```python
import json


def test_profiles_have_fixed_function_matrix(self):
    text = (ROOT / "src/zero-kvm-gadget").read_text(encoding="utf-8")
    for row in (
        'safe) HIDS="keyboard"',
        'boot_windows|boot_ubuntu) HIDS="keyboard"',
        'runtime) HIDS="keyboard relative absolute"',
        'net_driver|net_windows|net_linux) HIDS="keyboard relative"',
    ):
        self.assertIn(row, text)
    self.assertNotIn("create_hid_functions\n    create_mass_storage", text)

def test_bind_waits_only_for_expected_hid_nodes(self):
    text = (ROOT / "src/zero-kvm-gadget").read_text(encoding="utf-8")
    self.assertIn("for node in $EXPECTED_HID_NODES", text)
    self.assertNotIn('[ ! -c /dev/hidg0 ] || [ ! -c /dev/hidg1 ]', text)

def test_storage_source_is_fixed_by_profile(self):
    config = json.loads((ROOT / "config/zero-kvm.json.example").read_text())
    self.assertEqual(set(config["images"]), {"boot_windows", "boot_ubuntu", "net_driver"})
```

- [ ] **Step 2: 运行并确认失败**

Run: `python -m unittest work/zero-kbd/tests/test_profile_assets.py work/zero-kbd/tests/test_gadget_assets.py -v`

Expected: FAIL，当前脚本为所有 Profile 无条件创建三个 HID。

- [ ] **Step 3: 拆分 HID 创建函数**

保留现有三个已验证 report descriptor，把创建入口替换为以下精确结构：

```sh
select_hids() {
    case "$PROFILE" in
        safe) HIDS="keyboard" ;;
        boot_windows|boot_ubuntu) HIDS="keyboard" ;;
        runtime) HIDS="keyboard relative absolute" ;;
        net_driver|net_windows|net_linux) HIDS="keyboard relative" ;;
    esac
}

create_hid_functions() {
    EXPECTED_HID_NODES=""
    index=0
    for kind in $HIDS; do
        function="hid.usb$index"
        mkdir -p "$GADGET/functions/$function"
        case "$kind" in
            keyboard)
                printf '1' > "$GADGET/functions/$function/protocol"
                printf '1' > "$GADGET/functions/$function/subclass"
                printf '8' > "$GADGET/functions/$function/report_length"
                printf '\005\001\011\006\241\001\005\007\031\340\051\347\025\000\045\001\165\001\225\010\201\002\225\001\165\010\201\001\225\005\165\001\005\010\031\001\051\005\221\002\225\001\165\003\221\001\225\006\165\010\025\000\045\145\005\007\031\000\051\145\201\000\300' > "$GADGET/functions/$function/report_desc"
                ;;
            relative)
                printf '2' > "$GADGET/functions/$function/protocol"
                printf '1' > "$GADGET/functions/$function/subclass"
                printf '4' > "$GADGET/functions/$function/report_length"
                printf '\005\001\011\002\241\001\011\001\241\000\005\011\031\001\051\003\025\000\045\001\225\003\165\001\201\002\225\001\165\005\201\001\005\001\011\060\011\061\011\070\025\201\045\177\165\010\225\003\201\006\300\300' > "$GADGET/functions/$function/report_desc"
                ;;
            absolute)
                printf '0' > "$GADGET/functions/$function/protocol"
                printf '0' > "$GADGET/functions/$function/subclass"
                printf '6' > "$GADGET/functions/$function/report_length"
                printf '\005\001\011\002\241\001\011\001\241\000\005\011\031\001\051\003\025\000\045\001\225\003\165\001\201\002\225\001\165\005\201\001\005\001\011\060\011\061\026\000\000\046\377\177\165\020\225\002\201\002\011\070\025\201\045\177\165\010\225\001\201\006\300\300' > "$GADGET/functions/$function/report_desc"
                ;;
        esac
        ln -s "$GADGET/functions/$function" "$GADGET/configs/c.1/$function"
        EXPECTED_HID_NODES="$EXPECTED_HID_NODES /dev/hidg$index"
        index=$((index + 1))
    done
}
```

- [ ] **Step 4: 固定存储与网络映射**

```sh
configured_image() {
    python3 -c 'import json, sys; print(json.load(open("/etc/zero-kvm/config.json", encoding="utf-8"))["images"][sys.argv[1]])' "$PROFILE"
}

create_mass_storage() {
    case "$PROFILE" in
        boot_windows|boot_ubuntu|net_driver) IMAGE=$(configured_image) ;;
        *) return 0 ;;
    esac
    [ -f "$IMAGE" ] || { echo 'configured image is not a regular file' >&2; return 1; }
    mkdir -p "$GADGET/functions/mass_storage.usb0"
    printf '1' > "$GADGET/functions/mass_storage.usb0/lun.0/ro"
    printf '1' > "$GADGET/functions/mass_storage.usb0/lun.0/cdrom"
    printf '0' > "$GADGET/functions/mass_storage.usb0/lun.0/removable"
    printf '%s' "$IMAGE" > "$GADGET/functions/mass_storage.usb0/lun.0/file"
    ln -s "$GADGET/functions/mass_storage.usb0" "$GADGET/configs/c.1/mass_storage.usb0"
}

create_network_function() {
    FUNCTION=$1
    SUFFIX=$(machine_mac_suffix)
    mkdir -p "$GADGET/functions/$FUNCTION"
    printf '02:%s' "$SUFFIX" > "$GADGET/functions/$FUNCTION/dev_addr"
    printf '06:%s' "$SUFFIX" > "$GADGET/functions/$FUNCTION/host_addr"
    if [ "$FUNCTION" = rndis.usb0 ]; then
        printf 'RNDIS' > "$GADGET/functions/rndis.usb0/os_desc/interface.rndis/compatible_id"
        printf '5162001' > "$GADGET/functions/rndis.usb0/os_desc/interface.rndis/sub_compatible_id"
        printf '1' > "$GADGET/os_desc/use"
        printf '0xcd' > "$GADGET/os_desc/b_vendor_code"
        printf 'MSFT100' > "$GADGET/os_desc/qw_sign"
        ln -s "$GADGET/configs/c.1" "$GADGET/os_desc/c.1"
    fi
    ln -s "$GADGET/functions/$FUNCTION" "$GADGET/configs/c.1/$FUNCTION"
}

create_network() {
    case "$PROFILE" in
        net_windows) create_network_function rndis.usb0 ;;
        net_linux) create_network_function ecm.usb0 ;;
        *) return 0 ;;
    esac
}
```

链接网络 function 必须先于 HID，使 Windows RNDIS 保持 interface 0；不得引入调用者可控的 function 名称。

- [ ] **Step 5: 固定实验 PID、产品字符串和按需等待**

```sh
select_identity() {
    case "$PROFILE" in
        safe) PID=0x0104; REV=0x0200; PRODUCT="Zero KVM Safe" ;;
        boot_windows) PID=0x0105; REV=0x0201; PRODUCT="Zero KVM Windows Boot" ;;
        boot_ubuntu) PID=0x0106; REV=0x0202; PRODUCT="Zero KVM Ubuntu Boot" ;;
        runtime) PID=0x0107; REV=0x0203; PRODUCT="Zero KVM Runtime" ;;
        net_driver) PID=0x0108; REV=0x0204; PRODUCT="Zero KVM Net Driver" ;;
        net_windows) PID=0x0109; REV=0x0205; PRODUCT="Zero KVM Windows Net" ;;
        net_linux) PID=0x010a; REV=0x0206; PRODUCT="Zero KVM Linux Net" ;;
    esac
}

wait_hid_nodes() {
    for node in $EXPECTED_HID_NODES; do
        attempt=0
        while [ ! -c "$node" ]; do
            attempt=$((attempt + 1))
            [ "$attempt" -lt 50 ] || { echo "HID node did not appear: $node" >&2; return 1; }
            sleep 0.1
        done
    done
}
```

`build_profile` 的固定顺序为 `select_hids`、`select_identity`、基础 descriptor、`create_network`、`create_hid_functions`、`create_mass_storage`、`bind_udc`、`wait_hid_nodes`。`net_windows`/`net_linux` 使用复合设备 class `0xEF/0x02/0x01`，其他 Profile 使用 interface-level `0x00/0x00/0x00`。

开发阶段沿用现有 `0x1d6b` 仅用于实验；量产前必须取得合法 VID/PID 并重新生成 INF，不能把 Linux Foundation VID 作为产品标识。

- [ ] **Step 6: 更新配置并运行测试**

`zero-kvm.json.example` 的镜像部分固定为：

```json
{
  "images": {
    "boot_windows": "/srv/zero-kvm/images/windows.iso",
    "boot_ubuntu": "/srv/zero-kvm/images/ubuntu.iso",
    "net_driver": "/srv/zero-kvm/images/windows-rndis-driver.iso"
  },
  "sha256_file": "/srv/zero-kvm/images/SHA256SUMS",
  "status_file": "/run/zero-kvm/status.json",
  "switching_file": "/run/zero-kvm/switching"
}
```

Run:

```bash
sh -n work/zero-kbd/src/zero-kvm-gadget
python -m unittest work/zero-kbd/tests/test_profile_assets.py work/zero-kbd/tests/test_gadget_assets.py -v
```

Expected: Shell 检查无输出，测试全部 `OK`。

- [ ] **Step 7: 提交**

```bash
git add work/zero-kbd/src/zero-kvm-gadget work/zero-kbd/config/zero-kvm.json.example work/zero-kbd/tests/test_profile_assets.py work/zero-kbd/tests/test_gadget_assets.py work/zero-kbd/SHA256SUMS
git commit -m "feat: minimize Zero USB function profiles"
```

### Task 3: 串行切换并按 Profile 管理服务

**Files:**
- Modify: `work/zero-kbd/src/profile_service.py`
- Modify: `work/zero-kbd/src/mouse_service.py`
- Modify: `work/zero-kbd/systemd/zero-kvm-gadget.service`
- Modify: `work/zero-kbd/systemd/zero-mouse.service`
- Modify: `work/zero-kbd/systemd/zero-kvm-executor.service`
- Modify: `work/zero-kbd/tests/test_profile_service.py`
- Modify: `work/zero-kbd/tests/test_mouse_service.py`
- Modify: `work/zero-kbd/tests/test_profile_assets.py`

- [ ] **Step 1: 写失败测试**

先把 `setUp` 中的镜像和配置 fixture 改为新结构：

```python
        self.driver = root / "windows-rndis-driver.iso"
        self.driver.write_bytes(b"driver")
        self.manifest.write_text(
            f"{hashlib.sha256(b'windows').hexdigest()}  windows.iso\n"
            f"{hashlib.sha256(b'ubuntu').hexdigest()}  ubuntu.iso\n"
            f"{hashlib.sha256(b'driver').hexdigest()}  windows-rndis-driver.iso\n",
            encoding="ascii",
        )
        self.switching_path = root / "switching"
        self.config = {
            "images": {
                "boot_windows": str(self.windows),
                "boot_ubuntu": str(self.ubuntu),
                "net_driver": str(self.driver),
            },
            "sha256_file": str(self.manifest),
            "status_file": str(self.status_path),
            "switching_file": str(self.switching_path),
        }

def test_runtime_starts_mouse_after_gadget(self):
    self.manager().apply({"profile": "runtime"})
    self.assertEqual(
        [call[0] for call in self.calls],
        [
            ["/usr/bin/systemctl", "stop", "zero-kvm-network.service"],
            ["/usr/bin/systemctl", "stop", "zero-mouse.service"],
            ["/usr/local/sbin/zero-kvm-gadget", "runtime"],
            ["/usr/bin/systemctl", "start", "zero-mouse.service"],
        ],
    )

def test_network_starts_after_mouse_and_gadget(self):
    self.manager().apply({"profile": "net_windows"})
    commands = [call[0] for call in self.calls]
    self.assertEqual(commands[-2:], [
        ["/usr/bin/systemctl", "start", "zero-mouse.service"],
        ["/usr/bin/systemctl", "start", "zero-kvm-network.service"],
    ])

def test_failure_recovers_keyboard_only_safe(self):
    def fail_requested_profile(argv, **kwargs):
        self.calls.append((argv, kwargs))
        return subprocess.CompletedProcess(
            argv,
            1 if argv == ["/usr/local/sbin/zero-kvm-gadget", "boot_windows"] else 0,
            "",
            "bind" if argv == ["/usr/local/sbin/zero-kvm-gadget", "boot_windows"] else "",
        )

    manager = self.manager(fail_requested_profile)
    with self.assertRaises(ProfileSwitchError):
        manager.apply({"profile": "boot_windows"})
    self.assertEqual(manager.state["profile"], "safe")
    self.assertFalse(self.switching_path.exists())

def test_config_rejects_wrong_image_keys(self):
    invalid = dict(self.config)
    invalid["images"] = {"boot_windows": str(self.windows)}
    path = Path(self.temporary.name) / "config.json"
    path.write_text(json.dumps(invalid), encoding="utf-8")
    with self.assertRaisesRegex(ValueError, "镜像字段必须为"):
        load_config(path)

def test_relative_only_mouse_profile_skips_absolute_release(self):
    with patch.object(mouse_service, "_write_path") as write:
        write_target_reports("both", [bytes(4), bytes(6)], "/dev/hidg1", None)
    write.assert_called_once_with("/dev/hidg1", [bytes(4)], bytes(4))

def test_absolute_move_is_rejected_when_interface_is_absent(self):
    with self.assertRaisesRegex(RuntimeError, "绝对鼠标接口不可用"):
        write_target_reports("absolute", [bytes(6)], "/dev/hidg1", None)
```

同步改写现有 `test_config_requires_fixed_absolute_paths` 与 `test_config_rejects_relative_managed_path`，使它们使用上述嵌套 `images` 结构，并继续断言所有镜像、SHA 清单、状态和 switching marker 都必须是绝对路径。

- [ ] **Step 2: 运行并确认失败**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest work/zero-kbd/tests/test_profile_service.py -v
```

Expected: FAIL，旧服务只区分 `os_link`。

- [ ] **Step 3: 更新配置校验和 ISO 后台校验**

`load_config` 替换为嵌套镜像表的完整校验；不允许镜像键缺失、多出或使用相对路径：

```python
def load_config(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("配置必须是 JSON 对象")
    required = {"images", "sha256_file", "status_file", "switching_file"}
    if set(data) != required:
        raise ValueError(f"配置字段必须为: {sorted(required)}")
    images = data["images"]
    image_profiles = {"boot_windows", "boot_ubuntu", "net_driver"}
    if not isinstance(images, dict) or set(images) != image_profiles:
        raise ValueError(f"镜像字段必须为: {sorted(image_profiles)}")
    paths = {**images, **{name: data[name] for name in required - {"images"}}}
    for name, value in paths.items():
        if not isinstance(value, str) or not PurePosixPath(value).is_absolute():
            raise ValueError(f"配置字段 {name} 必须是绝对路径")
    return data
```

`IsoVerificationCache` 的唯一镜像来源改为：

```python
class IsoVerificationCache:
    PROFILES = ("boot_windows", "boot_ubuntu", "net_driver")

    def _image(self, profile: str) -> Path:
        return Path(str(self.config["images"][profile]))
```

在 `verify_all` 和 `digest_for` 中把两处 `Path(str(self.config[profile]))` 改成 `self._image(profile)`；其余“同一打开文件描述符校验、清单变化拒绝、文件 identity 变化拒绝”逻辑保持不变。

- [ ] **Step 4: 实现切换事务**

在 `ProfileManager` 中加入固定能力集合，并用 marker 保持进程内外可见的切换状态：

```python
MOUSE_PROFILES = frozenset({"runtime", "net_driver", "net_windows", "net_linux"})
NETWORK_PROFILES = frozenset({"net_windows", "net_linux"})
MOUSE_SERVICE = "zero-mouse.service"


def _initialize_switching_path(self) -> None:
    self.switching_path = Path(str(self.config["switching_file"]))
    try:
        self.switching_path.unlink()
    except FileNotFoundError:
        pass


def _set_switching(self, active: bool) -> None:
    if active:
        descriptor = os.open(self.switching_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o640)
        os.close(descriptor)
    else:
        try:
            self.switching_path.unlink()
        except FileNotFoundError:
            pass


def apply(self, request: dict[str, Any]) -> dict[str, Any]:
    profile = parse_request(request)
    iso_sha256 = None
    self._set_switching(True)
    try:
        if profile in {"boot_windows", "boot_ubuntu", "net_driver"}:
            if self.iso_verifier is None:
                raise ValueError("ISO 后台校验器未配置")
            iso_sha256 = self.iso_verifier.digest_for(profile)
        self._command([SYSTEMCTL_COMMAND, "stop", NETWORK_SERVICE], timeout=10)
        self._command([SYSTEMCTL_COMMAND, "stop", MOUSE_SERVICE], timeout=10)
        self._command([GADGET_COMMAND, profile], timeout=20)
        if profile in MOUSE_PROFILES:
            self._command([SYSTEMCTL_COMMAND, "start", MOUSE_SERVICE], timeout=10)
        if profile in NETWORK_PROFILES:
            self._command([SYSTEMCTL_COMMAND, "start", NETWORK_SERVICE], timeout=10)
        return self._write_state(profile, None, iso_sha256=iso_sha256)
    except (OSError, ValueError, RuntimeError) as error:
        self._recover_safe(error)
        raise ProfileSwitchError(str(error)) from error
    finally:
        self._set_switching(False)
```

在 `__init__` 完成 `self.config = config` 后调用 `_initialize_switching_path()`，清理同一 systemd 服务上次异常退出留下的 marker；systemd 不允许并行启动第二个 Profile 管理器。`_recover_safe` 固定停止网络和鼠标，再构建 `safe`；恢复失败记录 `unknown`。

`_load_status` 与 `_write_state` 的标签表必须完整替换为：

```python
labels = {
    "safe": "SAFE",
    "boot_windows": "WIN BOOT",
    "boot_ubuntu": "UBU BOOT",
    "runtime": "RUNTIME",
    "net_driver": "NET DRIVER",
    "net_windows": "NET WIN",
    "net_linux": "NET LINUX",
    "unknown": "UNKNOWN",
}
```

所有新状态的 `target` 固定为 `None`，并保留 generation、changed_at、last_error 和 recovery_error。

`mouse_service.write_target_reports`、`_release_on_shutdown` 和 `serve` 的 `absolute_path` 类型改为 `str | None`。`serve` 只强制检查 `relative_path`；若 `absolute_path` 不存在就转换为 `None`。`absolute` 写入在路径为 `None` 时抛出 `RuntimeError("绝对鼠标接口不可用")`；`both` 先释放相对鼠标，仅当绝对路径存在时才写第二个接口。不要在网络 Profile 中伪造 `/dev/hidg2`。

- [ ] **Step 5: 修正 systemd 依赖**

`zero-mouse.service` 移除 `[Install] WantedBy=multi-user.target`，只允许 Profile 管理器启动。`zero-kvm-executor.service` 改为：

```ini
[Unit]
Description=Zero constrained KVM executor
After=zero-kvm-gadget.service zero-kbd.service time-sync.target
Requires=zero-kvm-gadget.service zero-kbd.service
Wants=time-sync.target
```

`zero-kvm-gadget.service` 继续 `ExecStartPre=/usr/local/sbin/zero-kvm-gadget safe`，并在 `Before=` 中保留键盘、鼠标、面板和执行器。安装脚本执行 `systemctl disable zero-mouse.service`，不能让它在 `SAFE` 启动失败后被 systemd 无限重启。

- [ ] **Step 6: 运行相关 Zero 测试并提交**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest work/zero-kbd/tests/test_profile_service.py work/zero-kbd/tests/test_profile_assets.py work/zero-kbd/tests/test_gadget_assets.py work/zero-kbd/tests/test_mouse_service.py -v
```

Expected: 全部 `OK`。

```bash
git add work/zero-kbd/src/profile_service.py work/zero-kbd/src/mouse_service.py work/zero-kbd/systemd/zero-kvm-gadget.service work/zero-kbd/systemd/zero-mouse.service work/zero-kbd/systemd/zero-kvm-executor.service work/zero-kbd/tests/test_profile_service.py work/zero-kbd/tests/test_mouse_service.py work/zero-kbd/tests/test_profile_assets.py work/zero-kbd/SHA256SUMS
git commit -m "feat: manage Zero services by active profile"
```

### Task 4: 根据活动 Profile 限制动作

**Files:**
- Modify: `work/zero-kbd/src/kvm_executor.py`
- Modify: `work/zero-kbd/tests/test_kvm_executor.py`

- [ ] **Step 1: 写失败测试**

```python
def setUp(self):
    self.temporary = tempfile.TemporaryDirectory()

def tearDown(self):
    self.temporary.cleanup()

def test_mouse_is_rejected_in_safe_profile(self):
    executor, _runner, _marker = self.make_executor(profile="safe")
    with self.assertRaisesRegex(ExecutionError, "当前 USB Profile 不支持鼠标"):
        executor.validate_capabilities([{"kind": "mouse_click", "button": "left"}])

def test_absolute_mouse_is_rejected_outside_runtime(self):
    executor, _runner, _marker = self.make_executor(profile="net_windows")
    with self.assertRaisesRegex(ExecutionError, "绝对鼠标"):
        executor.validate_capabilities(
            [{"kind": "mouse_move", "mode": "absolute", "x": 10, "y": 10}]
        )

def test_actions_are_rejected_while_profile_switches(self):
    switching_path = Path(self.temporary.name) / "switching"
    switching_path.touch()
    executor, _runner, _marker = self.make_executor(switching_path=switching_path)
    with self.assertRaisesRegex(ExecutionError, "USB Profile 正在切换"):
        executor.validate_capabilities([{"kind": "press", "keys": ["F2"]}])

def test_profile_switch_must_be_its_own_plan(self):
    executor, _runner, _marker = self.make_executor()
    with self.assertRaisesRegex(ExecutionError, "Profile 切换必须单独执行"):
        executor.validate_capabilities([
            {"kind": "activate_runtime"},
            {"kind": "mouse_click", "button": "left"},
        ])
```

给现有 `make_executor` 增加 `profile: str = "runtime"` 和 `switching_path: Path | None = None` 参数，并在构造 `Executor` 时传入：

```python
profile_status=lambda: {"profile": profile},
switching_path=switching_path or Path(self.temporary.name) / "switching",
```

- [ ] **Step 2: 运行并确认失败**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest work/zero-kbd/tests/test_kvm_executor.py -v
```

Expected: FAIL，当前执行器不检查活动 Profile。

- [ ] **Step 3: 实现能力检查和新 Profile 命令**

```python
MOUSE_KINDS = frozenset({"mouse_move", "mouse_click", "mouse_scroll"})
RELATIVE_MOUSE_PROFILES = frozenset({"runtime", "net_driver", "net_windows", "net_linux"})
PROFILE_KINDS = frozenset(
    {
        "select_windows_iso",
        "select_ubuntu_iso",
        "activate_runtime",
        "select_network_driver",
        "activate_windows_network",
        "activate_linux_network",
        "activate_safe_keyboard",
    }
)


def validate_capabilities(self, actions: list[dict[str, object]]) -> None:
    if self.switching_path.exists():
        raise ExecutionError("USB Profile 正在切换")
    profile = self.profile_status().get("profile")
    if any(action.get("kind") in MOUSE_KINDS for action in actions):
        if profile not in RELATIVE_MOUSE_PROFILES:
            raise ExecutionError("当前 USB Profile 不支持鼠标")
    if any(
        action.get("kind") == "mouse_move" and action.get("mode") == "absolute"
        for action in actions
    ) and profile != "runtime":
        raise ExecutionError("当前 USB Profile 不支持绝对鼠标")
    if any(action.get("kind") in PROFILE_KINDS for action in actions) and len(actions) != 1:
        raise ExecutionError("Profile 切换必须单独执行")
```

给 `Executor.__init__` 追加以下两个可注入参数并保存为实例字段：

```python
profile_status: Callable[[], dict[str, object]] | None = None,
switching_path: Path = Path("/run/zero-kvm/switching"),

self.profile_status = profile_status or read_status
self.switching_path = switching_path
```

先用 `_command` 完成全部动作结构校验，再调用 `validate_capabilities(actions)`，之后才计算预算和领取 `plan_id`；这样无效动作不被 Profile 错误掩盖。Profile 切换动作必须是独立计划，控制端等切换响应和新 generation 后才能发下一个动作。`main()` 构造 `Executor` 时显式传入 `profile_status=status_reader`。

Profile 动作固定映射为：

```python
profiles = {
    "select_windows_iso": ["/usr/local/bin/profilectl", "boot-windows"],
    "select_ubuntu_iso": ["/usr/local/bin/profilectl", "boot-ubuntu"],
    "activate_runtime": ["/usr/local/bin/profilectl", "runtime"],
    "select_network_driver": ["/usr/local/bin/profilectl", "net-driver"],
    "activate_windows_network": ["/usr/local/bin/profilectl", "net-windows"],
    "activate_linux_network": ["/usr/local/bin/profilectl", "net-linux"],
    "activate_safe_keyboard": ["/usr/local/bin/profilectl", "safe"],
}
```

删除旧 `activate_network` 的 caller-supplied `target`。允许字段表同步加入七个固定动作名，且每个只允许 `kind`。

- [ ] **Step 4: 测试并提交**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest work/zero-kbd/tests/test_kvm_executor.py -v
```

Expected: 全部 `OK`。

```bash
git add work/zero-kbd/src/kvm_executor.py work/zero-kbd/tests/test_kvm_executor.py work/zero-kbd/SHA256SUMS
git commit -m "feat: gate KVM actions by USB profile"
```

### Task 5: 增加 Zero 按需截图和只读 SSH 协议

**Files:**
- Create: `work/zero-kbd/src/zero_capture.py`
- Create: `work/zero-kbd/src/kvm-capture-ssh`
- Create: `work/zero-kbd/tests/test_zero_capture.py`
- Create: `work/zero-kbd/tests/test_capture_ssh_assets.py`

- [ ] **Step 1: 写截图失败测试**

```python
import hashlib
import json
import struct
import subprocess
from unittest import TestCase
from unittest.mock import Mock

from zero_capture import CaptureError, CaptureService


PNG = (
    b"\x89PNG\r\n\x1a\n"
    + b"\x00\x00\x00\rIHDR"
    + struct.pack(">II", 1280, 720)
    + b"\x08\x02\x00\x00\x00"
)


class CaptureServiceTests(TestCase):
    def test_no_signal_is_structured(self):
        run = Mock(return_value=subprocess.CompletedProcess([], 1, "", "Link has been severed"))
        self.assertEqual(
            CaptureService(run).status(),
            {"ok": True, "signal": False, "error": "no_signal"},
        )

    def test_still_returns_metadata_and_png(self):
        run = Mock(side_effect=[
            subprocess.CompletedProcess([], 0, "DV timings: 1280x720p60", ""),
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, PNG, b""),
        ])
        metadata, payload = CaptureService(run).still()
        self.assertEqual(payload, PNG)
        self.assertEqual(metadata["bytes"], len(PNG))
        self.assertEqual((metadata["width"], metadata["height"]), (1280, 720))
        self.assertEqual(metadata["sha256"], hashlib.sha256(PNG).hexdigest())

    def test_invalid_png_is_rejected(self):
        run = Mock(side_effect=[
            subprocess.CompletedProcess([], 0, "locked", ""),
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, b"not-png", b""),
        ])
        with self.assertRaisesRegex(CaptureError, "PNG"):
            CaptureService(run).still()
```

- [ ] **Step 2: 运行并确认失败**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest work/zero-kbd/tests/test_zero_capture.py -v
```

Expected: FAIL，`zero_capture` 尚不存在。

- [ ] **Step 3: 实现固定截图服务**

```python
from __future__ import annotations

import hashlib
import json
import struct
import subprocess
import sys
import time
from collections.abc import Callable


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_PNG_BYTES = 8 * 1024 * 1024


class CaptureError(RuntimeError):
    pass


class CaptureService:
    def __init__(self, run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> None:
        self.run = run

    def status(self) -> dict[str, object]:
        result = self.run(
            ["/usr/bin/v4l2-ctl", "-d", "/dev/v4l-subdev0", "--query-dv-timings"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        if result.returncode != 0:
            return {"ok": True, "signal": False, "error": "no_signal"}
        return {"ok": True, "signal": True, "timings": result.stdout.strip()[:1024]}

    def still(self) -> tuple[dict[str, object], bytes]:
        status = self.status()
        if not status["signal"]:
            raise CaptureError("no_signal")
        prepared = self.run(
            [
                "/usr/bin/v4l2-ctl", "-d", "/dev/video0",
                "--set-dv-bt-timings", "query",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        if prepared.returncode != 0:
            raise CaptureError(prepared.stderr.strip() or "设置 DV timings 失败")
        result = self.run(
            [
                "/usr/bin/ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "video4linux2", "-input_format", "uyvy422",
                "-video_size", "1280x720", "-i", "/dev/video0",
                "-vf", "select=gte(n\\,30)",
                "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1",
            ],
            capture_output=True,
            check=False,
            timeout=10,
        )
        payload = bytes(result.stdout)
        if result.returncode != 0:
            raise CaptureError(bytes(result.stderr).decode("utf-8", "replace")[:1024])
        if (
            len(payload) < 24
            or not payload.startswith(PNG_MAGIC)
            or payload[12:16] != b"IHDR"
            or len(payload) > MAX_PNG_BYTES
        ):
            raise CaptureError("截图不是有效的受限 PNG")
        width, height = struct.unpack(">II", payload[16:24])
        if not (320 <= width <= 4096 and 200 <= height <= 2160):
            raise CaptureError("截图分辨率超出允许范围")
        metadata = {
            "ok": True,
            "signal": True,
            "width": width,
            "height": height,
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "captured_at_ns": time.time_ns(),
        }
        return metadata, payload


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in {"status", "still"}:
        raise SystemExit("usage: zero_capture.py {status|still}")
    service = CaptureService()
    try:
        if sys.argv[1] == "status":
            print(json.dumps(service.status(), separators=(",", ":")), flush=True)
            return
        metadata, payload = service.still()
        sys.stdout.buffer.write(json.dumps(metadata, separators=(",", ":")).encode() + b"\n")
        sys.stdout.buffer.write(payload)
        sys.stdout.buffer.flush()
    except CaptureError as error:
        detail = str(error)
        code = "no_signal" if detail == "no_signal" else "capture_error"
        print(
            json.dumps({"ok": False, "error": code, "detail": detail}, separators=(",", ":")),
            flush=True,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 实现 forced-command 包装器**

```sh
#!/bin/sh
set -eu
case "${SSH_ORIGINAL_COMMAND-}" in
    "kvm-capture status") action=status ;;
    "kvm-capture still") action=still ;;
    *) echo 'command not allowed' >&2; exit 2 ;;
esac

set +e
/usr/bin/flock -n -E 75 /var/lib/zero-kvm-capture/capture.lock \
    /usr/bin/python3 /usr/local/lib/zero-kbd/zero_capture.py "$action"
status=$?
set -e
if [ "$status" -eq 75 ]; then
    echo '{"ok":false,"error":"capture_error","detail":"capture_busy"}'
    exit 1
fi
exit "$status"
```

资产测试必须断言只有这两个完整命令、固定 `flock` 路径、`capture_busy` 结构化错误，并且没有 `sh -c`、`eval`、SFTP、调用者路径或参数拼接。

- [ ] **Step 5: 测试并提交**

Run:

```bash
python -m unittest work/zero-kbd/tests/test_zero_capture.py work/zero-kbd/tests/test_capture_ssh_assets.py -v
sh -n work/zero-kbd/src/kvm-capture-ssh
```

Expected: 全部 `OK`，Shell 检查无输出。

```bash
git add work/zero-kbd/src/zero_capture.py work/zero-kbd/src/kvm-capture-ssh work/zero-kbd/tests/test_zero_capture.py work/zero-kbd/tests/test_capture_ssh_assets.py work/zero-kbd/SHA256SUMS
git commit -m "feat: expose bounded Zero HDMI still capture"
```

### Task 6: 固化 TC358743、EDID 和采集权限

**Files:**
- Create: `work/zero-kbd/src/zero-kvm-capture-setup`
- Create: `work/zero-kbd/systemd/zero-kvm-capture-ready.service`
- Reuse: `work/pi3-kvm/edid/two-lane.edid`
- Modify: `work/zero-kbd/install-secure-control.sh`
- Modify: `work/zero-kbd/remote-config.txt`
- Modify: `work/zero-kbd/SHA256SUMS`
- Modify: `work/zero-kbd/tests/test_capture_ssh_assets.py`
- Modify: `work/zero-kbd/tests/test_kvm_ssh_assets.py`

- [ ] **Step 1: 写部署资产失败测试**

```python
def test_capture_ready_loads_only_fixed_edid(self):
    text = (ROOT / "systemd/zero-kvm-capture-ready.service").read_text(encoding="utf-8")
    self.assertIn("ExecStart=/usr/local/sbin/zero-kvm-capture-setup", text)
    self.assertIn("RemainAfterExit=yes", text)

    setup = (ROOT / "src/zero-kvm-capture-setup").read_text(encoding="utf-8")
    self.assertIn("--clear-edid 0", setup)
    self.assertIn("--set-edid pad=0,file=/usr/local/share/zero-kvm/two-lane.edid", setup)
    self.assertIn('[ "$attempt" -lt 100 ]', setup)

def test_installer_creates_separate_capture_identity(self):
    text = (ROOT / "install-secure-control.sh").read_text(encoding="utf-8")
    self.assertIn("zero-kvm-capture", text)
    self.assertIn('command="/usr/local/sbin/kvm-capture-ssh"', text)
    self.assertIn("systemctl enable zero-kvm-capture-ready.service", text)
```

- [ ] **Step 2: 运行并确认失败**

Run: `python -m unittest work/zero-kbd/tests/test_capture_ssh_assets.py work/zero-kbd/tests/test_kvm_ssh_assets.py -v`

Expected: FAIL，采集部署资产尚不存在。

- [ ] **Step 3: 创建 systemd oneshot**

先创建只接受固定设备与固定 EDID 的有界启动脚本：

```sh
#!/bin/sh
set -eu

attempt=0
while [ ! -c /dev/v4l-subdev0 ] || [ ! -c /dev/video0 ]; do
    attempt=$((attempt + 1))
    [ "$attempt" -lt 100 ] || { echo 'TC358743 device nodes did not appear' >&2; exit 1; }
    sleep 0.1
done

/usr/bin/v4l2-ctl -d /dev/v4l-subdev0 --clear-edid 0
/usr/bin/v4l2-ctl -d /dev/v4l-subdev0 \
    --set-edid pad=0,file=/usr/local/share/zero-kvm/two-lane.edid
```

再创建 unit：

```ini
[Unit]
Description=Zero TC358743 capture readiness
After=systemd-modules-load.service local-fs.target
StartLimitIntervalSec=30
StartLimitBurst=2

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/zero-kvm-capture-setup
RemainAfterExit=yes
Restart=on-failure
RestartSec=2
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
DevicePolicy=closed
DeviceAllow=/dev/v4l-subdev0 rw

[Install]
WantedBy=multi-user.target
```

仓库只保留一个已实机验证的 EDID：`work/pi3-kvm/edid/two-lane.edid`，已核验 SHA-256 为 `b172661a1618bfeb0425347de2f8a407b15d97d27e45c2a1f6579d3e3247086e`。在 `work/zero-kbd/SHA256SUMS` 中加入该相对路径和固定哈希，安装器从该文件安装到 `/usr/local/share/zero-kvm/two-lane.edid`，不再复制第二份仓库资产。

- [ ] **Step 4: 扩展安全安装器**

安装器改为接收两个公钥文件，顺序固定为执行公钥、采集公钥：

```sh
if [ "$#" -ne 2 ]; then
    echo "usage: $0 EXECUTOR_ED25519_PUBLIC_KEY_FILE CAPTURE_ED25519_PUBLIC_KEY_FILE" >&2
    exit 2
fi

read_key() {
    key_file=$1
    [ -f "$key_file" ] || { echo 'public key file not found' >&2; exit 2; }
    awk 'NF >= 2 && $1 == "ssh-ed25519" { print $1 " " $2; exit }' "$key_file"
}

executor_key=$(read_key "$1")
capture_key=$(read_key "$2")
[ -n "$executor_key" ] && [ -n "$capture_key" ] || {
    echo 'each public key file must contain one ssh-ed25519 key' >&2
    exit 2
}
```

创建 `zero-kvm-capture` 系统用户，home 为 `/var/lib/zero-kvm-capture`，shell 为 `/usr/local/sbin/kvm-capture-ssh`，主组为 `zero-kvm-remote`，附加组为 `video`。安装 `zero_capture.py`、两个 forced command、`zero-kvm-capture-setup`、unit 和 EDID 后，直接原子写入两个用户各自的 `authorized_keys`：

```sh
printf 'restrict,command="/usr/local/sbin/kvmctl-ssh" %s controller-kvm-executor\n' \
    "$executor_key" > /var/lib/zero-kvm-ssh/.ssh/authorized_keys.new
install -o zero-kvm -g zero-kvm-remote -m 0600 \
    /var/lib/zero-kvm-ssh/.ssh/authorized_keys.new \
    /var/lib/zero-kvm-ssh/.ssh/authorized_keys
rm /var/lib/zero-kvm-ssh/.ssh/authorized_keys.new

printf 'restrict,command="/usr/local/sbin/kvm-capture-ssh" %s controller-kvm-capture\n' \
    "$capture_key" > /var/lib/zero-kvm-capture/.ssh/authorized_keys.new
install -o zero-kvm-capture -g zero-kvm-remote -m 0600 \
    /var/lib/zero-kvm-capture/.ssh/authorized_keys.new \
    /var/lib/zero-kvm-capture/.ssh/authorized_keys
rm /var/lib/zero-kvm-capture/.ssh/authorized_keys.new
install -o zero-kvm-capture -g zero-kvm-remote -m 0640 /dev/null \
    /var/lib/zero-kvm-capture/capture.lock
```

安装过程不得把公钥文本、私钥、密码或当前 IP 写入仓库，也不再把 authorized key 打印到终端。启用 `zero-kvm-capture-ready.service`。`remote-config.txt` 在 `[all]` 下增加且只增加 `dtoverlay=tc358743`；保留 `dtoverlay=dwc2,dr_mode=peripheral`。

- [ ] **Step 5: 运行测试、校验哈希并提交**

Run:

```bash
cd work/zero-kbd
sha256sum -c SHA256SUMS
cd ../..
python -m unittest work/zero-kbd/tests/test_capture_ssh_assets.py work/zero-kbd/tests/test_kvm_ssh_assets.py -v
sh -n work/zero-kbd/src/zero-kvm-capture-setup
sh -n work/zero-kbd/install-secure-control.sh
```

Expected: 全部哈希 `OK`，测试 `OK`，Shell 检查无输出。

```bash
git add work/zero-kbd/src/zero-kvm-capture-setup work/zero-kbd/systemd/zero-kvm-capture-ready.service work/zero-kbd/install-secure-control.sh work/zero-kbd/remote-config.txt work/zero-kbd/tests/test_capture_ssh_assets.py work/zero-kbd/tests/test_kvm_ssh_assets.py work/zero-kbd/SHA256SUMS
git commit -m "feat: persist Zero TC358743 capture setup"
```

### Task 7: 构建 Windows RNDIS 救援驱动盘

**Files:**
- Create: `work/zero-kbd/drivers/windows-rndis/zero-kvm-rndis.inf`
- Create: `work/zero-kbd/drivers/windows-rndis/install.cmd`
- Create: `work/zero-kbd/drivers/windows-rndis/README.txt`
- Create: `work/zero-kbd/src/build-driver-iso`
- Create: `work/zero-kbd/tests/test_driver_assets.py`

- [ ] **Step 1: 写驱动资产失败测试**

```python
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class DriverAssetsTests(TestCase):
    def test_inf_matches_lab_network_profile(self):
        text = (ROOT / "drivers/windows-rndis/zero-kvm-rndis.inf").read_text(encoding="ascii")
        self.assertIn("USB\\VID_1D6B&PID_0109&MI_00", text)
        self.assertIn("include=netrndis.inf", text.lower())
        self.assertIn("needs=usbrndis6.ndi", text.lower())

    def test_install_uses_only_local_inf(self):
        text = (ROOT / "drivers/windows-rndis/install.cmd").read_text(encoding="ascii")
        self.assertIn('pnputil /add-driver "%~dp0zero-kvm-rndis.inf" /install', text.lower())
        self.assertNotIn("http", text.lower())

    def test_iso_builder_has_fixed_source_tree(self):
        text = (ROOT / "src/build-driver-iso").read_text(encoding="utf-8")
        self.assertIn("drivers/windows-rndis", text)
        self.assertIn("-volid ZERO_KVM_NET", text)
```

- [ ] **Step 2: 运行并确认失败**

Run: `python -m unittest work/zero-kbd/tests/test_driver_assets.py -v`

Expected: FAIL，驱动资产尚不存在。

- [ ] **Step 3: 创建实验 INF 与安装脚本**

`zero-kvm-rndis.inf` 使用 Windows inbox RNDIS6：

```ini
[Version]
Signature="$Windows NT$"
Class=Net
ClassGuid={4d36e972-e325-11ce-bfc1-08002be10318}
Provider=%Provider%
DriverVer=09/02/2026,1.0.0.0

[Manufacturer]
%Provider%=Models,NTamd64

[Models.NTamd64]
%Device%=RNDIS.NT.6.0,USB\VID_1D6B&PID_0109&MI_00

[RNDIS.NT.6.0]
Characteristics=0x84
BusType=15
include=netrndis.inf
needs=usbrndis6.ndi

[RNDIS.NT.6.0.Services]
include=netrndis.inf
needs=usbrndis6.ndi.Services

[Strings]
Provider="Zero KVM Lab"
Device="Zero KVM Emergency Network"
```

`install.cmd`：

```bat
@echo off
setlocal
pnputil /add-driver "%~dp0zero-kvm-rndis.inf" /install
exit /b %errorlevel%
```

`README.txt` 明确该包仅匹配实验 VID/PID，优先使用 Windows 自动绑定的 inbox RNDIS；若启用驱动签名验证的 Windows 拒绝该 INF，停止量产验收并取得合法 VID/PID 与签名 catalog，不能关闭目标电脑的驱动签名保护来掩盖问题。

- [ ] **Step 4: 创建确定性 ISO 构建器**

```sh
#!/bin/sh
set -eu
[ "$#" -eq 1 ] || { echo 'usage: build-driver-iso OUTPUT_ISO' >&2; exit 2; }
base=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
source_dir="$base/drivers/windows-rndis"
exec /usr/bin/xorriso -as mkisofs -quiet -J -R -V ZERO_KVM_NET -o "$1" "$source_dir"
```

构建阶段可以指定输出文件；运行时 Profile 仍只能读取 `/etc/zero-kvm/config.json` 中固定路径。

- [ ] **Step 5: 测试、构建并提交**

Run:

```bash
python -m unittest work/zero-kbd/tests/test_driver_assets.py -v
sh -n work/zero-kbd/src/build-driver-iso
work/zero-kbd/src/build-driver-iso /tmp/windows-rndis-driver.iso
xorriso -indev /tmp/windows-rndis-driver.iso -pvd_info 2>&1 | grep 'ZERO_KVM_NET'
```

Expected: 在装有 `xorriso` 的 Linux 主机上测试 `OK`、Shell 检查无输出、PVD 输出包含 `ZERO_KVM_NET`。

```bash
git add work/zero-kbd/drivers/windows-rndis work/zero-kbd/src/build-driver-iso work/zero-kbd/tests/test_driver_assets.py work/zero-kbd/SHA256SUMS
git commit -m "feat: add offline Windows RNDIS rescue media"
```

### Task 8: 更新本地面板并完成 Zero 实机验收

**Files:**
- Modify: `work/zero-kbd/src/panel_model.py`
- Modify: `work/zero-kbd/src/panel_service.py`
- Modify: `work/zero-kbd/tests/test_panel_model.py`
- Modify: `work/zero-kbd/tests/test_panel_service.py`
- Create: `docs/hardware/zero-single-endpoint-status.md`

- [ ] **Step 1: 写面板失败测试**

```python
import inspect

from panel_model import MENU, PanelModel, action_for_menu


def test_local_menu_exposes_all_profiles_without_remote_approval(self):
    self.assertEqual(
        MENU,
        ("SAFE", "WIN BOOT", "UBU BOOT", "RUNTIME", "NET DRIVER", "NET WIN", "NET LINUX", "STATUS", "POWER"),
    )
    source = inspect.getsource(PanelModel.handle)
    self.assertNotIn("approve:", source)
    self.assertNotIn("pending_plan", source)

def test_profile_actions_are_fixed(self):
    self.assertEqual(action_for_menu("WIN BOOT"), "boot-windows")
    self.assertEqual(action_for_menu("NET DRIVER"), "net-driver")
    self.assertEqual(action_for_menu("NET WIN"), "net-windows")
```

- [ ] **Step 2: 运行并确认失败**

Run: `python -m unittest work/zero-kbd/tests/test_panel_model.py work/zero-kbd/tests/test_panel_service.py -v`

Expected: FAIL，菜单仍使用旧 ISO/OS LINK 模型。

- [ ] **Step 3: 实现固定菜单映射**

```python
MENU = (
    "SAFE",
    "WIN BOOT",
    "UBU BOOT",
    "RUNTIME",
    "NET DRIVER",
    "NET WIN",
    "NET LINUX",
    "STATUS",
    "POWER",
)

PROFILE_ACTIONS = {
    "SAFE": "safe",
    "WIN BOOT": "boot-windows",
    "UBU BOOT": "boot-ubuntu",
    "RUNTIME": "runtime",
    "NET DRIVER": "net-driver",
    "NET WIN": "net-windows",
    "NET LINUX": "net-linux",
}


def action_for_menu(label: str) -> str:
    return PROFILE_ACTIONS[label]
```

SAFE 可以立即执行；其余 USB Profile 使用现有长按本地确认页。删除 OS LINK 子菜单和远程计划批准分支；KEY3 长按继续释放 HID 并请求 SAFE。

- [ ] **Step 4: 运行全部本地测试**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest discover -s work/zero-kbd/tests -p 'test_*.py' -v
```

Expected: 全部 `OK`。

- [ ] **Step 5: 在 Zero 只读检查部署前状态**

记录以下输出，不修改设备：

```bash
cat /proc/device-tree/model
uname -a
systemctl --no-pager --full status zero-kvm-gadget zero-kbd zero-mouse zero-kvm-executor zero-kvm-panel
cat /run/zero-kvm/status.json
ls -l /dev/video0 /dev/v4l-subdev0 /dev/hidg*
vcgencmd get_throttled
```

Expected: 设备型号、服务、现有 Profile、HDMI 和节流状态均有记录。

- [ ] **Step 6: 使用代理安装固定运行依赖并部署**

```bash
export http_proxy=http://192.168.1.11:7897
export https_proxy=http://192.168.1.11:7897
sudo -E apt-get update
sudo -E apt-get install -y ffmpeg v4l-utils xorriso
```

先在仓库运行全部测试；再进入 `work/zero-kbd` 运行 `sha256sum -c SHA256SUMS`。部署前备份 `/etc/zero-kvm`、相关 systemd units、`/usr/local/lib/zero-kbd` 和 `/usr/local/sbin/zero-kvm-gadget`；不删除 ISO 或 Pi 3B 数据。把 `[all]` 下新增的 `dtoverlay=tc358743` 应用到 `/boot/firmware/config.txt` 后重启 Zero，安装完成后默认只启动 `SAFE`。

- [ ] **Step 7: 逐 Profile 实机测试**

固定顺序：

```bash
sudo profilectl safe
sudo profilectl boot-windows
sudo profilectl safe
sudo profilectl boot-ubuntu
sudo profilectl safe
sudo profilectl runtime
sudo profilectl safe
sudo profilectl net-driver
sudo profilectl safe
sudo profilectl net-windows
sudo profilectl safe
sudo profilectl net-linux
sudo profilectl safe
```

每次记录：ConfigFS function 链接、`/dev/hidg*`、UDC state/speed、目标电脑枚举名称、键鼠可用性和回退结果。Windows/Ubuntu 启动 Profile 必须在 Zero ready 后重启目标电脑，再验证 BIOS 能看到键盘和只读光驱。

- [ ] **Step 8: 验证截图协议**

从控制电脑使用只读采集身份分别执行 `kvm-capture status` 与 `kvm-capture still`。验证 JSON 行、PNG magic、字节数和 SHA-256；拔掉 HDMI 后必须返回 `no_signal`，不能返回旧截图。

- [ ] **Step 9: 验证 Windows 两阶段网卡**

在干净 Windows 10/11 x64 环境中：激活 `NET_DRIVER`，从只读驱动盘运行 `install.cmd`，再激活 `NET_WINDOWS`。若 Windows 自动绑定或 INF 安装成功，验证 DHCP、DNS、互联网访问和局域网隔离；若因签名拒绝，记录原始错误并停止该验收，不关闭签名保护。

- [ ] **Step 10: 记录、回归和提交**

`docs/hardware/zero-single-endpoint-status.md` 逐项记录命令、原始结果、未通过项和回退方法，不把未测项目写成通过。

Run:

```bash
python -m unittest discover -s work/zero-kbd/tests -p 'test_*.py' -v
sh -n work/zero-kbd/src/zero-kvm-gadget work/zero-kbd/src/kvm-capture-ssh work/zero-kbd/src/zero-kvm-capture-setup work/zero-kbd/src/build-driver-iso work/zero-kbd/install-secure-control.sh
```

Expected: 自动测试全部 `OK`，Shell 检查无输出；实机结果以状态文档为准。

```bash
git add work/zero-kbd/src/panel_model.py work/zero-kbd/src/panel_service.py work/zero-kbd/tests/test_panel_model.py work/zero-kbd/tests/test_panel_service.py work/zero-kbd/SHA256SUMS docs/hardware/zero-single-endpoint-status.md
git commit -m "feat: complete single Zero KVM endpoint"
```

回退：停止新服务，恢复部署前备份和旧 `SAFE` Gadget；不删除 ISO、截图、密钥或 Pi 3B 文件。若新 Profile 无法稳定枚举，保持旧 SAFE 键鼠服务并关闭新 Profile 入口。
