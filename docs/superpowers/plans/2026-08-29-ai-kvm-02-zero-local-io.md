# Zero Local Mouse and Panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不破坏现有键盘服务的前提下，为一代 Zero WH 增加相对/绝对 USB 鼠标、240×240 状态屏、摇杆菜单和脱网紧急停止。

**Architecture:** 鼠标使用独立 HID 接口和本地 Unix socket，键盘继续保留原服务。面板把硬件驱动与纯状态机分离，单元测试不依赖 GPIO；KEY3 长按直接调用本地 release 接口，优先级高于菜单和远程请求。

**Tech Stack:** Python 3、`unittest`、Linux HID Gadget、ST7789、SPI、`lgpio`、Pillow、systemd

---

## 文件结构

- Create: `work/zero-kbd/src/mouse.py` — HID 鼠标报告编码。
- Create: `work/zero-kbd/src/mouse_service.py` — 鼠标 socket 服务。
- Create: `work/zero-kbd/src/mousectl` — 本地鼠标客户端。
- Create: `work/zero-kbd/src/kvm-release-all` — 同时释放键盘和两个鼠标接口。
- Modify: `work/zero-kbd/src/zero-kbd-gadget` — 增加相对与绝对鼠标 HID 函数。
- Create: `work/zero-kbd/src/panel_model.py` — 菜单、按键和状态模型。
- Create: `work/zero-kbd/src/st7789.py` — 最小屏幕驱动。
- Create: `work/zero-kbd/src/panel_service.py` — GPIO 轮询、渲染和紧急停止。
- Create: `work/zero-kbd/systemd/zero-mouse.service`
- Create: `work/zero-kbd/systemd/zero-kvm-panel.service`
- Create/Modify: `work/zero-kbd/tests/test_mouse.py`, `test_mouse_service.py`, `test_panel_model.py`, `test_gadget_assets.py`。

### Task 1: 鼠标报告编码

**Files:**
- Create: `work/zero-kbd/src/mouse.py`
- Create: `work/zero-kbd/tests/test_mouse.py`

- [ ] **Step 1: 写失败测试**

```python
from unittest import TestCase

from mouse import absolute_report, relative_report, release_reports


class MouseReportTests(TestCase):
    def test_relative_clamps_axes_and_encodes_wheel(self):
        self.assertEqual(relative_report(["left"], 200, -200, 1), bytes([1, 127, 129, 1]))

    def test_absolute_clamps_coordinates(self):
        self.assertEqual(
            absolute_report(["right"], -1, 40000, -2),
            bytes([2, 0, 0, 255, 127, 254]),
        )

    def test_release_clears_both_interfaces(self):
        self.assertEqual(release_reports(), (bytes(4), bytes(6)))
```

- [ ] **Step 2: 运行并确认失败**

Run:

```powershell
$env:PYTHONPATH='work/zero-kbd/src'
python -m unittest work/zero-kbd/tests/test_mouse.py -v
```

Expected: `ModuleNotFoundError: No module named 'mouse'`。

- [ ] **Step 3: 写最小编码器**

```python
from __future__ import annotations

BUTTONS = {"left": 1, "right": 2, "middle": 4}


def _buttons(names: list[str]) -> int:
    value = 0
    for name in names:
        if name not in BUTTONS:
            raise ValueError(f"未知鼠标按钮: {name}")
        value |= BUTTONS[name]
    return value


def _signed_byte(value: int) -> int:
    return max(-127, min(127, value)) & 0xFF


def relative_report(buttons: list[str], dx: int, dy: int, wheel: int = 0) -> bytes:
    return bytes([_buttons(buttons), _signed_byte(dx), _signed_byte(dy), _signed_byte(wheel)])


def absolute_report(buttons: list[str], x: int, y: int, wheel: int = 0) -> bytes:
    x = max(0, min(32767, x))
    y = max(0, min(32767, y))
    return bytes([_buttons(buttons), x & 0xFF, x >> 8, y & 0xFF, y >> 8, _signed_byte(wheel)])


def release_reports() -> tuple[bytes, bytes]:
    return bytes(4), bytes(6)
```

- [ ] **Step 4: 运行并确认通过**

Run: `python -m unittest work/zero-kbd/tests/test_mouse.py -v`

Expected: 3 tests，`OK`。

- [ ] **Step 5: 提交**

```bash
git add work/zero-kbd/src/mouse.py work/zero-kbd/tests/test_mouse.py
git commit -m "feat: encode relative and absolute mouse reports"
```

### Task 2: 鼠标服务与 Gadget 接口

**Files:**
- Create: `work/zero-kbd/src/mouse_service.py`
- Create: `work/zero-kbd/src/mousectl`
- Create: `work/zero-kbd/systemd/zero-mouse.service`
- Modify: `work/zero-kbd/src/zero-kbd-gadget`
- Modify: `work/zero-kbd/tests/test_gadget_assets.py`
- Create: `work/zero-kbd/tests/test_mouse_service.py`

- [ ] **Step 1: 写白名单分发测试**

```python
from unittest import TestCase

from mouse_service import build_reports


class MouseServiceTests(TestCase):
    def test_move_relative_always_releases(self):
        target, reports = build_reports({"command": "move", "mode": "relative", "x": 5, "y": -3})
        self.assertEqual(target, "relative")
        self.assertEqual(reports[-1], bytes(4))

    def test_click_always_releases(self):
        target, reports = build_reports({"command": "click", "button": "left"})
        self.assertEqual(target, "relative")
        self.assertEqual(reports[-1], bytes(4))

    def test_unknown_field_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "不允许的字段"):
            build_reports({"command": "move", "mode": "relative", "x": 1, "y": 1, "path": "/tmp/x"})
```

- [ ] **Step 2: 运行并确认失败**

Run: `python -m unittest work/zero-kbd/tests/test_mouse_service.py -v`

Expected: `mouse_service` 尚不存在。

- [ ] **Step 3: 实现纯分发函数**

```python
from __future__ import annotations

from typing import Any

from mouse import absolute_report, relative_report


def build_reports(request: dict[str, Any]) -> tuple[str, list[bytes]]:
    command = request.get("command")
    fields = {
        "move": {"command", "mode", "x", "y"},
        "click": {"command", "button"},
        "scroll": {"command", "amount"},
        "release_all": {"command"},
    }
    if command not in fields:
        raise ValueError(f"未知命令: {command!r}")
    extra = set(request) - fields[command]
    if extra:
        raise ValueError(f"不允许的字段: {sorted(extra)}")
    if command == "release_all":
        return "both", [bytes(4), bytes(6)]
    if command == "click":
        button = request.get("button")
        if button not in {"left", "right", "middle"}:
            raise ValueError("button 无效")
        return "relative", [relative_report([button], 0, 0), bytes(4)]
    if command == "scroll":
        amount = request.get("amount")
        if not isinstance(amount, int) or isinstance(amount, bool):
            raise ValueError("amount 必须是整数")
        return "relative", [relative_report([], 0, 0, amount), bytes(4)]
    mode = request.get("mode")
    x, y = request.get("x"), request.get("y")
    if mode not in {"relative", "absolute"} or not isinstance(x, int) or not isinstance(y, int):
        raise ValueError("move 需要有效 mode、x 和 y")
    if mode == "relative":
        return mode, [relative_report([], x, y), bytes(4)]
    return mode, [absolute_report([], x, y), bytes(6)]
```

服务的 socket 读写、64 KiB 上限、权限和退出释放直接沿用现有 `service.py` 的 `_read_request`、`_send_response` 和 `_release_on_shutdown` 行为，但写入目标固定映射为 `relative=/dev/hidg1`、`absolute=/dev/hidg2`；不得接受请求中的设备路径。

- [ ] **Step 4: 给 ConfigFS 增加两个鼠标函数**

在 `start_gadget` 的键盘函数后创建：

```sh
mkdir -p "$GADGET/functions/hid.usb1"
printf '2' > "$GADGET/functions/hid.usb1/protocol"
printf '1' > "$GADGET/functions/hid.usb1/subclass"
printf '4' > "$GADGET/functions/hid.usb1/report_length"
printf '\005\001\011\002\241\001\011\001\241\000\005\011\031\001\051\003\025\000\045\001\225\003\165\001\201\002\225\001\165\005\201\001\005\001\011\060\011\061\011\070\025\201\045\177\165\010\225\003\201\006\300\300' > "$GADGET/functions/hid.usb1/report_desc"
ln -s "$GADGET/functions/hid.usb1" "$GADGET/configs/c.1/hid.usb1"

mkdir -p "$GADGET/functions/hid.usb2"
printf '0' > "$GADGET/functions/hid.usb2/protocol"
printf '0' > "$GADGET/functions/hid.usb2/subclass"
printf '6' > "$GADGET/functions/hid.usb2/report_length"
printf '\005\001\011\002\241\001\011\001\241\000\005\011\031\001\051\003\025\000\045\001\225\003\165\001\201\002\225\001\165\005\201\001\005\001\011\060\011\061\026\000\000\046\377\177\165\020\225\002\201\002\011\070\025\201\045\177\165\010\225\001\201\006\300\300' > "$GADGET/functions/hid.usb2/report_desc"
ln -s "$GADGET/functions/hid.usb2" "$GADGET/configs/c.1/hid.usb2"
```

同时让 `stop_gadget` 依次移除 `configs/c.1/hid.usb2`、`hid.usb1`、`hid.usb0`，再移除对应 functions；任一意外的非符号链接都返回失败。

- [ ] **Step 5: 创建客户端和 systemd 单元**

`mousectl` 使用与 `kbdctl` 相同的单行 JSON 客户端，只提供：

```text
move relative X Y
move absolute X Y
click left|right|middle
scroll AMOUNT
release-all
```

同时给现有 `service.py` 的 `build_reports` 增加严格的 `release_all` 命令，仅接受 `{"command":"release_all"}` 并返回 `[RELEASE_REPORT]`；给 `kbdctl` 增加无参数子命令 `release-all`。创建固定的联合释放脚本：

```sh
#!/bin/sh
set -eu
/usr/local/bin/kbdctl release-all
/usr/local/bin/mousectl release-all
```

`zero-mouse.service` 固定执行：

```ini
[Unit]
Description=Zero local HID mouse service
Requires=zero-kbd-gadget.service
After=zero-kbd-gadget.service

[Service]
Type=simple
User=root
Group=root
UMask=0007
ExecStart=/usr/bin/python3 /usr/local/lib/zero-kbd/mouse_service.py --socket /run/zero-mouse.sock --relative /dev/hidg1 --absolute /dev/hidg2 --group wuxiu
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
```

- [ ] **Step 6: 运行键盘和鼠标回归测试**

Run:

```powershell
python -m unittest discover -s work/zero-kbd/tests -p "test_*.py" -v
```

Expected: 原键盘测试和新增鼠标测试全部 `OK`。

- [ ] **Step 7: 提交**

```bash
git add work/zero-kbd
git commit -m "feat: add Zero HID mouse service"
```

### Task 3: 面板纯状态机

**Files:**
- Create: `work/zero-kbd/src/panel_model.py`
- Create: `work/zero-kbd/tests/test_panel_model.py`

- [ ] **Step 1: 写菜单与长按测试**

```python
from unittest import TestCase

from panel_model import PanelModel


class PanelModelTests(TestCase):
    def test_menu_wraps(self):
        model = PanelModel()
        model.handle("up", 0)
        self.assertEqual(model.selected, "POWER")

    def test_short_key3_cancels_menu(self):
        model = PanelModel(page="menu")
        self.assertEqual(model.handle("key3", 100), "cancel")

    def test_long_key3_is_emergency_stop(self):
        model = PanelModel(page="menu")
        self.assertEqual(model.handle("key3", 1600), "emergency_stop")

    def test_long_key2_approves_pending_plan_only(self):
        model = PanelModel(pending_plan="4821")
        self.assertEqual(model.handle("key2", 1600), "approve:4821")
        self.assertIsNone(PanelModel().handle("key2", 1600))
```

- [ ] **Step 2: 运行并确认失败**

Run: `python -m unittest work/zero-kbd/tests/test_panel_model.py -v`

Expected: `panel_model` 尚不存在。

- [ ] **Step 3: 实现状态机**

```python
from __future__ import annotations

from dataclasses import dataclass

MENU = ("SAFE", "WIN ISO", "UBUNTU ISO", "OS LINK", "STATUS", "POWER")


@dataclass
class PanelModel:
    page: str = "status"
    index: int = 0
    pending_plan: str | None = None

    @property
    def selected(self) -> str:
        return MENU[self.index]

    def handle(self, key: str, held_ms: int = 0) -> str | None:
        if key == "key3" and held_ms >= 1500:
            return "emergency_stop"
        if key == "key2" and held_ms >= 1500 and self.pending_plan:
            plan = self.pending_plan
            self.pending_plan = None
            return f"approve:{plan}"
        if key == "up":
            self.page = "menu"
            self.index = (self.index - 1) % len(MENU)
        elif key == "down":
            self.page = "menu"
            self.index = (self.index + 1) % len(MENU)
        elif key in {"key1", "key3"}:
            self.page = "status"
            return "cancel"
        elif key in {"press", "key2"} and self.page == "menu":
            return f"select:{self.selected}"
        return None
```

- [ ] **Step 4: 运行测试并提交**

Run: `python -m unittest work/zero-kbd/tests/test_panel_model.py -v`

Expected: 4 tests，`OK`。

```bash
git add work/zero-kbd/src/panel_model.py work/zero-kbd/tests/test_panel_model.py
git commit -m "feat: add Zero panel state machine"
```

### Task 4: ST7789 驱动与面板服务

**Files:**
- Create: `work/zero-kbd/src/st7789.py`
- Create: `work/zero-kbd/src/panel_service.py`
- Create: `work/zero-kbd/systemd/zero-kvm-panel.service`
- Create: `work/zero-kbd/tests/test_panel_assets.py`

- [ ] **Step 1: 写 GPIO、SPI 和紧急停止资产测试**

```python
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class PanelAssetsTests(TestCase):
    def test_exact_hat_pins_are_declared(self):
        text = (ROOT / "src/panel_service.py").read_text(encoding="utf-8")
        for declaration in ("KEY1 = 21", "KEY2 = 20", "KEY3 = 16", "UP = 6", "DOWN = 19", "LEFT = 5", "RIGHT = 26", "PRESS = 13"):
            self.assertIn(declaration, text)

    def test_display_pins_are_declared(self):
        text = (ROOT / "src/st7789.py").read_text(encoding="utf-8")
        for declaration in ("DC = 25", "RST = 27", "BL = 24"):
            self.assertIn(declaration, text)

    def test_emergency_stop_is_local(self):
        text = (ROOT / "src/panel_service.py").read_text(encoding="utf-8")
        self.assertIn('kvm-release-all"', text)
        self.assertNotIn("ssh", text)
```

- [ ] **Step 2: 运行并确认失败**

Run: `python -m unittest work/zero-kbd/tests/test_panel_assets.py -v`

Expected: 面板文件尚不存在。

- [ ] **Step 3: 实现最小 ST7789 驱动**

`st7789.py` 必须固定 `SPI bus 0 / CE0`、`DC=25`、`RST=27`、`BL=24`，初始化序列依次发送软件复位、退出睡眠、16-bit RGB565、内存访问方向、显示开启；`display(image)` 将 240×240 RGB 图像转换成大端 RGB565，并按不超过 4096 字节分块调用 `spi.xfer2`。构造函数接收 `spi` 和 `gpio` 对象，使测试可注入 fake；生产入口才导入 `spidev` 和 `lgpio`。

核心像素转换必须是：

```python
def rgb565_bytes(image) -> bytes:
    pixels = bytearray()
    for red, green, blue in image.convert("RGB").getdata():
        value = ((red & 0xF8) << 8) | ((green & 0xFC) << 3) | (blue >> 3)
        pixels.extend((value >> 8, value & 0xFF))
    return bytes(pixels)
```

- [ ] **Step 4: 实现面板主循环**

`panel_service.py` 固定声明：

```python
KEY1 = 21
KEY2 = 20
KEY3 = 16
UP = 6
DOWN = 19
LEFT = 5
RIGHT = 26
PRESS = 13
PINS = {KEY1: "key1", KEY2: "key2", KEY3: "key3", UP: "up", DOWN: "down", LEFT: "left", RIGHT: "right", PRESS: "press"}
```

本机状态只从内核文件读取，不启动外部采集进程：CPU 使用率用相邻两次 `/proc/stat` 的 idle/total 差计算，内存使用率取 `/proc/meminfo` 的 `MemTotal` 与 `MemAvailable`，磁盘使用率用 `os.statvfs("/")`，温度取 `/sys/class/thermal/thermal_zone0/temp` 并除以 1000，Wi-Fi IP 用绑定 `wlan0` 的 UDP socket 查询。无法读取的字段显示 `--`，不得伪造数值。

每 200 ms 读取 `/run/zero-kvm/status.json`，若不存在则显示 `SAFE`；状态页按两页轮换显示本机 IP、CPU、温度、内存、磁盘和 USB 配置。Phase 3/5 在同一状态文件中追加 ISO、USB 网络流量、Pi 3、Hermes 和互联网字段，面板只渲染存在的字段。每 50 ms 轮询上拉输入并用单调时钟计算按住时长。紧急停止动作固定为本机调用：

```python
def emergency_stop(run) -> None:
    run(["/usr/local/sbin/kvm-release-all"], check=False)
```

面板不得执行 SSH。Phase 2 的紧急停止只释放全部 HID；Phase 3 在 `emergency_stop` 的联合释放之后追加固定本机调用 `profilectl safe`，以恢复 SAFE USB 配置。

- [ ] **Step 5: 创建服务单元并运行全部测试**

```ini
[Unit]
Description=Zero KVM local status panel
After=zero-kbd.service zero-mouse.service
Wants=zero-kbd.service zero-mouse.service

[Service]
Type=simple
User=root
ExecStart=/usr/bin/python3 /usr/local/lib/zero-kbd/panel_service.py
Restart=on-failure
RestartSec=2
NoNewPrivileges=yes

[Install]
WantedBy=multi-user.target
```

Run: `python -m unittest discover -s work/zero-kbd/tests -p "test_*.py" -v`

Expected: 全部测试 `OK`。

- [ ] **Step 6: 提交**

```bash
git add work/zero-kbd
git commit -m "feat: add Zero status panel and emergency stop"
```

### Task 5: 部署与实机验收

**Files:**
- Modify on Zero: `/boot/firmware/config.txt`
- Deploy under: `/usr/local/lib/zero-kbd/`, `/usr/local/bin/`, `/etc/systemd/system/`

- [ ] **Step 1: 备份并启用 SPI**

```bash
sudo cp -p /boot/firmware/config.txt /boot/firmware/config.txt.backup-before-zero-panel-20260829
sudo sed -i 's/^#dtparam=spi=on$/dtparam=spi=on/' /boot/firmware/config.txt
grep -n '^dtparam=spi=on$' /boot/firmware/config.txt
```

Expected: 恰好一行 `dtparam=spi=on`；DWC2 peripheral overlay 保持不变。

- [ ] **Step 2: 安装依赖、部署并重启**

```bash
sudo apt-get update
sudo apt-get install -y python3-pil python3-spidev python3-lgpio
sudo systemctl reboot
```

SSH 恢复后部署源码、两个新 systemd 单元，运行 `daemon-reload` 并 enable/start。

- [ ] **Step 3: 键鼠实机验收**

在目标电脑打开记事本和鼠标可见界面，逐项执行：相对移动、绝对移动、左/右/中键、滚轮、键盘字母/空格/Del/F2/方向键。每项之后执行 `release-all`。

Expected: 不丢空格、不重复按键、不残留鼠标按钮，现有键盘回归全部通过。

- [ ] **Step 4: 面板与脱网验收**

断开 Pi 3 或停止 Hermes，验证空闲页仍显示 IP、CPU、温度、内存和磁盘；长按 KEY3 至少 1.5 秒。

Expected: 屏幕刷新，KEY3 本地释放键鼠，不依赖网络；短按不会触发紧急停止。

- [ ] **Step 5: 记录并提交验收结果**

Create: `docs/hardware/zero-local-io-status.md`

```bash
git add docs/hardware/zero-local-io-status.md
git commit -m "docs: record Zero local IO acceptance"
```
