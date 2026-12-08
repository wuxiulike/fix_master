"""Agent 工具定义与执行。"""
from __future__ import annotations

import asyncio
from typing import Any

from ..kvm.base import DIAGNOSTIC_IDS, GAMEPAD_BUTTONS, PROFILES, gamepad_mask
from ..kvm.manager import KVMManager


def _fn(name: str, desc: str, props: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props or {}, "required": required or []}}}


TOOL_SCHEMAS: list[dict] = [
    _fn("capture_screen", "抓取一帧最新的目标机 HDMI 画面并观察。"),
    _fn("mouse_click", "在画面像素坐标点击。", {
        "x": {"type": "integer"}, "y": {"type": "integer"},
        "button": {"type": "string", "enum": ["left", "right", "middle"]}, "double": {"type": "boolean"}}, ["x", "y"]),
    _fn("mouse_move", "移动鼠标到画面像素坐标。", {"x": {"type": "integer"}, "y": {"type": "integer"}}, ["x", "y"]),
    _fn("mouse_move_relative", "相对移动鼠标指针（dx, dy 像素位移；微调光标位置或绝对鼠标不准时使用）。",
        {"dx": {"type": "integer"}, "dy": {"type": "integer"}}, ["dx", "dy"]),
    _fn("mouse_scroll", "滚动鼠标滚轮（正数向上，负数向下）。", {"amount": {"type": "integer"}}, ["amount"]),
    _fn("gamepad_input", "操作虚拟 Xbox USB 手柄（适合 GTA6 / Xbox 串流）。摇杆 -1.0..1.0（ly=-1 向前，lx=1 向右，rx=1 视角右转）。关键：走路/奔跑/开车时请设 keep_holding=true（持续按住不松手，边走边看下一帧，角色不会走两步就停！）；只需点按（如按 Y 上车、A 确认）时设 keep_holding=false 和 duration_ms；想停下时设 release=true。", {
        "buttons": {"type": "array", "items": {"type": "string", "enum": list(GAMEPAD_BUTTONS.keys())}},
        "lx": {"type": "number"}, "ly": {"type": "number"},
        "rx": {"type": "number"}, "ry": {"type": "number"},
        "duration_ms": {"type": "integer"},
        "keep_holding": {"type": "boolean"},
        "release": {"type": "boolean"}}, []),
    _fn("gamepad_sequence", "一次连续执行 2-6 个手柄动作序列（减少思考等待，适合连续转向+移动+按键组合）。可设 keep_last=true 在最后一步结束后保持按住不松手。", {
        "steps": {"type": "array", "items": {"type": "object", "properties": {
            "buttons": {"type": "array", "items": {"type": "string", "enum": list(GAMEPAD_BUTTONS.keys())}},
            "lx": {"type": "number"}, "ly": {"type": "number"},
            "rx": {"type": "number"}, "ry": {"type": "number"},
            "duration_ms": {"type": "integer"}}}},
        "keep_last": {"type": "boolean"}}, ["steps"]),
    _fn("key_press", "按下单个按键（支持 count 连按 1-20 次，例如 BIOS 光标下移 4 行直接传 key='DOWN', count=4，一次走完再截图核对，大幅提速）。常用键：ENTER DELETE ESC TAB UP DOWN LEFT RIGHT SPACE BACKSPACE F2 F10 F12 W A S D。", {
        "key": {"type": "string"},
        "count": {"type": "integer", "description": "连续按键次数（默认 1，范围 1-20）"},
        "interval_ms": {"type": "integer", "description": "连按间隔毫秒（默认 120，范围 40-500）"}}, ["key"]),
    _fn("key_sequence", "依次按下多个导航按键（最多 15 个，例如 ['RIGHT','RIGHT','DOWN','DOWN']，适合 BIOS/菜单快速移动，减少往返截图；涉及写盘/重启/启动项的 ENTER 建议先移动到位看图确认后再按）。", {
        "keys": {"type": "array", "items": {"type": "string"}},
        "interval_ms": {"type": "integer", "description": "每键间隔毫秒（默认 140，范围 40-1000）"}}, ["keys"]),
    _fn("key_combo", "按下组合键，如 [\"CTRL\",\"ALT\",\"T\"]。", {"keys": {"type": "array", "items": {"type": "string"}}}, ["keys"]),
    _fn("type_text", "输入非机密文本（不可用于密码）。", {"text": {"type": "string"}, "press_enter": {"type": "boolean"}}, ["text"]),
    _fn("wait_seconds", "等待若干秒（0.5–15）后再观察，用于开机、安装、动画。", {"seconds": {"type": "number"}}, ["seconds"]),
    _fn("get_hardware_status", "读取树莓派状态：boot_id、USB UDC、HDMI 时序、ISO 挂载。"),
    _fn("run_diagnostic", f"运行只读诊断，可选: {', '.join(DIAGNOSTIC_IDS)}。", {"command_id": {"type": "string", "enum": list(DIAGNOSTIC_IDS)}}, ["command_id"]),
    _fn("mount_iso_profile", "切换 USB profile（挂载/卸载安装镜像）。高风险，需人工批准。",
        {"profile": {"type": "string", "enum": list(PROFILES)}}, ["profile"]),
    _fn("enter_bios_burst", "在目标机重启窗口连按 BIOS 入口键。confirm_usb_reset 为高风险。", {
        "key": {"type": "string"}, "trigger": {"type": "string", "enum": ["none", "confirm_usb_reset"]},
        "duration_ms": {"type": "integer"}}, ["key"]),
    _fn("toggle_ami_minimal_usb", "AMI 看不到虚拟 U 盘时，临时移除额外鼠标 HID 只保留键盘+ISO。高风险。", {"enable": {"type": "boolean"}}, ["enable"]),
    _fn("toggle_720p_edid", "HDMI 超宽/超规格采集失败时临时限制为 720p EDID。高风险。", {"enable": {"type": "boolean"}}, ["enable"]),
    _fn("run_live_tap", "在 Ubuntu Live（1280x720）里用临时触控脚本点击坐标，键盘无法推进界面时使用。", {"x": {"type": "integer"}, "y": {"type": "integer"}}, ["x", "y"]),
    _fn("request_user_input", "暂停并请求操作员处理：输入密码或确认整盘清除等。", {
        "reason": {"type": "string"}, "is_password": {"type": "boolean"}}, ["reason"]),
]

HIGH_RISK = {"mount_iso_profile", "toggle_ami_minimal_usb", "toggle_720p_edid"}


def is_high_risk(name: str, args: dict) -> bool:
    if name in HIGH_RISK:
        return True
    return name == "enter_bios_burst" and args.get("trigger") == "confirm_usb_reset"


def describe_call(name: str, args: dict) -> str:
    return {
        "mount_iso_profile": f"切换 USB profile 为 {args.get('profile')}（重建 USB 设备，目标机会重新枚举）",
        "enter_bios_burst": f"在重启窗口连按 {args.get('key')} 进入 BIOS（USB 重置触发）",
        "toggle_ami_minimal_usb": ("启用" if args.get("enable") else "恢复") + " AMI 精简 USB（会解绑/重绑 USB gadget）",
        "toggle_720p_edid": ("应用" if args.get("enable") else "恢复") + " 720p EDID（HDMI 将重新协商）",
    }.get(name, name)


class ToolExecutor:
    def __init__(self, manager: KVMManager):
        self.m = manager

    async def execute(self, name: str, args: dict[str, Any]) -> str:
        m = self.m
        src = "agent"
        try:
            if name == "capture_screen":
                fr = await m.fresh_frame()
                return f"已抓取画面 {fr.width}x{fr.height}（见下方观察）"
            if name == "mouse_click":
                self._check_xy(args)
                r = await m.do_mouse_click(args["x"], args["y"], args.get("button", "left"), bool(args.get("double")), src)
            elif name == "mouse_move":
                self._check_xy(args)
                r = await m.do_mouse_move(args["x"], args["y"], src)
            elif name == "mouse_move_relative":
                r = await m.do_mouse_relative(int(args["dx"]), int(args["dy"]), src)
            elif name == "mouse_scroll":
                r = await m.do_mouse_scroll(int(args["amount"]), src)
            elif name == "gamepad_input":
                if args.get("release"):
                    r = await m.do_gamepad_release(src)
                    return ("成功：" if r.ok else "失败：") + r.message
                btns = args.get("buttons") or []
                mask = gamepad_mask(btns)
                scale = lambda v: max(-32767, min(32767, round(float(v or 0.0) * 32767)))
                lx, ly = scale(args.get("lx", 0)), scale(args.get("ly", 0))
                rx, ry = scale(args.get("rx", 0)), scale(args.get("ry", 0))
                keep = bool(args.get("keep_holding", False))
                r = await m.do_gamepad_state(mask, lx, ly, rx, ry, src)
                if not r.ok:
                    return "失败：" + r.message
                tag = ",".join(btns) or "摇杆"
                if keep:
                    hold_ms = max(0, min(1500, int(args.get("duration_ms", 250))))
                    m._overlay("key", f"🎮 持续 {tag}", src)
                    if hold_ms:
                        await asyncio.sleep(hold_ms / 1000)
                    return f"成功：已持续保持手柄状态（{tag}，未松手）"
                dur = max(50, min(3000, int(args.get("duration_ms", 500))))
                m._overlay("key", f"🎮 {tag} ({dur}ms)", src)
                await asyncio.sleep(dur / 1000)
                r = await m.do_gamepad_release(src)
                return ("成功：" if r.ok else "失败：") + (f"已执行手柄操作 ({dur}ms)" if r.ok else r.message)
            elif name == "gamepad_sequence":
                steps = args.get("steps") or []
                if not isinstance(steps, list) or not steps:
                    return "错误：steps 不能为空"
                scale = lambda v: max(-32767, min(32767, round(float(v or 0.0) * 32767)))
                total_ms = 0
                for idx, st in enumerate(steps[:8]):
                    btns = st.get("buttons") or []
                    mask = gamepad_mask(btns)
                    r = await m.do_gamepad_state(mask, scale(st.get("lx", 0)), scale(st.get("ly", 0)),
                                                 scale(st.get("rx", 0)), scale(st.get("ry", 0)), src)
                    if not r.ok:
                        await m.do_gamepad_release(src)
                        return "失败：" + r.message
                    dur = max(50, min(3000, int(st.get("duration_ms", 400))))
                    total_ms += dur
                    m._overlay("key", f"🎮 序列 {idx + 1}/{min(len(steps), 8)} ({dur}ms)", src)
                    await asyncio.sleep(dur / 1000)
                keep_last = bool(args.get("keep_last", False))
                if not keep_last:
                    await m.do_gamepad_release(src)
                return f"成功：已执行 {min(len(steps), 8)} 步手柄序列（共 {total_ms}ms{'，保持最后状态' if keep_last else ''}）"
            elif name == "key_press":
                cnt = max(1, min(20, int(args.get("count", 1))))
                gap = max(40, min(500, int(args.get("interval_ms", 120))))
                for i in range(cnt):
                    r = await m.do_key(args["key"], src)
                    if not r.ok:
                        break
                    if i + 1 < cnt:
                        await asyncio.sleep(gap / 1000)
                if r.ok and cnt > 1:
                    r.message = f"已连按 {args['key'].upper()} ×{cnt}"
            elif name == "key_sequence":
                ks = args.get("keys") or []
                if not isinstance(ks, list) or not ks:
                    return "错误：keys 不能为空"
                ks = ks[:15]
                gap = max(40, min(1000, int(args.get("interval_ms", 140))))
                done_keys: list[str] = []
                for i, k in enumerate(ks):
                    r = await m.do_key(str(k), src)
                    if not r.ok:
                        break
                    done_keys.append(str(k).upper())
                    if i + 1 < len(ks):
                        await asyncio.sleep(gap / 1000)
                if r.ok:
                    r.message = f"已依次按键 ({len(done_keys)}): {' → '.join(done_keys)}"
            elif name == "key_combo":
                r = await m.do_combo(args["keys"], src)
            elif name == "type_text":
                r = await m.do_type(str(args["text"]), src)
                if r.ok and args.get("press_enter"):
                    r = await m.do_key("ENTER", src)
            elif name == "wait_seconds":
                s = max(0.5, min(15.0, float(args.get("seconds", 1))))
                await asyncio.sleep(s)
                return f"已等待 {s} 秒"
            elif name == "get_hardware_status":
                st = await m.refresh_status()
                return st.model_dump_json(exclude={"raw"})
            elif name == "run_diagnostic":
                r = await m._need().run_diagnostic(args["command_id"])
            elif name == "mount_iso_profile":
                r = await m._need().set_profile(args["profile"])
            elif name == "enter_bios_burst":
                r = await m._need().boot_entry(args.get("key", "DELETE"), args.get("trigger", "none"),
                                               int(args.get("duration_ms", 18000)))
            elif name == "toggle_ami_minimal_usb":
                r = await m._need().toggle_ami_minimal_usb(bool(args["enable"]))
            elif name == "toggle_720p_edid":
                r = await m._need().apply_720p_edid(bool(args["enable"]))
            elif name == "run_live_tap":
                self._check_xy(args)
                r = await m._need().run_live_tap(args["x"], args["y"])
            else:
                return f"错误：未知工具 {name}"
        except (KeyError, ValueError, TypeError) as e:
            return f"错误：参数无效 ({e})"
        except Exception as e:  # noqa: BLE001
            return f"错误：{type(e).__name__}: {e}"
        await asyncio.sleep(m.store.config.safety.action_settle_ms / 1000)
        return ("成功：" if r.ok else "失败：") + r.message

    def _check_xy(self, args: dict) -> None:
        w, h = self.m.frame_size
        x, y = int(args["x"]), int(args["y"])
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError(f"坐标 ({x},{y}) 超出画面 {w}x{h}")
        args["x"], args["y"] = x, y
