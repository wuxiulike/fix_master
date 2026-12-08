"""KVM 抽象层：数据模型、坐标换算、后端接口。"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

PROFILES = ("boot-ubuntu", "boot-windows", "runtime", "safe")
KEY_ALIASES = {"RETURN": "ENTER", "ESCAPE": "ESC", "DEL": "DELETE", "CONTROL": "CTRL", "SPACEBAR": "SPACE",
               "PGUP": "PAGEUP", "PGDN": "PAGEDOWN"}
_KEY_RE = re.compile(r"^[A-Z0-9_]{1,16}$")


def normalize_key(key: str) -> str:
    k = (key or "").strip().upper().replace(" ", "_")
    k = KEY_ALIASES.get(k, k)
    if not _KEY_RE.match(k):
        raise ValueError(f"非法按键名: {key!r}")
    return k


def split_combo(value: str | list[str]) -> list[str]:
    parts = value if isinstance(value, list) else re.split(r"[+\s,]+", value.strip())
    keys = [normalize_key(p) for p in parts if p]
    if not keys:
        raise ValueError("组合键为空")
    return keys


def pixel_to_hid_abs(x: float, y: float, width: int, height: int) -> tuple[int, int]:
    """帧像素 → HID 绝对坐标 (0–32767)，公式见 operations.md。"""
    ax = round(x * 32767 / max(width - 1, 1))
    ay = round(y * 32767 / max(height - 1, 1))
    return max(0, min(32767, ax)), max(0, min(32767, ay))


@dataclass
class FrameData:
    jpeg_bytes: bytes
    width: int
    height: int
    timestamp: float
    source: str
    scene: str = ""
    png_bytes: bytes | None = None
    seq: int = 0


class SystemStatus(BaseModel):
    connected: bool = False
    mode: str = "mock"
    host: str = ""
    boot_id: str = ""
    boot_id_changed: bool = False
    udc_state: str = ""
    usb_links: list[str] = Field(default_factory=list)
    hdmi_signal: bool = False
    hdmi_resolution: str = ""
    hdmi_fps: float = 0.0
    profile: str = ""
    generation: int | None = None
    iso_file: str = ""
    iso_ro: bool | None = None
    edid_720p_active: bool = False
    ami_minimal_usb: bool = False
    scene: str = ""
    error: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)


class ActionResult(BaseModel):
    ok: bool = True
    message: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


class KVMBackend(ABC):
    name = "base"

    @abstractmethod
    async def connect(self) -> ActionResult: ...

    @abstractmethod
    async def disconnect(self) -> None: ...

    @abstractmethod
    async def get_status(self) -> SystemStatus: ...

    @abstractmethod
    async def capture_frame(self) -> FrameData: ...

    @abstractmethod
    async def key_press(self, key: str) -> ActionResult: ...

    @abstractmethod
    async def key_combo(self, keys: list[str]) -> ActionResult: ...

    @abstractmethod
    async def type_text(self, text: str) -> ActionResult: ...

    @abstractmethod
    async def secret_type(self, secret: str) -> ActionResult: ...

    @abstractmethod
    async def mouse_move(self, x: int, y: int, width: int, height: int, allow_rel_fallback: bool = False) -> ActionResult: ...

    @abstractmethod
    async def mouse_move_relative(self, dx: int, dy: int) -> ActionResult: ...

    @abstractmethod
    async def mouse_click(self, button: str, x: int | None, y: int | None, width: int, height: int,
                          double: bool = False, allow_rel_fallback: bool = False) -> ActionResult: ...

    @abstractmethod
    async def mouse_scroll(self, amount: int) -> ActionResult: ...

    @abstractmethod
    async def gamepad_state(self, buttons: int, lx: int, ly: int, rx: int, ry: int) -> ActionResult: ...

    @abstractmethod
    async def gamepad_release(self) -> ActionResult: ...

    @abstractmethod
    async def boot_entry(self, key: str = "DELETE", trigger: str = "none", duration_ms: int = 18000,
                         interval_ms: int = 250, delay_ms: int = 0) -> ActionResult: ...

    @abstractmethod
    async def set_profile(self, profile: str) -> ActionResult: ...

    @abstractmethod
    async def toggle_ami_minimal_usb(self, enable: bool) -> ActionResult: ...

    @abstractmethod
    async def apply_720p_edid(self, enable: bool) -> ActionResult: ...

    @abstractmethod
    async def deploy_live_tap(self) -> ActionResult: ...

    @abstractmethod
    async def run_live_tap(self, x: int, y: int) -> ActionResult: ...

    @abstractmethod
    async def run_diagnostic(self, command_id: str) -> ActionResult: ...


DIAGNOSTIC_IDS = ("pi_health", "usb_gadget", "hdmi_timings", "iso_list", "pi_dmesg_usb")

GAMEPAD_BUTTONS: dict[str, int] = {
    "A": 0, "B": 1, "X": 2, "Y": 3,
    "LB": 4, "RB": 5, "LT": 6, "RT": 7,
    "VIEW": 8, "MENU": 9, "LS": 10, "RS": 11,
    "UP": 12, "DOWN": 13, "LEFT": 14, "RIGHT": 15,
    "XBOX": 16,
}


def gamepad_mask(names: list[str]) -> int:
    mask = 0
    for n in names:
        k = n.strip().upper()
        if k not in GAMEPAD_BUTTONS:
            raise ValueError(f"未知手柄按键: {n!r}")
        mask |= 1 << GAMEPAD_BUTTONS[k]
    return mask
