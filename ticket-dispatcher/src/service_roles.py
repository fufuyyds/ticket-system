"""单机多进程部署。每条队列只有一个消费者，重启继续使用原有 Redis 消费组。"""
from __future__ import annotations

import os
import signal
from contextlib import ExitStack, asynccontextmanager, contextmanager
from pathlib import Path

from .paths import RUNTIME_DIR

ROLES = ("results", "logs", "stream", "cloud")


def split_enabled() -> bool:
    return os.environ.get("TICKET_SPLIT_SERVICES") == "1"


@contextmanager
def claim_roles(*roles):
    """同一台主机上的旧版合并进程和拆分进程不能同时消费同名 Redis 队列。"""
    import fcntl

    directory = Path(RUNTIME_DIR) / "services"
    directory.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        for role in roles:
            handle = stack.enter_context((directory / f"{role}.lock").open("a"))
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError(f"{role} 已有进程运行，拒绝重复启动") from exc
        yield


def new_store():
    from .state_backend import postgres_enabled
    if postgres_enabled():
        from .postgres_store import PostgresStore
        return PostgresStore()
    from .store import Store
    return Store()


@contextmanager
def resources():
    from . import api
    from .bus import get_bus
    from .state_backend import postgres_enabled

    with ExitStack() as stack:
        if postgres_enabled():
            from .postgres_state_repository import close_state_pool
            stack.callback(close_state_pool)
        api._bus = get_bus()
        stack.callback(api._bus.close)
        if not getattr(api._bus, "supports_durable_events", False):
            raise RuntimeError("独立进程需要共享 Redis")
        api._store = new_store()
        stack.callback(api._store.close)
        yield api


def build_sidecar(role: str):
    """仅挂载该进程负责的接口，沿用原管理端身份验证和数据可见范围。"""
    from fastapi import FastAPI
    from starlette.middleware.gzip import GZipMiddleware
    from . import api
    from .cpp_business import router as cpp

    @asynccontextmanager
    async def lifespan(_app):
        with resources():
            api._reload_worker_configs()
            if role == "cloud":
                from .cloud import prewarm_local_source_archives
                prewarm_local_source_archives()
                api._resume_pending_cloud_operations()
                api._start_cloud_activation_reconciler()
            try:
                yield
            finally:
                if role == "cloud":
                    api._stop_cloud_activation_reconciler()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)
    app.middleware("http")(api.auth_middleware)
    app.get("/livez")(api.livez)
    app.get("/readyz")(api.readyz)
    if role == "stream":
        app.get("/workers/{worker_id}/logs/recent")(api.recent_worker_logs)
        app.post("/workers/{worker_id}/logs/watch")(api.watch_worker_logs)
        app.get("/cpp/admin/accounts/{account_id}/logs")(cpp.admin_account_logs)
        app.get("/cpp/admin/tasks/{task_id}/logs")(cpp.admin_task_logs)
        app.websocket("/ws")(api.websocket_endpoint)
        app.websocket("/cpp/admin/logs/ws")(cpp.admin_worker_log_stream)
    elif role == "cloud":
        app.get("/public/cloud/bootstrap/{token}.sh")(api.public_cloud_bootstrap)
        app.get("/public/cloud/report/{token}")(api.public_cloud_report)
        app.get("/public/cloud/package/{token}.tar.gz")(api.public_cloud_package)
        app.get("/public/cloud/package/{token}.tar.xz")(api.public_cloud_package)
        app.get("/public/cloud/source/{token}.tar.gz")(api.public_cloud_worker_source)
        for suffix, endpoint in (
            ("dispatch", api.admin_dispatch_public_task),
            ("release-cloud", api.admin_release_public_task_cloud),
            ("stop-instance", api.admin_stop_public_task_instance),
            ("start-instance", api.admin_start_public_task_instance),
        ):
            app.post("/admin/public-tasks/{task_id}/" + suffix)(endpoint)
        app.post("/admin/public-tasks/release-all-clouds")(api.admin_release_all_public_task_clouds)
        app.post("/cpp/admin/tasks/{task_id}/action")(cpp.admin_task_action)
    else:
        raise ValueError(role)
    return app


def run_role(role: str):
    if role not in ROLES or not split_enabled() or not os.environ.get("REDIS_HOST"):
        raise RuntimeError("独立服务需要 TICKET_SPLIT_SERVICES=1 和 REDIS_HOST")
    # 这些进程不需要每个都占用一套完整的 Web 连接池。
    from .state_backend import state_pool_size
    os.environ["TICKET_STATE_POOL_SIZE"] = str(min(state_pool_size(), 4 if role == "logs" else 8))
    with claim_roles(role):
        if role in ("stream", "cloud"):
            import uvicorn
            uvicorn.run(build_sidecar(role), host="127.0.0.1",
                        port=8011 if role == "stream" else 8012, access_log=False,
                        timeout_graceful_shutdown=8, log_level="warning")
            return
        from .collector import Collector
        from .notify import Notifier
        with resources() as api:
            collector = Collector(
                api._bus, api._store, Notifier(config_resolver=api._push_config_for_owner),
                role=role,
            )
            def stop(*_):
                collector.stop()
            signal.signal(signal.SIGTERM, stop)
            signal.signal(signal.SIGINT, stop)
            collector.start()
