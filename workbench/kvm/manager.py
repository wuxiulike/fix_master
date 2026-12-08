"""KVM 管理器：后端热切换、画面采集循环、事件总线、快照、宏、急停。"""
from __future__ import annotations

import asyncio
import io
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from PIL import Image

from ..config import ConfigStore, MacroConfig
from .base import (ActionResult, FrameData, KVMBackend, SystemStatus, normalize_key, split_combo)
from .mock_backend import MockKVMBackend
from .ssh_backend import SSHKVMBackend

log = logging.getLogger("zerokvm.manager")
MAX_SNAPSHOTS = 60


class KVMManager:
    def __init__(self, store: ConfigStore):
        self.store = store
        self.backend: KVMBackend | None = None
        self.status = SystemStatus()
        self._frame: FrameData | None = None
        self._seq = 0
        self._frame_event = asyncio.Event()
        self._cap_lock = asyncio.Lock()
        self._status_lock = asyncio.Lock()
        self.viewers = 0
        self.subscribers: set[asyncio.Queue] = set()
        self._loop_task: asyncio.Task | None = None
        self._status_task: asyncio.Task | None = None
        self.macro_task: asyncio.Task | None = None
        self.macro_state: dict[str, Any] = {"running": False}
        self.estop_hooks: list[Callable[[], Awaitable[None] | None]] = []
        self.last_error = ""
        self.capture_failures = 0
        self._stream_stop: asyncio.Event | None = None
        self._stream_active = False
        self._frame_times: list[float] = []
        self.stream_fps = 0.0

    # ---------------- 生命周期 ----------------
    async def start(self) -> None:
        await self.apply_config()
        self._loop_task = asyncio.create_task(self._capture_loop())
        self._status_task = asyncio.create_task(self._status_loop())

    async def stop(self) -> None:
        await self.stop_macro()
        if self._stream_stop:
            self._stream_stop.set()
        for t in (self._loop_task, self._status_task):
            if t:
                t.cancel()
        for t in (self._loop_task, self._status_task):
            if t:
                try:
                    await t
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass
        if self.backend:
            await self.backend.disconnect()

    async def apply_config(self) -> ActionResult:
        """按当前配置（重新）创建后端并连接。"""
        cfg = self.store.config.pi
        if self._stream_stop:
            self._stream_stop.set()
        if self.backend:
            try:
                await self.backend.disconnect()
            except Exception:  # noqa: BLE001
                pass
        self._frame = None
        self.last_error = ""
        self.capture_failures = 0
        self._frame_times.clear()
        self.stream_fps = 0.0
        self.backend = MockKVMBackend(cfg.jpeg_quality) if cfg.mode == "mock" else SSHKVMBackend(cfg)
        res = await self.backend.connect()
        if not res.ok:
            self.last_error = res.message
        await self.refresh_status()
        if res.ok and not hasattr(self.backend, "stream_frames"):
            try:
                await self.fresh_frame()
            except Exception as e:  # noqa: BLE001
                self.last_error = str(e)
        self.emit({"type": "status_update", "status": self.status.model_dump(), "error": self.last_error})
        return res

    async def disconnect(self) -> None:
        if self._stream_stop:
            self._stream_stop.set()
        if self.backend:
            await self.backend.disconnect()
        self.status = SystemStatus(connected=False, mode=self.store.config.pi.mode)
        self.emit({"type": "status_update", "status": self.status.model_dump(), "error": ""})

    # ---------------- 事件 ----------------
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subscribers.discard(q)

    def emit(self, event: dict) -> None:
        for q in list(self.subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                    q.put_nowait(event)
                except Exception:  # noqa: BLE001
                    pass

    # ---------------- 画面 ----------------
    @property
    def frame(self) -> FrameData | None:
        return self._frame

    @property
    def frame_size(self) -> tuple[int, int]:
        if self.status.hdmi_signal and "x" in self.status.hdmi_resolution:
            try:
                w, h = map(int, self.status.hdmi_resolution.split("x", 1))
                if w > 0 and h > 0:
                    return w, h
            except ValueError:
                pass
        f = self._frame
        return (f.width, f.height) if f else (1280, 720)

    def push_frame(self, fr: FrameData) -> FrameData:
        self._seq += 1
        fr.seq = self._seq
        self._frame = fr
        self.capture_failures = 0
        self.last_error = ""
        now = fr.timestamp
        self._frame_times.append(now)
        self._frame_times = [t for t in self._frame_times[-15:] if now - t <= 3.0]
        if len(self._frame_times) >= 2:
            span = self._frame_times[-1] - self._frame_times[0]
            self.stream_fps = round((len(self._frame_times) - 1) / span, 1) if span > 0.05 else 0.0
        ev, self._frame_event = self._frame_event, asyncio.Event()
        ev.set()
        return fr

    async def fresh_frame(self, require_png: bool = False) -> FrameData:
        if not self.backend:
            raise RuntimeError("后端未初始化")
        if not require_png and self._stream_active:
            fr = await self.wait_new_frame(self._seq, timeout=1.2)
            if fr is not None:
                return fr
            if self._frame and time.time() - self._frame.timestamp < 1.5:
                return self._frame
        async with self._cap_lock:
            fr = await self.backend.capture_frame()
            return self.push_frame(fr)

    async def wait_new_frame(self, last_seq: int, timeout: float = 5.0) -> FrameData | None:
        ev = self._frame_event
        if self._frame and self._frame.seq > last_seq:
            return self._frame
        try:
            await asyncio.wait_for(ev.wait(), timeout)
        except asyncio.TimeoutError:
            return None
        return self._frame

    def target_interval(self) -> float:
        cfg = self.store.config
        fps = max(0.2, min(cfg.pi.target_fps, 15.0))
        if cfg.active_mode == "gaming":
            fps = max(fps, 6.0)
        return 1.0 / fps

    async def _capture_loop(self) -> None:
        while True:
            t0 = time.time()
            try:
                cfg = self.store.config.pi
                external = cfg.mode == "ssh" and cfg.video_source == "external_mjpeg" and cfg.external_stream_url
                backend = self.backend
                if backend and self.status.connected and not external and hasattr(backend, "stream_frames"):
                    stop_ev = asyncio.Event()
                    self._stream_stop = stop_ev
                    self._stream_active = True
                    try:
                        await backend.stream_frames(self.push_frame, stop_ev)
                    finally:
                        self._stream_active = False
                        self._stream_stop = None
                    if stop_ev.is_set():
                        await asyncio.sleep(0.2)
                        continue
                    await asyncio.sleep(1.0)
                    continue
                stale = self._frame is None or time.time() - self._frame.timestamp > 15
                active = (self.viewers > 0 and not external) or stale
                if backend and self.status.connected and active:
                    await self.fresh_frame()
                else:
                    await asyncio.sleep(0.4)
                    continue
            except asyncio.CancelledError:
                if self._stream_stop:
                    self._stream_stop.set()
                raise
            except Exception as e:  # noqa: BLE001
                self.capture_failures += 1
                self.last_error = f"画面采集失败: {e}"
                if self.capture_failures in (1, 5):
                    self.emit({"type": "error", "message": self.last_error})
                await asyncio.sleep(min(5, 0.5 * self.capture_failures))
            await asyncio.sleep(max(0.01, self.target_interval() - (time.time() - t0)))

    async def refresh_status(self) -> SystemStatus:
        async with self._status_lock:
            if self.backend:
                try:
                    self.status = await self.backend.get_status()
                except Exception as e:  # noqa: BLE001
                    self.status = SystemStatus(connected=False, mode=self.store.config.pi.mode, error=str(e))
            return self.status

    async def _status_loop(self) -> None:
        while True:
            await asyncio.sleep(12)
            try:
                if self.backend:
                    await self.refresh_status()
                    self.emit({"type": "status_update", "status": self.status.model_dump(), "error": self.last_error})
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                pass

    # ---------------- 快照 ----------------
    def save_snapshot(self, note: str = "") -> Path | None:
        if not self._frame:
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
        safe = re.sub(r"[^\w\-]+", "_", note)[:24]
        p = self.store.snap_dir / f"snap-{stamp}{('-' + safe) if safe else ''}.jpg"
        p.write_bytes(self._frame.jpeg_bytes)
        files = sorted(self.store.snap_dir.glob("snap-*.jpg"))
        for old in files[:-MAX_SNAPSHOTS]:
            old.unlink(missing_ok=True)
        return p

    def list_snapshots(self) -> list[dict]:
        out = []
        for p in sorted(self.store.snap_dir.glob("snap-*.jpg"), reverse=True):
            out.append({"name": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime})
        return out

    # ---------------- 输入动作（统一出口，广播覆盖层事件） ----------------
    def _overlay(self, kind: str, label: str, source: str, x: int | None = None, y: int | None = None, ok: bool = True) -> None:
        w, h = self.frame_size
        self.emit({"type": "action_overlay", "kind": kind, "label": label, "x": x, "y": y, "width": w, "height": h,
                   "source": source, "ok": ok})

    def _need(self) -> KVMBackend:
        if not self.backend:
            raise RuntimeError("后端未初始化")
        return self.backend

    async def do_key(self, key: str, source: str = "user") -> ActionResult:
        k = normalize_key(key)
        res = await self._need().key_press(k)
        self._overlay("key", k, source, ok=res.ok)
        return res

    async def do_combo(self, keys: str | list[str], source: str = "user") -> ActionResult:
        ks = split_combo(keys)
        res = await self._need().key_combo(ks)
        self._overlay("key", "+".join(ks), source, ok=res.ok)
        return res

    async def do_type(self, text: str, source: str = "user") -> ActionResult:
        res = await self._need().type_text(text)
        self._overlay("type", text[:24] + ("…" if len(text) > 24 else ""), source, ok=res.ok)
        return res

    async def do_secret(self, secret: str, source: str = "user") -> ActionResult:
        res = await self._need().secret_type(secret)
        self._overlay("type", "●" * min(len(secret), 12), source, ok=res.ok)
        return res

    async def do_mouse_move(self, x: int, y: int, source: str = "user", overlay: bool = True,
                            width: int | None = None, height: int | None = None) -> ActionResult:
        fw, fh = self.frame_size
        w, h = (int(width), int(height)) if (width and height) else (fw, fh)
        res = await self._need().mouse_move(int(x), int(y), w, h, allow_rel_fallback=(source != "user"))
        if overlay:
            self._overlay("move", "", source, x, y, ok=res.ok)
        return res

    async def do_mouse_relative(self, dx: int, dy: int, source: str = "user") -> ActionResult:
        return await self._need().mouse_move_relative(int(dx), int(dy))

    async def do_mouse_click(self, x: int | None, y: int | None, button: str = "left", double: bool = False,
                             source: str = "user", width: int | None = None, height: int | None = None) -> ActionResult:
        fw, fh = self.frame_size
        w, h = (int(width), int(height)) if (width and height) else (fw, fh)
        res = await self._need().mouse_click(button, None if x is None else int(x), None if y is None else int(y),
                                             w, h, double, allow_rel_fallback=(source != "user"))
        self._overlay("click", button + ("×2" if double else ""), source, x, y, ok=res.ok)
        return res

    async def do_mouse_scroll(self, amount: int, source: str = "user") -> ActionResult:
        return await self._need().mouse_scroll(int(amount))

    async def do_gamepad_state(self, buttons: int, lx: int, ly: int, rx: int, ry: int, source: str = "user") -> ActionResult:
        return await self._need().gamepad_state(int(buttons), int(lx), int(ly), int(rx), int(ry))

    async def do_gamepad_release(self, source: str = "user") -> ActionResult:
        return await self._need().gamepad_release()

    # ---------------- 宏 ----------------
    def get_macro(self, macro_id: str) -> MacroConfig | None:
        return next((m for m in self.store.config.macros if m.id == macro_id), None)

    async def run_macro(self, macro_id: str) -> ActionResult:
        m = self.get_macro(macro_id)
        if not m:
            return ActionResult(ok=False, message="宏不存在")
        if self.macro_task and not self.macro_task.done():
            return ActionResult(ok=False, message="已有宏在运行，请先停止")
        self.macro_task = asyncio.create_task(self._macro_runner(m))
        return ActionResult(message=f"宏「{m.name}」已开始")

    async def _macro_runner(self, m: MacroConfig) -> None:
        self.macro_state = {"running": True, "id": m.id, "name": m.name, "iteration": 0, "total": m.loop_count}
        self.emit({"type": "macro_state", **self.macro_state})
        try:
            n = 0
            while m.loop_count == 0 or n < m.loop_count:
                n += 1
                self.macro_state["iteration"] = n
                self.emit({"type": "macro_state", **self.macro_state})
                for s in m.steps:
                    if s.action == "key_press":
                        await self.do_key(s.value, "macro")
                    elif s.action == "key_combo":
                        await self.do_combo(s.value, "macro")
                    elif s.action == "type":
                        await self.do_type(s.value, "macro")
                    elif s.action == "mouse_move":
                        await self.do_mouse_move(s.x, s.y, "macro")
                    elif s.action == "mouse_click":
                        await self.do_mouse_click(s.x, s.y, "left", False, "macro")
                    elif s.action == "sleep":
                        await asyncio.sleep(max(0, min(s.duration_ms, 60000)) / 1000)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            self.emit({"type": "error", "message": f"宏执行出错: {e}"})
        finally:
            self.macro_state = {"running": False, "id": m.id, "name": m.name}
            self.emit({"type": "macro_state", **self.macro_state})

    async def stop_macro(self) -> None:
        t = self.macro_task
        if t and not t.done():
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

    async def emergency_stop(self) -> None:
        await self.stop_macro()
        if self.backend:
            try:
                await self.backend.gamepad_release()
            except Exception:  # noqa: BLE001
                pass
        for hook in self.estop_hooks:
            try:
                r = hook()
                if asyncio.iscoroutine(r):
                    await r
            except Exception:  # noqa: BLE001
                log.exception("estop hook failed")
        self.emit({"type": "estop"})

    # ---------------- 图像辅助 ----------------
    @staticmethod
    def resize_jpeg(data: bytes, max_w: int = 1280, quality: int = 80) -> bytes:
        im = Image.open(io.BytesIO(data))
        if im.width > max_w:
            im = im.resize((max_w, round(im.height * max_w / im.width)))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=quality)
        return buf.getvalue()
