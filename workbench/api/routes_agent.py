from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/agent")


class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    mode: Literal["install", "repair", "gaming"] | None = None
    attach_frame: bool = True
    auto_loop: bool = False
    max_steps: int | None = Field(None, ge=1, le=300)
    step_interval_ms: int = Field(800, ge=0, le=10000)


class ApproveBody(BaseModel):
    approved: bool


@router.get("/state")
async def state(request: Request):
    a = request.app.state.agent
    return {"state": a.state, "mode": a.mode, "pending_approvals": list(a.pending.keys()), "events": len(a.transcript)}


@router.post("/chat")
async def chat(request: Request, b: ChatBody):
    a = request.app.state.agent
    ok = await a.start(b.message, b.mode, b.attach_frame, b.auto_loop, b.max_steps, b.step_interval_ms)
    if not ok:
        raise HTTPException(409, "AI 正在执行，请先停止或等待完成")
    return {"ok": True}


@router.post("/approve/{approval_id}")
async def approve(request: Request, approval_id: str, b: ApproveBody):
    if not request.app.state.agent.approve(approval_id, b.approved):
        raise HTTPException(404, "审批请求不存在或已处理")
    return {"ok": True}


@router.post("/stop")
async def stop(request: Request):
    await request.app.state.agent.stop()
    return {"ok": True}


@router.post("/reset")
async def reset(request: Request):
    await request.app.state.agent.reset()
    return {"ok": True}


ws_router = APIRouter()


@ws_router.websocket("/ws/agent")
async def ws_agent(ws: WebSocket):
    await ws.accept()
    a = ws.app.state.agent
    q = a.subscribe()
    await ws.send_json(a.snapshot())

    async def pump():
        while True:
            await ws.send_json(await q.get())

    task = asyncio.create_task(pump())
    try:
        while True:
            await ws.receive_text()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        task.cancel()
        a.unsubscribe(q)
