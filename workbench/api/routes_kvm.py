from __future__ import annotations

import asyncio
import io
import re
import time
from collections import deque
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
import httpx
from PIL import Image
from pydantic import BaseModel, Field

from ..config import MacroConfig
from ..kvm.base import DIAGNOSTIC_IDS, PROFILES
from ..kvm.mock_backend import SCENES, MockKVMBackend

router = APIRouter(prefix="/api")
SNAP_RE = re.compile(r"^snap-[\w\-]+\.jpg$")


def M(request: Request):
    return request.app.state.manager


def R(res):
    """ActionResult → JSON 响应（失败时 400）。"""
    return JSONResponse(res.model_dump(), status_code=200 if res.ok else 400)


class KeyBody(BaseModel):
    key: str


class ComboBody(BaseModel):
    keys: list[str]


class TypeBody(BaseModel):
    text: str = Field(max_length=4000)
    press_enter: bool = False


class SecretBody(BaseModel):
    secret: str = Field(min_length=1, max_length=256)
    press_enter: bool = False


class MouseBody(BaseModel):
    action: Literal["move", "click", "relative", "scroll"] = "click"
    x: int | None = None
    y: int | None = None
    width: int | None = None
    height: int | None = None
    dx: int = 0
    dy: int = 0
    amount: int = 0
    button: Literal["left", "right", "middle"] = "left"
    double: bool = False


class GamepadBody(BaseModel):
    buttons: int = 0
    lx: int = 0
    ly: int = 0
    rx: int = 0
    ry: int = 0
    release: bool = False


class ProfileBody(BaseModel):
    profile: str


class BootBody(BaseModel):
    key: str = "DELETE"
    trigger: Literal["none", "confirm_usb_reset", "usb_reset"] = "none"
    duration_ms: int = Field(18000, ge=1000, le=60000)
    interval_ms: int = Field(250, ge=50, le=2000)
    delay_ms: int = Field(0, ge=0, le=60000)


class ToggleBody(BaseModel):
    enable: bool


class TapBody(BaseModel):
    x: int
    y: int


class DiagBody(BaseModel):
    command_id: str


class SceneBody(BaseModel):
    scene: str


class SnapBody(BaseModel):
    note: str = ""


# ---------------- 连接 / 状态 ----------------
@router.post("/kvm/connect")
async def connect(request: Request):
    return R(await M(request).apply_config())


@router.post("/kvm/disconnect")
async def disconnect(request: Request):
    await M(request).disconnect()
    return {"ok": True}


@router.get("/kvm/status")
async def status(request: Request):
    m = M(request)
    cfg = request.app.state.store.config
    fr = m.frame
    ext = cfg.pi.external_stream_url if (cfg.pi.mode == "ssh" and cfg.pi.video_source == "external_mjpeg") else ""
    return {"status": m.status.model_dump(), "error": m.last_error, "viewers": m.viewers, "mode": cfg.pi.mode,
            "active_mode": cfg.active_mode, "external_stream_url": ext, "macro": m.macro_state,
            "frame": {"width": fr.width, "height": fr.height, "seq": fr.seq, "timestamp": fr.timestamp, "scene": fr.scene, "fps": m.stream_fps} if fr else None,
            "is_mock": isinstance(m.backend, MockKVMBackend), "scenes": list(SCENES), "diagnostics": list(DIAGNOSTIC_IDS)}


# ---------------- 画面 ----------------
@router.get("/kvm/stream")
async def stream(request: Request):
    m = M(request)
    cfg = request.app.state.store.config.pi
    ext = cfg.external_stream_url.strip() if (cfg.mode == "ssh" and cfg.video_source == "external_mjpeg") else ""
    if ext:
        # 经本机直连代理（trust_env=False 绕过系统代理/Clash），保持原生 30-50 FPS 零缓冲
        async def proxy_gen():
            m.viewers += 1
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=None), trust_env=False) as cli:
                    async with cli.stream("GET", ext) as resp:
                        async for chunk in resp.aiter_bytes(chunk_size=16384):
                            if await request.is_disconnected():
                                break
                            if chunk:
                                yield chunk
            except (asyncio.CancelledError, httpx.HTTPError):
                pass
            finally:
                m.viewers -= 1

        return StreamingResponse(proxy_gen(), media_type="multipart/x-mixed-replace; boundary=boundarydonotcross",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    async def gen():
        m.viewers += 1
        last = 0
        try:
            while True:
                if await request.is_disconnected():
                    break
                fr = await m.wait_new_frame(last, 2.0)
                if fr is None or fr.seq <= last:
                    continue
                last = fr.seq
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(fr.jpeg_bytes)).encode()
                       + b"\r\n\r\n" + fr.jpeg_bytes + b"\r\n")
        except asyncio.CancelledError:
            pass
        finally:
            m.viewers -= 1

    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


@router.get("/kvm/frame.jpg")
async def frame_jpg(request: Request, fresh: bool = False):
    m = M(request)
    try:
        fr = await m.fresh_frame() if (fresh or m.frame is None) else m.frame
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"无法获取画面: {e}") from e
    return Response(fr.jpeg_bytes, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/kvm/frame.png")
async def frame_png(request: Request):
    m = M(request)
    try:
        fr = await m.fresh_frame(require_png=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"无法获取画面: {e}") from e
    data = fr.png_bytes
    if data is None:
        buf = io.BytesIO()
        Image.open(io.BytesIO(fr.jpeg_bytes)).save(buf, "PNG")
        data = buf.getvalue()
    return Response(data, media_type="image/png")


# ---------------- 快照 ----------------
@router.post("/kvm/snapshot")
async def snapshot(request: Request, body: SnapBody | None = None):
    m = M(request)
    try:
        await m.fresh_frame()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"无法获取画面: {e}") from e
    p = m.save_snapshot(body.note if body else "")
    return {"ok": True, "name": p.name if p else ""}


@router.get("/kvm/snapshots")
async def snapshots(request: Request):
    return M(request).list_snapshots()


@router.get("/kvm/snapshots/{name}")
async def snapshot_file(request: Request, name: str):
    if not SNAP_RE.match(name):
        raise HTTPException(400, "非法文件名")
    p = request.app.state.store.snap_dir / name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg")


@router.delete("/kvm/snapshots/{name}")
async def snapshot_delete(request: Request, name: str):
    if not SNAP_RE.match(name):
        raise HTTPException(400, "非法文件名")
    (request.app.state.store.snap_dir / name).unlink(missing_ok=True)
    return {"ok": True}


# ---------------- 输入 ----------------
async def _guard(coro):
    try:
        return R(await coro)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"ok": False, "message": f"{type(e).__name__}: {e}"}, status_code=500)


@router.post("/kvm/input/key")
async def in_key(request: Request, b: KeyBody):
    return await _guard(M(request).do_key(b.key))


@router.post("/kvm/input/combo")
async def in_combo(request: Request, b: ComboBody):
    return await _guard(M(request).do_combo(b.keys))


@router.post("/kvm/input/type")
async def in_type(request: Request, b: TypeBody):
    async def go():
        r = await M(request).do_type(b.text)
        if r.ok and b.press_enter:
            r = await M(request).do_key("ENTER")
        return r
    return await _guard(go())


@router.post("/kvm/input/secret-type")
async def in_secret(request: Request, b: SecretBody):
    async def go():
        r = await M(request).do_secret(b.secret)
        if r.ok and b.press_enter:
            r = await M(request).do_key("ENTER")
        return r
    return await _guard(go())  # 注意：密码不会被记录或回显


@router.post("/kvm/input/mouse")
async def in_mouse(request: Request, b: MouseBody):
    m = M(request)
    if b.action == "move":
        if b.x is None or b.y is None:
            raise HTTPException(422, "move 需要 x,y")
        return await _guard(m.do_mouse_move(b.x, b.y, width=b.width, height=b.height))
    if b.action == "relative":
        return await _guard(m.do_mouse_relative(b.dx, b.dy))
    if b.action == "scroll":
        return await _guard(m.do_mouse_scroll(b.amount))
    return await _guard(m.do_mouse_click(b.x, b.y, b.button, b.double, width=b.width, height=b.height))


@router.post("/kvm/input/gamepad")
async def in_gamepad(request: Request, b: GamepadBody):
    m = M(request)
    if b.release:
        return await _guard(m.do_gamepad_release())
    return await _guard(m.do_gamepad_state(b.buttons, b.lx, b.ly, b.rx, b.ry))


# ---------------- 硬件 ----------------
@router.post("/kvm/profile")
async def set_profile(request: Request, b: ProfileBody):
    if b.profile not in PROFILES:
        raise HTTPException(422, f"profile 必须是 {PROFILES}")
    m = M(request)
    r = await m._need().set_profile(b.profile)
    await m.refresh_status()
    m.emit({"type": "status_update", "status": m.status.model_dump(), "error": ""})
    return R(r)


@router.post("/kvm/boot-entry")
async def boot_entry(request: Request, b: BootBody):
    m = M(request)
    m._overlay("key", f"BIOS 连按 {b.key}", "user")
    return await _guard(m._need().boot_entry(b.key, b.trigger, b.duration_ms, b.interval_ms, b.delay_ms))


@router.post("/kvm/ami-usb")
async def ami_usb(request: Request, b: ToggleBody):
    m = M(request)
    r = await m._need().toggle_ami_minimal_usb(b.enable)
    await m.refresh_status()
    return R(r)


@router.post("/kvm/edid-720p")
async def edid(request: Request, b: ToggleBody):
    m = M(request)
    r = await m._need().apply_720p_edid(b.enable)
    await m.refresh_status()
    return R(r)


@router.post("/kvm/live-tap/deploy")
async def tap_deploy(request: Request):
    return await _guard(M(request)._need().deploy_live_tap())


@router.post("/kvm/live-tap/click")
async def tap_click(request: Request, b: TapBody):
    return await _guard(M(request)._need().run_live_tap(b.x, b.y))


@router.post("/kvm/diagnostic")
async def diagnostic(request: Request, b: DiagBody):
    return await _guard(M(request)._need().run_diagnostic(b.command_id))


@router.post("/kvm/mock-scene")
async def mock_scene(request: Request, b: SceneBody):
    m = M(request)
    if not isinstance(m.backend, MockKVMBackend):
        raise HTTPException(400, "仅演示模式可切换场景")
    try:
        m.backend.set_scene(b.scene)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    await m.fresh_frame()
    return {"ok": True, "scene": b.scene}


# ---------------- 宏 / 急停 ----------------
@router.get("/macros")
async def macros(request: Request):
    return [m.model_dump() for m in request.app.state.store.config.macros]


@router.post("/macros")
async def macro_save(request: Request, macro: MacroConfig):
    store = request.app.state.store
    items = [m.model_dump() for m in store.config.macros if m.id != macro.id] + [macro.model_dump()]
    store.update({"macros": items})
    return {"ok": True}


@router.delete("/macros/{macro_id}")
async def macro_delete(request: Request, macro_id: str):
    store = request.app.state.store
    store.update({"macros": [m.model_dump() for m in store.config.macros if m.id != macro_id]})
    return {"ok": True}


@router.post("/macros/{macro_id}/run")
async def macro_run(request: Request, macro_id: str):
    return R(await M(request).run_macro(macro_id))


@router.post("/macros/stop")
async def macro_stop(request: Request):
    await M(request).stop_macro()
    return {"ok": True}


@router.post("/estop")
async def estop(request: Request):
    await M(request).emergency_stop()
    return {"ok": True}


# ---------------- 低延迟控制通道 ----------------
ws_router = APIRouter()


@ws_router.websocket("/ws/control")
async def ws_control(ws: WebSocket):
    await ws.accept()
    m = ws.app.state.manager
    q = m.subscribe()
    pending: deque[dict] = deque()
    wake = asyncio.Event()

    async def pump_out():
        await ws.send_json({"type": "status_update", "status": m.status.model_dump(), "error": m.last_error})
        while True:
            await ws.send_json(await q.get())

    async def worker():
        last_move_err = 0.0
        while True:
            await wake.wait()
            while pending:
                msg = pending.popleft()
                try:
                    t = msg.get("type")
                    res = None
                    if t == "mouse_move":
                        res = await m.do_mouse_move(int(msg["x"]), int(msg["y"]), "user", overlay=False,
                                                    width=msg.get("width"), height=msg.get("height"))
                    elif t == "mouse_move_relative":
                        res = await m.do_mouse_relative(int(msg["dx"]), int(msg["dy"]), "user")
                    elif t == "mouse_click":
                        res = await m.do_mouse_click(msg.get("x"), msg.get("y"), msg.get("button", "left"),
                                                     bool(msg.get("double")), "user",
                                                     width=msg.get("width"), height=msg.get("height"))
                    elif t == "mouse_scroll":
                        res = await m.do_mouse_scroll(int(msg.get("amount", 0)), "user")
                    elif t == "gamepad_state":
                        res = await m.do_gamepad_state(int(msg.get("buttons", 0)), int(msg.get("lx", 0)),
                                                       int(msg.get("ly", 0)), int(msg.get("rx", 0)), int(msg.get("ry", 0)), "user")
                    elif t == "gamepad_release":
                        res = await m.do_gamepad_release("user")
                    elif t == "key_press":
                        res = await m.do_key(msg["key"], "user")
                    elif t == "key_combo":
                        res = await m.do_combo(msg["keys"], "user")
                    elif t == "type":
                        res = await m.do_type(str(msg["text"]), "user")
                    if res is not None and not res.ok:
                        now = time.time()
                        payload = {"type": "error", "message": res.message, "code": res.details.get("code", "")}
                        if t in ("mouse_move", "mouse_move_relative", "gamepad_state"):
                            if now - last_move_err >= 4.0:
                                last_move_err = now
                                await ws.send_json(payload)
                        else:
                            await ws.send_json(payload)
                except Exception as e:  # noqa: BLE001
                    await ws.send_json({"type": "error", "message": f"控制指令失败: {e}"})
            wake.clear()

    tasks = [asyncio.create_task(pump_out()), asyncio.create_task(worker())]
    try:
        while True:
            msg = await ws.receive_json()
            t = msg.get("type")
            if t == "mouse_move" and pending and pending[-1].get("type") == "mouse_move":
                pending[-1] = msg
            elif t == "gamepad_state" and pending and pending[-1].get("type") == "gamepad_state":
                pending[-1] = msg
            elif t == "mouse_move_relative" and pending and pending[-1].get("type") == "mouse_move_relative":
                pending[-1]["dx"] = max(-127, min(127, int(pending[-1]["dx"]) + int(msg.get("dx", 0))))
                pending[-1]["dy"] = max(-127, min(127, int(pending[-1]["dy"]) + int(msg.get("dy", 0))))
            else:
                pending.append(msg)
            wake.set()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        for t in tasks:
            t.cancel()
        m.unsubscribe(q)
