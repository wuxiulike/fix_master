"""AI Agent 引擎：对话、自主循环、双引擎视觉、人工批准、急停。"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import time
import uuid
from datetime import datetime
from typing import Any

from openai import AsyncOpenAI
from PIL import Image

from ..config import ConfigStore
from ..kvm.manager import KVMManager
from .skill_loader import build_system_prompt
from .tools import TOOL_SCHEMAS, ToolExecutor, describe_call, is_high_risk

log = logging.getLogger("zerokvm.agent")
MAX_HISTORY = 80
APPROVAL_TIMEOUT = 300

VISION_PROMPT = (
    "这是目标电脑的屏幕截图，分辨率 {w}x{h} 像素。请用简体中文输出：\n"
    "1) 当前所处的界面/阶段；\n2) 画面中的关键可见文字；\n"
    "3) 所有可点击/可操作控件及其中心像素坐标，格式「控件名 (x, y)」，坐标必须是该分辨率下的像素坐标；\n"
    "4) 当前焦点/选中项；\n5) 任何报错或异常。保持简洁、准确，不要猜测看不清的内容。")


class AgentEngine:
    def __init__(self, manager: KVMManager, store: ConfigStore):
        self.m = manager
        self.store = store
        self.executor = ToolExecutor(manager)
        self.history: list[dict] = []
        self.transcript: list[dict] = []
        self.subscribers: set[asyncio.Queue] = set()
        self.task: asyncio.Task | None = None
        self.state = "idle"
        self.pending: dict[str, asyncio.Future] = {}
        self.mode = "install"
        self._last_thumb: bytes | None = None
        self._recent_sigs: list[str] = []
        manager.estop_hooks.append(self.stop)

    # ---------------- 事件 ----------------
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subscribers.discard(q)

    def emit(self, event: dict, keep: bool = True) -> None:
        event = {"ts": time.time(), **event}
        if keep:
            self.transcript.append(event)
            self.transcript = self.transcript[-500:]
        for q in list(self.subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass

    def _set_state(self, state: str) -> None:
        self.state = state
        self.emit({"type": "state", "state": state}, keep=False)

    def snapshot(self) -> dict:
        return {"type": "sync", "state": self.state, "mode": self.mode,
                "events": [e for e in self.transcript if e["type"] != "state"]}

    # ---------------- 客户端 ----------------
    def _client(self, kind: str) -> AsyncOpenAI:
        c = self.store.config
        if kind == "vision":
            return AsyncOpenAI(base_url=c.vision.base_url, api_key=c.vision.api_key or "none", timeout=c.vision.timeout_sec)
        return AsyncOpenAI(base_url=c.llm.base_url, api_key=c.llm.api_key or "none", timeout=c.llm.timeout_sec)

    # ---------------- 启动/停止 ----------------
    @property
    def running(self) -> bool:
        return bool(self.task and not self.task.done())

    async def start(self, message: str, mode: str | None = None, attach_frame: bool = True, auto_loop: bool = False,
                    max_steps: int | None = None, step_interval_ms: int = 800) -> bool:
        if self.running:
            return False
        self.mode = mode or self.store.config.active_mode
        self.task = asyncio.create_task(self._run(message, attach_frame, auto_loop, max_steps, step_interval_ms))
        return True

    async def stop(self) -> None:
        for fut in list(self.pending.values()):
            if not fut.done():
                fut.set_result(False)
        t = self.task
        if t and not t.done():
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

    async def reset(self) -> None:
        await self.stop()
        self.history.clear()
        self.transcript.clear()
        self.emit({"type": "reset"}, keep=False)

    def approve(self, approval_id: str, approved: bool) -> bool:
        fut = self.pending.get(approval_id)
        if not fut or fut.done():
            return False
        fut.set_result(bool(approved))
        return True

    # ---------------- 主循环 ----------------
    async def _run(self, message: str, attach_frame: bool, auto_loop: bool, max_steps: int | None, interval_ms: int) -> None:
        cfg = self.store.config
        self._set_state("running")
        self._last_thumb = None
        self._recent_sigs = []
        reason = "完成"
        try:
            if not cfg.llm.api_key and cfg.llm.provider != "ollama":
                self.emit({"type": "error", "message": "尚未配置大模型 API Key，请点击右上角「系统配置」填写。"})
                reason = "未配置"
                return
            self.history.append({"role": "user", "content": message})
            self.emit({"type": "user_message", "text": message})
            rounds = min(max_steps or cfg.llm.max_steps, 300) if auto_loop else 3
            for step in range(rounds):
                self.emit({"type": "step_progress", "step": step + 1, "total": rounds, "auto": auto_loop}, keep=False)
                if attach_frame or auto_loop:
                    await self._observe()
                content, reasoning, calls = await self._call_llm()
                msg: dict[str, Any] = {"role": "assistant", "content": content or ""}
                if calls:
                    if reasoning:
                        msg["reasoning_content"] = reasoning
                    msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                          "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}} for c in calls]
                self.history.append(msg)
                if not calls:
                    break
                paused = False
                for c in calls:
                    sig = f"{c['name']}:{c.get('arguments', '')}"
                    self._recent_sigs.append(sig)
                    self._recent_sigs = self._recent_sigs[-4:]
                    result = await self._exec_tool(c)
                    self.history.append({"role": "tool", "tool_call_id": c["id"], "content": result})
                    if c["name"] == "request_user_input":
                        paused = True
                if paused:
                    reason = "等待用户"
                    break
                if auto_loop:
                    await asyncio.sleep(max(0, interval_ms) / 1000)
            else:
                reason = "达到最大步数"
                self.emit({"type": "notice", "message": f"已达到最大步数 {rounds}，已暂停。可继续发送指令。"})
        except asyncio.CancelledError:
            reason = "已停止"
            self.emit({"type": "notice", "message": "已停止"})
        except Exception as e:  # noqa: BLE001
            log.exception("agent run failed")
            reason = "出错"
            self.emit({"type": "error", "message": self._explain_error(e)})
        finally:
            if self.mode == "gaming":
                try:
                    await self.m.do_gamepad_release("agent")
                except Exception:  # noqa: BLE001
                    pass
            self._repair_history()
            self._trim_history()
            self._set_state("idle")
            self.emit({"type": "done", "reason": reason}, keep=False)

    @staticmethod
    def _explain_error(e: Exception) -> str:
        s = f"{type(e).__name__}: {e}"
        if "401" in s or "Authentication" in s:
            return "API Key 无效或已过期（401）。请在系统配置中检查。"
        if "image" in s.lower() and "400" in s:
            return "该模型不支持图片输入（400）。请在系统配置关闭「支持视觉」，并启用视觉助手模型。"
        return s[:400]

    def _repair_history(self) -> None:
        for i in range(len(self.history) - 1, -1, -1):
            m = self.history[i]
            if m.get("role") == "assistant" and m.get("tool_calls"):
                answered = {x.get("tool_call_id") for x in self.history[i + 1:] if x.get("role") == "tool"}
                for tc in m["tool_calls"]:
                    if tc["id"] not in answered:
                        self.history.append({"role": "tool", "tool_call_id": tc["id"], "content": "已被用户中断，未执行"})
                break

    def _trim_history(self) -> None:
        if len(self.history) <= MAX_HISTORY:
            return
        h = self.history[-MAX_HISTORY:]
        while h and h[0].get("role") != "user":
            h.pop(0)
        self.history = h

    # ---------------- 观察 ----------------
    def _frame_diff_hint(self, jpeg_bytes: bytes) -> str:
        try:
            thumb = Image.open(io.BytesIO(jpeg_bytes)).convert("L").resize((32, 18)).tobytes()
        except Exception:  # noqa: BLE001
            return ""
        prev, self._last_thumb = self._last_thumb, thumb
        if prev is None or len(prev) != len(thumb):
            return ""
        diff = sum(abs(a - b) for a, b in zip(prev, thumb)) / len(thumb)
        if diff < 3.5:
            return f"，画面变化=几乎静止(diff={diff:.1f}，可能撞墙/卡住或操作未生效)"
        if diff < 10.0:
            return f"，画面变化=轻微(diff={diff:.1f})"
        return f"，画面变化=明显(diff={diff:.1f})"

    async def _observe(self) -> None:
        cfg = self.store.config
        try:
            fr = await self.m.fresh_frame()
        except Exception as e:  # noqa: BLE001
            self.history.append({"role": "user", "_obs": True, "content": f"[观察失败：无法获取画面：{e}]"})
            self.emit({"type": "observation", "mode": "error", "text": f"无法获取画面: {e}"})
            return
        diff_hint = self._frame_diff_hint(fr.jpeg_bytes) if self.mode == "gaming" else ""
        repeat_hint = ""
        if len(self._recent_sigs) >= 2 and self._recent_sigs[-1] == self._recent_sigs[-2]:
            if self.mode == "gaming":
                repeat_hint = "\n⚠️ 警告：你已连续重复完全相同的动作！禁止再发相同参数，请先看清画面再换方向（转视角 rx/左右移动 lx）或换动作（如 Y 上车、X 跳跃、B 取消等）。"
            else:
                repeat_hint = "\n⚠️ 警告：你已连续重复完全相同的按键/动作！不要再盲目连按大步数（注意 BIOS 列表会循环绕圈，不会停在顶部）。请先通过白字高亮和右侧 Help 框确认当前选中项；看不清时只按 1 下 DOWN 确认光标位置后再精确移动。"
        header = f"[当前画面 {fr.width}x{fr.height}，场景={fr.scene or '未知'}，{datetime.now():%H:%M:%S}{diff_hint}]{repeat_hint}"
        if self.mode == "gaming":
            jpeg = self.m.resize_jpeg(fr.jpeg_bytes, 640, 60)
        else:
            jpeg = self.m.resize_jpeg(fr.jpeg_bytes, 1280, 75)
        if cfg.llm.supports_vision:
            url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
            content: Any = [{"type": "text", "text": header}, {"type": "image_url", "image_url": {"url": url}}]
            self.emit({"type": "observation", "mode": "vision", "text": f"已附带画面 {fr.width}x{fr.height}"})
        elif cfg.vision.enabled and cfg.vision.api_key:
            try:
                desc = await self._vision_describe(jpeg, fr.width, fr.height)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                desc = f"(视觉助手调用失败：{str(e)[:200]})"
            content = f"{header}\n【视觉助手对画面的描述】\n{desc}"
            self.emit({"type": "observation", "mode": "helper", "text": desc})
        else:
            st = self.m.status
            note = (f"{header}\n(当前模型不支持图片且未启用视觉助手，无法读取画面。硬件状态：profile={st.profile} "
                    f"udc={st.udc_state} hdmi={st.hdmi_resolution or '无信号'}。请提示用户在系统配置启用视觉助手。)")
            content = note
            self.emit({"type": "observation", "mode": "none", "text": "未启用视觉：模型看不到画面，请在系统配置里启用「视觉助手」"})
        self.history.append({"role": "user", "_obs": True, "content": content})

    async def _vision_describe(self, jpeg: bytes, w: int, h: int) -> str:
        vc = self.store.config.vision
        url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        resp = await self._client("vision").chat.completions.create(
            model=vc.model, max_tokens=1200, temperature=0,
            messages=[{"role": "user", "content": [{"type": "text", "text": VISION_PROMPT.format(w=w, h=h)},
                                                   {"type": "image_url", "image_url": {"url": url}}]}])
        return (resp.choices[0].message.content or "").strip()

    # ---------------- LLM ----------------
    def _prepare_messages(self) -> list[dict]:
        sys_prompt = build_system_prompt(self.mode, self.store.config)
        hist = self.history
        # 游戏模式保留首条用户目标 + 最近滑动窗口，避免历史膨胀拖慢每步推理
        if self.mode == "gaming" and len(hist) > 10:
            first = [hist[0]] if hist and hist[0].get("role") == "user" else []
            tail = list(hist[-8:])
            while tail and tail[0].get("role") != "user":
                tail.pop(0)
            hist = first + tail
        obs_idx = [i for i, m in enumerate(hist) if m.get("_obs")]
        keep = set(obs_idx[-1:] if self.store.config.llm.supports_vision else obs_idx[-2:])
        out = [{"role": "system", "content": sys_prompt}]
        for i, m in enumerate(hist):
            m = dict(m)
            if m.pop("_obs", False) and i not in keep:
                c = m["content"]
                m["content"] = (c[0]["text"] if isinstance(c, list) else str(c).split("\n")[0]) + " (较早画面已省略)"
            out.append(m)
        return out

    async def _call_llm(self) -> tuple[str, str, list[dict]]:
        llm = self.store.config.llm
        max_tok = min(llm.max_tokens, 512) if self.mode == "gaming" else llm.max_tokens
        kwargs: dict[str, Any] = dict(model=llm.model, messages=self._prepare_messages(), tools=TOOL_SCHEMAS,
                                      max_tokens=max_tok, stream=True)
        if "reasoner" not in llm.model:
            kwargs["temperature"] = max(llm.temperature, 0.55) if (self.mode == "gaming" and not llm.enable_thinking) else llm.temperature
        if not llm.enable_thinking and "reasoner" not in llm.model:
            if llm.provider == "deepseek" or "deepseek" in llm.model.lower() or "deepseek.com" in llm.base_url.lower():
                kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
        stream = await self._client("llm").chat.completions.create(**kwargs)
        msg_id = uuid.uuid4().hex[:8]
        self.emit({"type": "assistant_start", "msg_id": msg_id}, keep=False)
        content, reasoning = "", ""
        calls: dict[int, dict] = {}
        async for chunk in stream:
            if not chunk.choices:
                continue
            d = chunk.choices[0].delta
            rc = getattr(d, "reasoning_content", None) or (getattr(d, "model_extra", None) or {}).get("reasoning_content")
            if rc:
                reasoning += rc
                self.emit({"type": "reasoning_delta", "msg_id": msg_id, "text": rc}, keep=False)
            if d.content:
                content += d.content
                self.emit({"type": "assistant_delta", "msg_id": msg_id, "text": d.content}, keep=False)
            for tc in d.tool_calls or []:
                slot = calls.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                if tc.id:
                    slot["id"] = tc.id
                if tc.function:
                    slot["name"] += tc.function.name or ""
                    slot["arguments"] += tc.function.arguments or ""
        lst = []
        for i in sorted(calls):
            c = calls[i]
            c["id"] = c["id"] or f"call_{uuid.uuid4().hex[:10]}"
            lst.append(c)
        self.emit({"type": "assistant_end", "msg_id": msg_id, "text": content, "reasoning": reasoning})
        return content, reasoning, lst

    # ---------------- 工具 ----------------
    async def _exec_tool(self, c: dict) -> str:
        name = c["name"]
        try:
            args = json.loads(c["arguments"] or "{}")
            if not isinstance(args, dict):
                raise ValueError("arguments 必须是对象")
        except ValueError as e:
            res = f"错误：参数不是合法 JSON ({e})"
            self.emit({"type": "tool_call", "id": c["id"], "name": name, "args": {}})
            self.emit({"type": "tool_result", "id": c["id"], "name": name, "ok": False, "text": res})
            return res
        self.emit({"type": "tool_call", "id": c["id"], "name": name, "args": args})
        if name == "request_user_input":
            self.emit({"type": "user_input_required", "reason": args.get("reason", ""), "is_password": bool(args.get("is_password"))})
            res = "已暂停，等待操作员处理后会继续对话。"
            self.emit({"type": "tool_result", "id": c["id"], "name": name, "ok": True, "text": res})
            return res
        if not await self._gate(name, args):
            res = "用户拒绝了该高风险操作，未执行。请换一种方式或询问用户。"
            self.emit({"type": "tool_result", "id": c["id"], "name": name, "ok": False, "text": res})
            return res
        res = await self.executor.execute(name, args)
        self.emit({"type": "tool_result", "id": c["id"], "name": name, "ok": not res.startswith(("失败", "错误")), "text": res[:1500]})
        return res

    async def _gate(self, name: str, args: dict) -> bool:
        if not is_high_risk(name, args) or not self.store.config.safety.require_approval_destructive:
            return True
        aid = uuid.uuid4().hex[:10]
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.pending[aid] = fut
        self.emit({"type": "approval_required", "id": aid, "tool": name, "args": args, "description": describe_call(name, args)})
        self._set_state("waiting_approval")
        try:
            ok = await asyncio.wait_for(fut, APPROVAL_TIMEOUT)
        except asyncio.TimeoutError:
            ok = False
        finally:
            self.pending.pop(aid, None)
            self._set_state("running")
        self.emit({"type": "approval_resolved", "id": aid, "approved": ok})
        return ok
