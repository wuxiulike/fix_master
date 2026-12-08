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
