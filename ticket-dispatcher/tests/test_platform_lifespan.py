"""动态挂载的平台路由必须执行后台任务的启动与关闭。"""
import asyncio
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from src import api


def test_dynamic_platform_lifespan_runs_once_and_stops_before_core(monkeypatch):
    events = []

    @asynccontextmanager
    async def core(_app):
        events.append("core-start")
        try:
            yield
        finally:
            events.append("core-stop")

    @asynccontextmanager
    async def platform(_app):
        events.append("platform-start")
        try:
            yield
        finally:
            events.append("platform-stop")

    router = APIRouter(prefix="/fixture", lifespan=platform)

    @router.get("/ping")
    def ping():
        return {"ok": True}

    monkeypatch.setattr(api, "_pending_routers", [router])
    monkeypatch.setattr(api, "_original_lifespan", core)
    monkeypatch.setattr(api, "_install_dashboard_routes", lambda _app: None)
    application = FastAPI(lifespan=api._lifespan_with_routers)

    async def run():
        for _ in range(2):
            async with application.router.lifespan_context(application):
                assert events[-2:] == ["core-start", "platform-start"]
                assert len(application.routes) == 5

    asyncio.run(run())
    assert events == ["core-start", "platform-start", "platform-stop", "core-stop"] * 2
