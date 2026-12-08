from __future__ import annotations

import base64
import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from ..config import PROVIDER_PRESETS

router = APIRouter(prefix="/api")


@router.get("/config")
async def get_config(request: Request):
    return request.app.state.store.masked()


@router.get("/presets")
async def presets():
    return PROVIDER_PRESETS


@router.put("/config")
async def put_config(request: Request, body: dict):
    store, manager = request.app.state.store, request.app.state.manager
    before = store.config.pi.model_dump()
    try:
        store.update(body)
    except ValidationError as e:
        raise HTTPException(422, detail=e.errors(include_url=False, include_context=False, include_input=False)) from e
    reconnected = False
    if store.config.pi.model_dump() != before:
        await manager.apply_config()
        reconnected = True
    return {"config": store.masked(), "reconnected": reconnected}


async def _ping(client, model: str, image_jpeg: bytes | None = None, enable_thinking: bool = True, provider: str = "") -> dict:
    t0 = time.time()
    try:
        if image_jpeg:
            url = "data:image/jpeg;base64," + base64.b64encode(image_jpeg).decode()
            content = [{"type": "text", "text": "用一句中文描述这张屏幕截图。"}, {"type": "image_url", "image_url": {"url": url}}]
        else:
            content = "请只回复 OK"
        extra = {}
        if not enable_thinking and "reasoner" not in model and (provider == "deepseek" or "deepseek" in model.lower()):
            extra["extra_body"] = {"thinking": {"type": "disabled"}}
        resp = await client.chat.completions.create(model=model, max_tokens=512, messages=[{"role": "user", "content": content}], **extra)
        msg = resp.choices[0].message
        reply = msg.content or getattr(msg, "reasoning_content", None) or (getattr(msg, "model_extra", None) or {}).get("reasoning_content") or ""
        return {"ok": True, "latency_ms": int((time.time() - t0) * 1000), "reply": reply[:200]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "latency_ms": int((time.time() - t0) * 1000), "error": f"{type(e).__name__}: {str(e)[:300]}"}


@router.post("/config/test-llm")
async def test_llm(request: Request):
    agent, cfg = request.app.state.agent, request.app.state.store.config
    if not cfg.llm.api_key and cfg.llm.provider != "ollama":
        return {"ok": False, "error": "尚未填写 API Key"}
    return await _ping(agent._client("llm"), cfg.llm.model, enable_thinking=cfg.llm.enable_thinking, provider=cfg.llm.provider)


@router.post("/config/test-vision")
async def test_vision(request: Request):
    agent, cfg, manager = request.app.state.agent, request.app.state.store.config, request.app.state.manager
    try:
        fr = await manager.fresh_frame()
        jpeg = manager.resize_jpeg(fr.jpeg_bytes, 960, 70)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"无法获取画面: {e}"}
    if cfg.vision.enabled:
        if not cfg.vision.api_key:
            return {"ok": False, "error": "视觉助手尚未填写 API Key"}
        return await _ping(agent._client("vision"), cfg.vision.model, jpeg)
    if cfg.llm.supports_vision:
        return await _ping(agent._client("llm"), cfg.llm.model, jpeg, enable_thinking=cfg.llm.enable_thinking, provider=cfg.llm.provider)
    return {"ok": False, "error": "主模型不支持视觉，且未启用视觉助手"}
