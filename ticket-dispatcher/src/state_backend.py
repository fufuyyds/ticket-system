"""高频运行状态的存储后端选择与配置校验。"""
from __future__ import annotations

import os

from .runtime_capacity import RuntimeCapacityPlan


FILE_BACKEND = "file"
POSTGRES_BACKEND = "postgres"


def state_backend() -> str:
    backend = str(os.environ.get("TICKET_STATE_BACKEND") or FILE_BACKEND).strip().lower()
    if backend not in {FILE_BACKEND, POSTGRES_BACKEND}:
        raise RuntimeError(
            "TICKET_STATE_BACKEND 只能是 file 或 postgres"
        )
    return backend


def postgres_enabled() -> bool:
    return state_backend() == POSTGRES_BACKEND


def state_database_url() -> str:
    url = str(os.environ.get("TICKET_STATE_DATABASE_URL") or "").strip()
    if not url:
        raise RuntimeError(
            "TICKET_STATE_BACKEND=postgres 时必须设置 TICKET_STATE_DATABASE_URL"
        )
    if not url.startswith(("postgresql://", "postgres://")):
        raise RuntimeError("TICKET_STATE_DATABASE_URL 必须是 PostgreSQL 连接地址")
    return url


def state_pool_size() -> int:
    return RuntimeCapacityPlan.for_current_host().state_pool_connections
