"""FastAPI 应用工厂。"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .agent.engine import AgentEngine
from .api import routes_agent, routes_config, routes_kvm
from .config import ROOT, ConfigStore
from .kvm.manager import KVMManager

STATIC_DIR = ROOT / "static"


def create_app(data_dir: Path | str | None = None) -> FastAPI:
    store = ConfigStore(data_dir)
    manager = KVMManager(store)
    agent = AgentEngine(manager, store)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await manager.start()
        try:
            yield
        finally:
            await agent.stop()
            await manager.stop()

    app = FastAPI(title="Fix Master", lifespan=lifespan)
    app.state.store, app.state.manager, app.state.agent = store, manager, agent
    app.include_router(routes_config.router)
    app.include_router(routes_kvm.router)
    app.include_router(routes_agent.router)
    app.include_router(routes_kvm.ws_router)
    app.include_router(routes_agent.ws_router)

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app

