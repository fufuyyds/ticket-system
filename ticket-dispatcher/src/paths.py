"""Shared filesystem paths for ticket-dispatcher.

Keep runtime locations centralized so API, workers, drivers, and platform
adapters agree on the same files without repeating path arithmetic.
"""
from __future__ import annotations

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CONFIG_DIR = os.path.abspath(
    os.environ.get("TICKET_DISPATCHER_CONFIG_DIR")
    or os.path.join(ROOT, "config")
)
RUNTIME_DIR = os.path.join(CONFIG_DIR, "runtime")
ACCOUNTS_PATH = os.path.join(CONFIG_DIR, "accounts.yaml")
SETTINGS_PATH = os.path.join(CONFIG_DIR, "settings.yaml")
SCHEDULER_DB_PATH = os.path.join(CONFIG_DIR, "scheduler.db")
ADMIN_AUTH_DB_PATH = os.path.join(CONFIG_DIR, "admin_auth.db")
ADMIN_AUTH_SECRET_PATH = os.path.join(CONFIG_DIR, "admin_auth.key")
XIANYU_DB_PATH = os.path.join(CONFIG_DIR, "xianyu.db")
XIANYU_SECRET_PATH = os.path.join(CONFIG_DIR, "xianyu.key")
PUBLIC_SESSIONS_PATH = os.path.join(CONFIG_DIR, "public_sessions.json")
PUBLIC_TASKS_PATH = os.path.join(CONFIG_DIR, "public_tasks.json")
PUBLIC_TICKET_CATALOG_PATH = os.path.join(CONFIG_DIR, "public_ticket_catalog.json")
CPP_BUSINESS_DB_PATH = os.path.join(CONFIG_DIR, "cpp_business.db")
CPP_SECRET_PATH = os.path.join(CONFIG_DIR, "cpp_business.key")
CPP_RUNTIME_DIR = os.path.join(CONFIG_DIR, "cpp_runtime")

DASHBOARD_DIST = os.path.join(ROOT, "dashboard", "dist")
DASHBOARD_ADMIN_DIST = os.path.join(DASHBOARD_DIST, "admin")
DASHBOARD_ADMIN_ASSETS = os.path.join(DASHBOARD_ADMIN_DIST, "assets")
DASHBOARD_PUBLIC_DIST = os.path.join(DASHBOARD_DIST, "public")
DASHBOARD_PUBLIC_ASSETS = os.path.join(DASHBOARD_PUBLIC_DIST, "assets")
CPP_DASHBOARD_DIST = os.path.join(DASHBOARD_DIST, "cpp")
CPP_DASHBOARD_ASSETS = os.path.join(CPP_DASHBOARD_DIST, "assets")

DEFAULT_BHYG_ROOT = os.path.abspath(os.path.join(ROOT, "..", "BHYG-main"))
DEFAULT_BILITICKET_ROOT = os.path.abspath(os.path.join(ROOT, "..", "biliticket1.3.1"))
DEFAULT_BILITICKET_BINARY = os.path.join(
    DEFAULT_BILITICKET_ROOT,
    "analysis",
    "reverse-current",
    "linux",
    "bili.bin",
)
DEFAULT_CPPTICKET_ROOT = os.path.abspath(os.path.join(ROOT, "..", "cppticket1.0.9"))
DEFAULT_CPPTICKET_BINARY = os.path.join(
    DEFAULT_CPPTICKET_ROOT, "analysis", "reverse-current", "linux", "cpp.bin"
)
DEFAULT_CPPTICKET_PRIVACY_BLOCKER = os.path.join(
    DEFAULT_CPPTICKET_ROOT,
    "analysis",
    "reverse-current",
    "linux",
    "author_domain_block.so",
)


def bhyg_root() -> str:
    """Return the configured BHYG root while preserving the existing default."""
    return os.environ.get("BHYG_ROOT") or DEFAULT_BHYG_ROOT


def biliticket_binary() -> str:
    """Return the Biliticket Linux binary without sharing BHYG paths."""
    return os.environ.get("BILITICKET_BINARY") or DEFAULT_BILITICKET_BINARY


def cppticket_binary() -> str:
    """返回 CPP 业务的解包后运行核心，不直接执行单文件包。"""
    return os.environ.get("CPPTICKET_BINARY") or DEFAULT_CPPTICKET_BINARY


def cppticket_privacy_blocker() -> str:
    """返回与 CPP 运行核心配套的作者域名拦截库。"""
    return (
        os.environ.get("CPPTICKET_PRIVACY_BLOCKER")
        or DEFAULT_CPPTICKET_PRIVACY_BLOCKER
    )
