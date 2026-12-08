# Zero USB HID Keyboard MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 Raspberry Pi Zero 2 W 上提供一个仅通过本机 Unix Socket 调用的 USB HID 键盘服务，并让管理员或 Pi 3B+ 通过 SSH 执行 `kbdctl` 发送按键。

**Architecture:** ConfigFS 创建单一 Boot Keyboard Gadget；Python 3.13 标准库服务串行写 `/dev/hidg0`；`kbdctl` 通过 `/run/zero-kbd.sock` 调用。先在工作区以 TDD 验证映射、报告和协议，再上传到 Zero，逐文件校验后才修改启动配置和重启。

**Tech Stack:** Raspberry Pi OS 13、ConfigFS/libcomposite/dwc2、Python 3.13 标准库、systemd、`unittest`。

> **实施后修订（2026-08-28）：** 代码审查后增加 HID 写入重试、最终释放失败可见性、服务停止释放、请求超时、严格 Gadget 清理和 8 项异常路径测试；总测试数由 19 增至 27。供电方式修正为 USB 数据口单路供电，禁止“独立电源 + 普通带 5V 数据线”并联。依据 Linux 内核文档将 USB 2.0 总线功耗申报设为 500mA；这不是实测值，真实连接仍需观察欠压状态。

---

## 已核对基线

- 硬件：Raspberry Pi Zero 2 W Rev 1.0。
- 当前内核：`6.18.34+rpt-rpi-v7`；已安装的新 v7 内核文件校验通过。
- Python：3.13.5。
- ConfigFS：已挂载到 `/sys/kernel/config`。
- `/sys/class/udc`：当前为空，因为 `[all]` 下尚未启用 `dwc2,dr_mode=peripheral`。
- `rpi-usb-gadget`：已安装但状态为 off，相关服务 disabled。
- 工作区不是 Git 仓库，因此不能提交 commit；每个阶段用 SHA-256 清单留痕。

## 最终文件结构

```text
work/zero-kbd/
├── src/
│   ├── keymap.py
│   ├── service.py
│   ├── kbdctl
│   └── zero-kbd-gadget
├── systemd/
│   ├── zero-kbd-gadget.service
│   └── zero-kbd.service
├── config/
│   └── zero-kbd.modules.conf
└── tests/
    ├── test_keymap.py
    ├── test_service.py
    ├── test_kbdctl.py
    └── test_gadget_assets.py
```

目标机安装位置：

```text
/usr/local/lib/zero-kbd/keymap.py
/usr/local/lib/zero-kbd/service.py
/usr/local/bin/kbdctl
/usr/local/sbin/zero-kbd-gadget
/etc/modules-load.d/zero-kbd.conf
/etc/systemd/system/zero-kbd-gadget.service
/etc/systemd/system/zero-kbd.service
```

### Task 1: 键盘映射 TDD

**Files:**
- Create: `work/zero-kbd/tests/test_keymap.py`
- Create after RED: `work/zero-kbd/src/keymap.py`

- [ ] **Step 1: 先创建失败测试**

```python
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "src" / "keymap.py"


def load_keymap(case: unittest.TestCase):
    case.assertTrue(MODULE_PATH.exists(), "src/keymap.py 尚未实现")
    spec = importlib.util.spec_from_file_location("zero_kbd_keymap", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class KeymapTests(unittest.TestCase):
    def test_lowercase_a(self):
        keymap = load_keymap(self)
        self.assertEqual(keymap.char_to_report("a"), bytes([0, 0, 4, 0, 0, 0, 0, 0]))

    def test_uppercase_a_uses_shift(self):
        keymap = load_keymap(self)
        self.assertEqual(keymap.char_to_report("A"), bytes([2, 0, 4, 0, 0, 0, 0, 0]))

    def test_shifted_symbol(self):
        keymap = load_keymap(self)
        self.assertEqual(keymap.char_to_report("!"), bytes([2, 0, 30, 0, 0, 0, 0, 0]))

    def test_ctrl_alt_delete(self):
        keymap = load_keymap(self)
        self.assertEqual(
            keymap.keys_to_report(["CTRL", "ALT", "DELETE"]),
            bytes([5, 0, 76, 0, 0, 0, 0, 0]),
        )

    def test_del_alias(self):
        keymap = load_keymap(self)
        self.assertEqual(
            keymap.keys_to_report(["DEL"]),
            bytes([0, 0, 76, 0, 0, 0, 0, 0]),
        )

    def test_unknown_key_is_rejected(self):
        keymap = load_keymap(self)
        with self.assertRaisesRegex(ValueError, "未知按键"):
            keymap.keys_to_report(["NOT_A_KEY"])

    def test_non_ascii_character_is_rejected(self):
        keymap = load_keymap(self)
        with self.assertRaisesRegex(ValueError, "不支持字符"):
            keymap.char_to_report("中")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试并确认 RED**

Run:

```powershell
python -m unittest work/zero-kbd/tests/test_keymap.py -v
```

Expected: 7 个测试均 FAIL，原因是 `src/keymap.py 尚未实现`，不是语法错误。

- [ ] **Step 3: 实现最小键盘映射**

```python
from __future__ import annotations

SHIFT = 0x02

MODIFIERS = {
    "CTRL": 0x01,
    "LEFTCTRL": 0x01,
    "SHIFT": 0x02,
    "LEFTSHIFT": 0x02,
    "ALT": 0x04,
    "LEFTALT": 0x04,
    "GUI": 0x08,
    "WIN": 0x08,
    "LEFTGUI": 0x08,
    "RIGHTCTRL": 0x10,
    "RIGHTSHIFT": 0x20,
    "RIGHTALT": 0x40,
    "RIGHTGUI": 0x80,
}

KEYCODES = {chr(ord("A") + index): 0x04 + index for index in range(26)}
KEYCODES.update(
    {
        "1": 0x1E, "2": 0x1F, "3": 0x20, "4": 0x21, "5": 0x22,
        "6": 0x23, "7": 0x24, "8": 0x25, "9": 0x26, "0": 0x27,
        "ENTER": 0x28, "ESC": 0x29, "BACKSPACE": 0x2A, "TAB": 0x2B,
        "SPACE": 0x2C, "MINUS": 0x2D, "EQUAL": 0x2E,
        "LEFTBRACE": 0x2F, "RIGHTBRACE": 0x30, "BACKSLASH": 0x31,
        "SEMICOLON": 0x33, "APOSTROPHE": 0x34, "GRAVE": 0x35,
        "COMMA": 0x36, "DOT": 0x37, "SLASH": 0x38, "CAPSLOCK": 0x39,
        "F1": 0x3A, "F2": 0x3B, "F3": 0x3C, "F4": 0x3D,
        "F5": 0x3E, "F6": 0x3F, "F7": 0x40, "F8": 0x41,
        "F9": 0x42, "F10": 0x43, "F11": 0x44, "F12": 0x45,
        "PRINTSCREEN": 0x46, "SCROLLLOCK": 0x47, "PAUSE": 0x48,
        "INSERT": 0x49, "HOME": 0x4A, "PAGEUP": 0x4B, "DELETE": 0x4C,
        "END": 0x4D, "PAGEDOWN": 0x4E, "RIGHT": 0x4F, "LEFT": 0x50,
        "DOWN": 0x51, "UP": 0x52, "NUMLOCK": 0x53,
    }
)

ALIASES = {
    "CONTROL": "CTRL",
    "DEL": "DELETE",
    "RETURN": "ENTER",
    "ESCAPE": "ESC",
    "PGUP": "PAGEUP",
    "PGDN": "PAGEDOWN",
}

PUNCTUATION = {
    "!": (SHIFT, 0x1E), "@": (SHIFT, 0x1F), "#": (SHIFT, 0x20),
    "$": (SHIFT, 0x21), "%": (SHIFT, 0x22), "^": (SHIFT, 0x23),
    "&": (SHIFT, 0x24), "*": (SHIFT, 0x25), "(": (SHIFT, 0x26),
    ")": (SHIFT, 0x27), "-": (0, 0x2D), "_": (SHIFT, 0x2D),
    "=": (0, 0x2E), "+": (SHIFT, 0x2E), "[": (0, 0x2F),
    "{": (SHIFT, 0x2F), "]": (0, 0x30), "}": (SHIFT, 0x30),
    "\\": (0, 0x31), "|": (SHIFT, 0x31), ";": (0, 0x33),
    ":": (SHIFT, 0x33), "'": (0, 0x34), '"': (SHIFT, 0x34),
    "`": (0, 0x35), "~": (SHIFT, 0x35), ",": (0, 0x36),
    "<": (SHIFT, 0x36), ".": (0, 0x37), ">": (SHIFT, 0x37),
    "/": (0, 0x38), "?": (SHIFT, 0x38),
}


def _report(modifier: int, usages: list[int]) -> bytes:
    if len(usages) > 6:
        raise ValueError("一次最多发送 6 个普通按键")
    return bytes([modifier, 0, *usages, *([0] * (6 - len(usages)))])


def keys_to_report(keys: list[str]) -> bytes:
    modifier = 0
    usages: list[int] = []
    for raw_name in keys:
        name = ALIASES.get(raw_name.strip().upper(), raw_name.strip().upper())
        if name in MODIFIERS:
            modifier |= MODIFIERS[name]
            continue
        usage = KEYCODES.get(name)
        if usage is None:
            raise ValueError(f"未知按键: {raw_name}")
        if usage not in usages:
            usages.append(usage)
    return _report(modifier, usages)


def char_to_report(character: str) -> bytes:
    if len(character) != 1:
        raise ValueError("每次只能映射一个字符")
    if "a" <= character <= "z":
        return _report(0, [KEYCODES[character.upper()]])
    if "A" <= character <= "Z":
        return _report(SHIFT, [KEYCODES[character]])
    if character in "1234567890":
        return _report(0, [KEYCODES[character]])
    if character == " ":
        return _report(0, [KEYCODES["SPACE"]])
    if character == "\n":
        return _report(0, [KEYCODES["ENTER"]])
    if character == "\t":
        return _report(0, [KEYCODES["TAB"]])
    if character in PUNCTUATION:
        modifier, usage = PUNCTUATION[character]
        return _report(modifier, [usage])
    raise ValueError(f"不支持字符: {character!r}")
```

- [ ] **Step 4: 运行测试并确认 GREEN**

Run: `python -m unittest work/zero-kbd/tests/test_keymap.py -v`

Expected: 7 tests PASS。

### Task 2: 本地服务 TDD

**Files:**
- Create: `work/zero-kbd/tests/test_service.py`
- Create after RED: `work/zero-kbd/src/service.py`

- [ ] **Step 1: 创建服务失败测试**

```python
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SERVICE_PATH = SRC / "service.py"
sys.path.insert(0, str(SRC))


def load_service(case: unittest.TestCase):
    case.assertTrue(SERVICE_PATH.exists(), "src/service.py 尚未实现")
    spec = importlib.util.spec_from_file_location("zero_kbd_service", SERVICE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class ServiceTests(unittest.TestCase):
    def test_press_builds_press_and_release(self):
        service = load_service(self)
        reports = service.build_reports({"command": "press", "keys": ["DEL"]})
        self.assertEqual(reports, [bytes([0, 0, 76, 0, 0, 0, 0, 0]), bytes(8)])

    def test_combo_builds_press_and_release(self):
        service = load_service(self)
        reports = service.build_reports(
            {"command": "combo", "keys": ["CTRL", "ALT", "DELETE"]}
        )
        self.assertEqual(reports, [bytes([5, 0, 76, 0, 0, 0, 0, 0]), bytes(8)])

    def test_type_releases_each_character(self):
        service = load_service(self)
        reports = service.build_reports({"command": "type", "text": "aA"})
        self.assertEqual(
            reports,
            [
                bytes([0, 0, 4, 0, 0, 0, 0, 0]), bytes(8),
                bytes([2, 0, 4, 0, 0, 0, 0, 0]), bytes(8),
            ],
        )

    def test_long_text_is_rejected(self):
        service = load_service(self)
        with self.assertRaisesRegex(ValueError, "1,024"):
            service.build_reports({"command": "type", "text": "a" * 1025})

    def test_non_ascii_text_is_rejected(self):
        service = load_service(self)
        with self.assertRaisesRegex(ValueError, "不支持字符"):
            service.build_reports({"command": "type", "text": "中文"})

    def test_fake_hid_file_ends_released(self):
        service = load_service(self)
        reports = service.build_reports({"command": "press", "keys": ["F2"]})
        with tempfile.TemporaryDirectory() as directory:
            hid_path = Path(directory) / "hidg0"
            hid_path.touch()
            service.write_reports(str(hid_path), reports, delay_seconds=0)
            self.assertEqual(hid_path.read_bytes(), b"".join(reports) + bytes(8))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行并确认 RED**

Run: `python -m unittest work/zero-kbd/tests/test_service.py -v`

Expected: 6 个测试均 FAIL，原因是 `src/service.py 尚未实现`。

- [ ] **Step 3: 实现服务**

```python
from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import stat
import time
from typing import Any

from keymap import char_to_report, keys_to_report

RELEASE_REPORT = bytes(8)
MAX_TYPE_LENGTH = 1024
MAX_REQUEST_BYTES = 65536


def build_reports(request: dict[str, Any]) -> list[bytes]:
    command = request.get("command")
    if command in {"press", "combo"}:
        keys = request.get("keys")
        if not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys):
            raise ValueError("keys 必须是非空字符串列表")
        if command == "press" and len(keys) != 1:
            raise ValueError("press 只接受一个按键")
        return [keys_to_report(keys), RELEASE_REPORT]
    if command == "type":
        text = request.get("text")
        if not isinstance(text, str):
            raise ValueError("text 必须是字符串")
        if len(text) > MAX_TYPE_LENGTH:
            raise ValueError("type 单次最多 1,024 个字符")
        reports: list[bytes] = []
        for character in text:
            reports.extend([char_to_report(character), RELEASE_REPORT])
        return reports
    raise ValueError(f"未知命令: {command!r}")


def _write_report(fd: int, report: bytes) -> None:
    if len(report) != 8:
        raise ValueError("HID 报告必须为 8 字节")
    written = os.write(fd, report)
    if written != 8:
        raise OSError(f"HID 仅写入 {written}/8 字节")


def write_reports(hid_path: str, reports: list[bytes], delay_seconds: float) -> None:
    flags = os.O_WRONLY | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(hid_path, flags)
    try:
        for report in reports:
            _write_report(fd, report)
            if delay_seconds:
                time.sleep(delay_seconds)
    finally:
        try:
            _write_report(fd, RELEASE_REPORT)
        except OSError:
            pass
        os.close(fd)


def _read_request(connection: socket.socket) -> dict[str, Any]:
    data = bytearray()
    while b"\n" not in data:
        chunk = connection.recv(4096)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > MAX_REQUEST_BYTES:
            raise ValueError("请求过长")
    line = bytes(data).split(b"\n", 1)[0]
    request = json.loads(line.decode("utf-8"))
    if not isinstance(request, dict):
        raise ValueError("请求必须是 JSON 对象")
    return request


def _send_response(connection: socket.socket, response: dict[str, Any]) -> None:
    payload = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
    connection.sendall(payload.encode("utf-8") + b"\n")


def serve(socket_path: str, hid_path: str, socket_group: str, delay_seconds: float) -> None:
    import grp

    if not os.path.exists(hid_path):
        raise RuntimeError(f"HID 设备不存在: {hid_path}")
    if os.path.exists(socket_path):
        mode = os.stat(socket_path).st_mode
        if not stat.S_ISSOCK(mode):
            raise RuntimeError(f"Socket 路径已被普通文件占用: {socket_path}")
        os.unlink(socket_path)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(socket_path)
    group_id = grp.getgrnam(socket_group).gr_gid
    os.chown(socket_path, 0, group_id)
    os.chmod(socket_path, 0o660)
    server.listen(8)
    logging.info("listening on %s", socket_path)

    try:
        while True:
            connection, _ = server.accept()
            with connection:
                try:
                    request = _read_request(connection)
                    reports = build_reports(request)
                    write_reports(hid_path, reports, delay_seconds)
                    response = {"ok": True}
                except (ValueError, OSError, RuntimeError, json.JSONDecodeError) as error:
                    logging.warning("request failed: %s", error)
                    response = {"ok": False, "error": str(error)}
                _send_response(connection, response)
    finally:
        server.close()
        if os.path.exists(socket_path):
            os.unlink(socket_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Zero USB HID keyboard service")
    parser.add_argument("--socket", default="/run/zero-kbd.sock")
    parser.add_argument("--hid", default="/dev/hidg0")
    parser.add_argument("--group", default="wuxiu")
    parser.add_argument("--delay-ms", type=int, default=20)
    args = parser.parse_args()
    if args.delay_ms < 0 or args.delay_ms > 1000:
        parser.error("--delay-ms 必须在 0..1000")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    serve(args.socket, args.hid, args.group, args.delay_ms / 1000)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行并确认 GREEN**

Run: `python -m unittest work/zero-kbd/tests/test_service.py -v`

Expected: 6 tests PASS。

### Task 3: `kbdctl` TDD

**Files:**
- Create: `work/zero-kbd/tests/test_kbdctl.py`
- Create after RED: `work/zero-kbd/src/kbdctl`

- [ ] **Step 1: 创建客户端失败测试**

```python
from __future__ import annotations

import importlib.machinery
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLIENT_PATH = ROOT / "src" / "kbdctl"


def load_client(case: unittest.TestCase):
    case.assertTrue(CLIENT_PATH.exists(), "src/kbdctl 尚未实现")
    loader = importlib.machinery.SourceFileLoader("zero_kbd_client", str(CLIENT_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ClientTests(unittest.TestCase):
    def test_press_request(self):
        client = load_client(self)
        args = client.parse_args(["press", "DEL"])
        self.assertEqual(client.request_from_args(args), {"command": "press", "keys": ["DEL"]})

    def test_combo_request(self):
        client = load_client(self)
        args = client.parse_args(["combo", "CTRL", "ALT", "DELETE"])
        self.assertEqual(
            client.request_from_args(args),
            {"command": "combo", "keys": ["CTRL", "ALT", "DELETE"]},
        )

    def test_type_request(self):
        client = load_client(self)
        args = client.parse_args(["type", "hello world"])
        self.assertEqual(client.request_from_args(args), {"command": "type", "text": "hello world"})


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行并确认 RED**

Run: `python -m unittest work/zero-kbd/tests/test_kbdctl.py -v`

Expected: 3 个测试均 FAIL，原因是 `src/kbdctl 尚未实现`。

- [ ] **Step 3: 实现客户端**

```python
#!/usr/bin/python3
from __future__ import annotations

import argparse
import json
import socket
import sys
from typing import Any


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="kbdctl", description="Control Zero USB HID keyboard")
    parser.add_argument("--socket", default="/run/zero-kbd.sock")
    subparsers = parser.add_subparsers(dest="command", required=True)

    press = subparsers.add_parser("press")
    press.add_argument("key")

    combo = subparsers.add_parser("combo")
    combo.add_argument("keys", nargs="+")

    type_command = subparsers.add_parser("type")
    type_command.add_argument("text")
    return parser.parse_args(argv)


def request_from_args(args: argparse.Namespace) -> dict[str, Any]:
    if args.command == "press":
        return {"command": "press", "keys": [args.key]}
    if args.command == "combo":
        return {"command": "combo", "keys": args.keys}
    if args.command == "type":
        return {"command": "type", "text": args.text}
    raise ValueError(f"未知命令: {args.command}")


def call_service(socket_path: str, request: dict[str, Any]) -> dict[str, Any]:
    payload = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.connect(socket_path)
        client.sendall(payload)
        data = bytearray()
        while b"\n" not in data:
            chunk = client.recv(4096)
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > 65536:
                raise RuntimeError("服务响应过长")
    response = json.loads(bytes(data).split(b"\n", 1)[0].decode("utf-8"))
    if not isinstance(response, dict):
        raise RuntimeError("服务响应不是 JSON 对象")
    return response


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        response = call_service(args.socket, request_from_args(args))
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as error:
        print(f"kbdctl: {error}", file=sys.stderr)
        return 2
    if not response.get("ok"):
        print(f"kbdctl: {response.get('error', 'unknown error')}", file=sys.stderr)
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行并确认 GREEN**

Run: `python -m unittest work/zero-kbd/tests/test_kbdctl.py -v`

Expected: 3 tests PASS。

### Task 4: Gadget 与 systemd 资产

**Files:**
- Create test first: `work/zero-kbd/tests/test_gadget_assets.py`
- Create after RED: `work/zero-kbd/src/zero-kbd-gadget`
- Create after RED: `work/zero-kbd/systemd/zero-kbd-gadget.service`
- Create after RED: `work/zero-kbd/systemd/zero-kbd.service`
- Create after RED: `work/zero-kbd/config/zero-kbd.modules.conf`

- [ ] **Step 1: 创建静态失败测试**

```python
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class GadgetAssetTests(unittest.TestCase):
    def test_gadget_script_has_boot_keyboard_contract(self):
        path = ROOT / "src" / "zero-kbd-gadget"
        self.assertTrue(path.exists(), "zero-kbd-gadget 尚未实现")
        text = path.read_text(encoding="utf-8")
        self.assertIn("functions/hid.usb0/report_length", text)
        self.assertIn("functions/hid.usb0/report_desc", text)
        self.assertIn("/sys/class/udc", text)
        self.assertIn("zero_kbd", text)

    def test_keyboard_service_requires_gadget(self):
        path = ROOT / "systemd" / "zero-kbd.service"
        self.assertTrue(path.exists(), "zero-kbd.service 尚未实现")
        text = path.read_text(encoding="utf-8")
        self.assertIn("Requires=zero-kbd-gadget.service", text)
        self.assertIn("--group wuxiu", text)

    def test_module_list_is_minimal(self):
        path = ROOT / "config" / "zero-kbd.modules.conf"
        self.assertTrue(path.exists(), "zero-kbd.modules.conf 尚未实现")
        self.assertEqual(path.read_text(encoding="utf-8"), "dwc2\nlibcomposite\n")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行并确认 RED**

Run: `python -m unittest work/zero-kbd/tests/test_gadget_assets.py -v`

Expected: 3 tests FAIL，原因是资产尚未实现。

- [ ] **Step 3: 创建 Gadget 脚本**

```sh
#!/bin/sh
set -eu

GADGET=/sys/kernel/config/usb_gadget/zero_kbd

stop_gadget() {
    if [ ! -d "$GADGET" ]; then
        return 0
    fi
    if [ -e "$GADGET/UDC" ]; then
        printf '' > "$GADGET/UDC" || true
    fi
    rm -f "$GADGET/configs/c.1/hid.usb0"
    rmdir "$GADGET/functions/hid.usb0" 2>/dev/null || true
    rmdir "$GADGET/configs/c.1/strings/0x409" 2>/dev/null || true
    rmdir "$GADGET/configs/c.1" 2>/dev/null || true
    rmdir "$GADGET/strings/0x409" 2>/dev/null || true
    rmdir "$GADGET" 2>/dev/null || true
}

start_gadget() {
    modprobe libcomposite
    if [ -r "$GADGET/UDC" ] && [ -n "$(cat "$GADGET/UDC")" ]; then
        return 0
    fi
    stop_gadget

    mkdir -p "$GADGET"
    printf '0x1d6b' > "$GADGET/idVendor"
    printf '0x0104' > "$GADGET/idProduct"
    printf '0x0100' > "$GADGET/bcdDevice"
    printf '0x0200' > "$GADGET/bcdUSB"

    mkdir -p "$GADGET/strings/0x409"
    tr -d '\n' < /etc/machine-id | cut -c1-16 > "$GADGET/strings/0x409/serialnumber"
    printf 'Wuxiu' > "$GADGET/strings/0x409/manufacturer"
    printf 'Zero HID Keyboard' > "$GADGET/strings/0x409/product"

    mkdir -p "$GADGET/configs/c.1/strings/0x409"
    printf 'HID Keyboard' > "$GADGET/configs/c.1/strings/0x409/configuration"
    printf '500' > "$GADGET/configs/c.1/MaxPower"

    mkdir -p "$GADGET/functions/hid.usb0"
    printf '1' > "$GADGET/functions/hid.usb0/protocol"
    printf '1' > "$GADGET/functions/hid.usb0/subclass"
    printf '8' > "$GADGET/functions/hid.usb0/report_length"
    printf '\005\001\011\006\241\001\005\007\031\340\051\347\025\000\045\001\165\001\225\010\201\002\225\001\165\010\201\001\225\005\165\001\005\010\031\001\051\005\221\002\225\001\165\003\221\001\225\006\165\010\025\000\045\145\005\007\031\000\051\145\201\000\300' > "$GADGET/functions/hid.usb0/report_desc"
    ln -s "$GADGET/functions/hid.usb0" "$GADGET/configs/c.1/hid.usb0"

    UDC_NAME=$(find /sys/class/udc -mindepth 1 -maxdepth 1 -printf '%f\n' | head -n 1)
    if [ -z "$UDC_NAME" ]; then
        stop_gadget
        echo 'No USB Device Controller found' >&2
        exit 1
    fi
    printf '%s' "$UDC_NAME" > "$GADGET/UDC"
}

case "${1:-start}" in
    start) start_gadget ;;
    stop) stop_gadget ;;
    restart) stop_gadget; start_gadget ;;
    *) echo "usage: $0 {start|stop|restart}" >&2; exit 2 ;;
esac
```

- [ ] **Step 4: 创建 systemd 单元和模块清单**

`zero-kbd-gadget.service`:

```ini
[Unit]
Description=Zero USB HID keyboard gadget
After=systemd-modules-load.service sys-kernel-config.mount
Before=zero-kbd.service
ConditionPathIsDirectory=/sys/kernel/config

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/zero-kbd-gadget start
ExecStop=/usr/local/sbin/zero-kbd-gadget stop
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
```

`zero-kbd.service`:

```ini
[Unit]
Description=Zero local HID keyboard service
Requires=zero-kbd-gadget.service
After=zero-kbd-gadget.service

[Service]
Type=simple
User=root
Group=root
UMask=0007
ExecStart=/usr/bin/python3 /usr/local/lib/zero-kbd/service.py --socket /run/zero-kbd.sock --hid /dev/hidg0 --group wuxiu --delay-ms 20
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
```

`zero-kbd.modules.conf`:

```text
dwc2
libcomposite
```

- [ ] **Step 5: 验证 GREEN**

Run:

```powershell
python -m unittest work/zero-kbd/tests/test_gadget_assets.py -v
```

Expected: 3 tests PASS。当前 Windows 环境没有 `sh`，Shell 语法检查放到 Task 5 上传后的 Zero 上执行。

### Task 5: 全量测试与源文件清单

**Files:**
- Verify: `work/zero-kbd/**`
- Create: `work/zero-kbd/SHA256SUMS`

- [ ] **Step 1: 运行全部测试**

Run: `python -m unittest discover -s work/zero-kbd/tests -v`

Expected: 最终修订版 27 tests PASS，无 warning/error。

- [ ] **Step 2: 生成源文件 SHA-256 清单**

在 PowerShell 中对 `src`、`systemd`、`config` 下所有文件执行 `Get-FileHash -Algorithm SHA256`，按路径排序并保存为 `work/zero-kbd/SHA256SUMS`。清单不得包含密码或 SSH 信息。

- [ ] **Step 3: 上传测试副本到 Zero 的 `/tmp/zero-kbd-stage`**

Run:

```powershell
scp -r work/zero-kbd wuxiu@192.168.1.134:/tmp/zero-kbd-stage
ssh wuxiu@192.168.1.134 "cd /tmp/zero-kbd-stage && python3 -m unittest discover -s tests -v && sh -n src/zero-kbd-gadget"
```

Expected: Zero 上同样 27 tests PASS，Shell 语法检查退出码 0。

### Task 6: 安装文件但暂不重启

**Files:**
- Install: `/usr/local/lib/zero-kbd/keymap.py`
- Install: `/usr/local/lib/zero-kbd/service.py`
- Install: `/usr/local/bin/kbdctl`
- Install: `/usr/local/sbin/zero-kbd-gadget`
- Install: `/etc/modules-load.d/zero-kbd.conf`
- Install: `/etc/systemd/system/zero-kbd-gadget.service`
- Install: `/etc/systemd/system/zero-kbd.service`

- [ ] **Step 1: 再确认系统无未配置包且 v7 内核完整**

Run:

```bash
sudo dpkg --audit
sudo apt-get check
sudo dpkg -V linux-image-6.18.39+rpt-rpi-v7
sudo rpi-usb-gadget status
```

Expected: 前三条无错误且 `dpkg --audit`/`dpkg -V` 无输出；Gadget mode 为 off。任一不符立即停止。

- [ ] **Step 2: 使用 `install` 原子复制文件**

```bash
sudo install -d -m 0755 /usr/local/lib/zero-kbd
sudo install -m 0644 /tmp/zero-kbd-stage/src/keymap.py /usr/local/lib/zero-kbd/keymap.py
sudo install -m 0644 /tmp/zero-kbd-stage/src/service.py /usr/local/lib/zero-kbd/service.py
sudo install -m 0755 /tmp/zero-kbd-stage/src/kbdctl /usr/local/bin/kbdctl
sudo install -m 0755 /tmp/zero-kbd-stage/src/zero-kbd-gadget /usr/local/sbin/zero-kbd-gadget
sudo install -m 0644 /tmp/zero-kbd-stage/config/zero-kbd.modules.conf /etc/modules-load.d/zero-kbd.conf
sudo install -m 0644 /tmp/zero-kbd-stage/systemd/zero-kbd-gadget.service /etc/systemd/system/zero-kbd-gadget.service
sudo install -m 0644 /tmp/zero-kbd-stage/systemd/zero-kbd.service /etc/systemd/system/zero-kbd.service
```

- [ ] **Step 3: 比较上传源文件与安装文件哈希**

分别对七个源/目标文件执行 `sha256sum`。每一对必须完全一致；若出现任何不一致，停止且不修改启动配置、不重启。

- [ ] **Step 4: 验证 systemd 单元**

Run:

```bash
sudo systemd-analyze verify /etc/systemd/system/zero-kbd-gadget.service /etc/systemd/system/zero-kbd.service
```

Expected: 退出码 0，无与这两个单元相关的错误。

### Task 7: 安全启用 `dwc2` 外设模式

**Files:**
- Modify: `/boot/firmware/config.txt`
- Backup: `/boot/firmware/config.txt.zero-kbd-backup-20260828`

- [ ] **Step 1: 下载当前启动配置到工作区**

Run:

```powershell
scp wuxiu@192.168.1.134:/boot/firmware/config.txt work/zero-kbd/remote-config.txt
```

- [ ] **Step 2: 用 `apply_patch` 在现有 `[all]` 末尾追加**

```ini

# Zero USB HID keyboard gadget
dtoverlay=dwc2,dr_mode=peripheral
```

不得改动 `[cm4]` 的 `otg_mode=1` 或 `[cm5]` 的 host 配置，因为它们不适用于 Zero 2 W。

- [ ] **Step 3: 上传、审查差异并安装**

```powershell
scp work/zero-kbd/remote-config.txt wuxiu@192.168.1.134:/tmp/config.txt.zero-kbd
```

Remote verification:

```bash
diff -u /boot/firmware/config.txt /tmp/config.txt.zero-kbd
stat -c '%a %U %G' /boot/firmware/config.txt
test ! -e /boot/firmware/config.txt.zero-kbd-backup-20260828
sudo cp --preserve=mode,ownership,timestamps /boot/firmware/config.txt /boot/firmware/config.txt.zero-kbd-backup-20260828
sudo cp /tmp/config.txt.zero-kbd /boot/firmware/config.txt
stat -c '%a %U %G' /boot/firmware/config.txt /boot/firmware/config.txt.zero-kbd-backup-20260828
```

Expected diff: 只新增注释和一条 `dtoverlay=dwc2,dr_mode=peripheral`；复制前后配置文件的权限、属主和属组不变。若固定名称的备份已存在，`test` 会失败，此时停止并人工核对，绝不覆盖旧备份。

- [ ] **Step 4: 启用服务但暂不启动**

```bash
sudo systemctl daemon-reload
sudo systemctl enable zero-kbd-gadget.service zero-kbd.service
```

Expected: 两个单元 enabled；因为当前 UDC 仍为空，不手动 start。

- [ ] **Step 5: 重启前门禁**

必须同时满足：

1. 七个安装文件哈希与 `/tmp/zero-kbd-stage` 一致。
2. `/boot/firmware/config.txt` 重新读取内容与上传文件哈希一致。
3. `sudo dpkg -V linux-image-6.18.39+rpt-rpi-v7` 无输出。
4. `vcgencmd get_throttled` 为 `throttled=0x0`。

任一失败：恢复备份配置、disable 两个服务、停止且不重启。

### Task 8: 重启后服务验收

- [ ] **Step 1: 执行一次受控重启并等待 SSH 恢复**

Run: `sudo systemctl reboot`

重启后重新连接 `wuxiu@192.168.1.134`；不循环快速重启。

- [ ] **Step 2: 验证 Gadget 与服务**

```bash
uname -a
ls -la /sys/class/udc
systemctl --no-pager --full status zero-kbd-gadget.service zero-kbd.service
test -c /dev/hidg0
stat -c '%F %a %U %G' /run/zero-kbd.sock
```

Expected:

- UDC 至少一个条目。
- 两个服务 active。
- `/dev/hidg0` 是字符设备。
- Socket 权限 `660`、属主 root、属组 wuxiu。

- [ ] **Step 3: 验证错误路径而不发送按键**

在目标 USB 主机未连接时执行：

```bash
kbdctl press NOT_A_KEY
```

Expected: 非零退出码并显示“未知按键”；服务保持 active，日志无崩溃。

- [ ] **Step 4: 再次执行包与文件校验**

```bash
sudo dpkg --audit
sudo apt-get check
sudo dpkg -V linux-image-6.18.39+rpt-rpi-v7
```

并重新核对七个安装文件 SHA-256。任何不一致都记录并停止，不进入真实键盘测试。

### Task 9: 真实 Windows/BIOS 验收

- [ ] **Step 1: 正确连接 USB**

默认只用靠近 HDMI 的 USB 数据口连接目标电脑或有供电能力的 USB Hub，由这一条连接同时供电和传输数据。不要同时连接 PWR IN 独立电源与普通带 5V 的 USB 数据线，以免两路 5V 并联。若必须独立供电，只能使用已确认 VBUS 物理隔离的数据线/方案。确认 Windows 设备管理器出现标准 HID Keyboard。

- [ ] **Step 2: 在安全文本窗口测试输入**

用户先打开记事本并聚焦空白文档，然后执行：

```bash
kbdctl type "hello world"
kbdctl press ENTER
kbdctl type "ABC 123 !@#"
```

Expected: 文本与换行完全一致，无重复键、漏键、卡住的 Shift/Ctrl/Alt。

- [ ] **Step 3: 测试功能键但不触发破坏性组合键**

在用户确认目标程序允许的情况下执行 `kbdctl press F2` 和 `kbdctl press DEL`。`kbdctl combo CTRL ALT DELETE` 只验证命令构造和 HID 报告；除非用户当场明确授权，不向真实 Windows 主机发送，以免触发安全界面或重启流程。

- [ ] **Step 4: 完成记录**

保存以下已验证事实：系统型号、UDC 名称、服务状态、安装文件哈希、实际成功命令、尚未验证项。不得把“命令返回 ok”写成“目标电脑已收到”，真实输入必须由目标屏幕确认。

## 回滚

如果服务阻止启动或 Gadget 配置失败，通过 Wi-Fi SSH 执行：

```bash
sudo systemctl disable --now zero-kbd.service zero-kbd-gadget.service
sudo cp /boot/firmware/config.txt.zero-kbd-backup-20260828 /boot/firmware/config.txt
sudo systemctl daemon-reload
```

然后仅在 `/boot/firmware/config.txt` 与 v7 内核校验通过时重启。不要删除 `rpi-usb-gadget`、内核包或其他系统组件。
