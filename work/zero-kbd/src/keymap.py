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
