from __future__ import annotations

from copy import deepcopy
from typing import Any


class PlanError(ValueError):
    pass


TOP_LEVEL_FIELDS = {
    "page_type",
    "visible_text",
    "focus",
    "confidence",
    "goal",
    "expected_change",
    "risk",
    "actions",
}
PAGE_TYPES = {
    "bios",
    "boot_menu",
    "installer",
    "os",
    "terminal",
    "error",
    "black",
    "unknown",
}
RISKS = {"low", "medium", "high"}
ACTION_FIELDS = {
    "press": {"kind", "keys"},
    "combo": {"kind", "keys"},
    "type": {"kind", "text"},
    "mouse_move": {"kind", "mode", "x", "y"},
    "mouse_click": {"kind", "button"},
    "mouse_scroll": {"kind", "amount"},
    "select_windows_iso": {"kind"},
    "select_ubuntu_iso": {"kind"},
    "activate_network": {"kind", "target"},
    "activate_safe_keyboard": {"kind"},
    "release_all": {"kind"},
}
HIGH_RISK_KINDS = {
    "select_windows_iso",
    "select_ubuntu_iso",
    "activate_network",
    "type",
}
HIGH_RISK_SEMANTICS = (
    "安装",
    "分区",
    "格式化",
    "擦除",
    "删除",
    "重置",
    "写盘",
    "install",
    "partition",
    "format",
    "erase",
    "delete",
    "factory reset",
    "write disk",
)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_keys(value: object, minimum: int, maximum: int) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise PlanError("按键数量不符合协议")
    if any(not isinstance(key, str) or len(key) > 24 for key in value):
        raise PlanError("按键名称不符合协议")
    return value


def _validate_action(action: object) -> dict[str, Any]:
    if not isinstance(action, dict):
        raise PlanError("动作必须是对象")
    kind = action.get("kind")
    if not isinstance(kind, str) or kind not in ACTION_FIELDS:
        raise PlanError(f"未知动作: {kind!r}")
    if set(action) != ACTION_FIELDS[kind]:
        raise PlanError(f"动作字段不符合协议: {kind}")

    if kind == "press":
        _validate_keys(action["keys"], 1, 1)
    elif kind == "combo":
        _validate_keys(action["keys"], 1, 6)
    elif kind == "type":
        text = action["text"]
        if not isinstance(text, str) or len(text) > 1024 or not text.isascii():
            raise PlanError("输入文本必须是最多 1024 个 ASCII 字符")
    elif kind == "mouse_move":
        if action["mode"] not in {"relative", "absolute"}:
            raise PlanError("鼠标移动模式不符合协议")
        for name in ("x", "y"):
            value = action[name]
            if not _is_int(value) or not -32767 <= value <= 32767:
                raise PlanError("鼠标坐标不符合协议")
    elif kind == "mouse_click":
        if action["button"] not in {"left", "right", "middle"}:
            raise PlanError("鼠标按钮不符合协议")
    elif kind == "mouse_scroll":
        amount = action["amount"]
        if not _is_int(amount) or not -127 <= amount <= 127:
            raise PlanError("滚轮数值不符合协议")
    elif kind == "activate_network":
        if action["target"] not in {"windows", "linux"}:
            raise PlanError("网络目标不符合协议")
    return action


def _effective_risk(
    actions: list[dict[str, Any]],
    proposed: object,
    page_type: str,
    goal: str,
    expected_change: str,
) -> str:
    if any(action["kind"] in HIGH_RISK_KINDS for action in actions):
        return "high"
    if page_type in {"bios", "boot_menu", "installer"} and any(
        action["kind"] == "mouse_click" for action in actions
    ):
        return "high"
    for action in actions:
        if action["kind"] == "press" and action["keys"][0].upper() == "ENTER":
            return "high"
        if action["kind"] == "combo":
            keys = {key.upper() for key in action["keys"]}
            if {"CTRL", "ALT", "DELETE"}.issubset(keys):
                return "high"
    semantics = f"{goal}\n{expected_change}".casefold()
    if any(marker in semantics for marker in HIGH_RISK_SEMANTICS):
        return "high"
    if page_type == "bios" and any(
        marker in semantics
        for marker in ("保存", "写入", "save", "apply changes", "write settings")
    ):
        return "high"
    return proposed if proposed in RISKS else "high"


def validate_analysis(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != TOP_LEVEL_FIELDS:
        raise PlanError("顶层字段不符合视觉分析协议")

    page_type = value["page_type"]
    if not isinstance(page_type, str) or page_type not in PAGE_TYPES:
        raise PlanError("页面类型不符合协议")
    visible_text = value["visible_text"]
    if not isinstance(visible_text, list) or any(
        not isinstance(item, str) for item in visible_text
    ):
        raise PlanError("可见文字必须是字符串数组")
    for name in ("focus", "goal", "expected_change"):
        if not isinstance(value[name], str):
            raise PlanError(f"{name} 必须是字符串")
    confidence = value["confidence"]
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not 0 <= confidence <= 1
    ):
        raise PlanError("confidence 必须是 0 到 1 的数字")
    actions_value = value["actions"]
    if not isinstance(actions_value, list):
        raise PlanError("actions 必须是数组")
    if len(actions_value) > 32:
        raise PlanError("动作最多 32 项")
    actions = [_validate_action(action) for action in actions_value]
    risk = value["risk"]
    if not isinstance(risk, str) or risk not in RISKS:
        raise PlanError("risk 必须是 low、medium 或 high")

    result = deepcopy(value)
    result["risk"] = _effective_risk(
        actions,
        risk,
        page_type,
        value["goal"],
        value["expected_change"],
    )
    if confidence < 0.65 or page_type in {"black", "unknown"}:
        result["actions"] = []
    return result
