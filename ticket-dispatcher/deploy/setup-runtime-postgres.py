#!/usr/bin/env python3
"""部署 PostgreSQL、冻结写入、迁移运行状态并可失败回滚。"""
from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.runtime_capacity import RuntimeCapacityPlan  # noqa: E402
ETC_DIR = Path("/etc/ticket-dispatcher")
POSTGRES_ENV = ETC_DIR / "runtime-postgres.env"
API_ENV = ETC_DIR / "api.env"
COMPOSE_FILE = ROOT / "deploy" / "runtime-postgres.compose.yml"
SERVICE = "ticket-dispatcher.service"
MANAGED_KEYS = {
    "TICKET_STATE_BACKEND",
    "TICKET_STATE_DATABASE_URL",
    "TICKET_STATE_POOL_SIZE",
}


def _backup_sqlite_state() -> Path:
    backup = ROOT / "config" / "backups" / (
        f"sqlite-hot-state-before-postgres-{datetime.now():%Y%m%d-%H%M%S}"
    )
    backup.mkdir(parents=True, exist_ok=False)
    for name in ("scheduler.db", "admin_auth.db"):
        source = ROOT / "config" / name
        if source.is_file():
            shutil.copy2(source, backup / name)
    return backup


def _run(command: list[str], *, env: dict | None = None, check: bool = True):
    return subprocess.run(command, cwd=ROOT, env=env, check=check)


def _atomic_write(path: Path, content: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_path, mode)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _parse_env(path: Path) -> dict[str, str]:
    values = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"").strip("'")
    return values


def _ensure_postgres_env() -> str:
    existing = _parse_env(POSTGRES_ENV)
    password = existing.get("POSTGRES_PASSWORD")
    if not password:
        password = secrets.token_urlsafe(36)
        _atomic_write(
            POSTGRES_ENV,
            "POSTGRES_USER=ticket_dispatcher\n"
            "POSTGRES_DB=ticket_dispatcher\n"
            f"POSTGRES_PASSWORD={password}\n",
        )
    return password


def _wait_container(timeout: float = 90) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = subprocess.run(
            [
                "docker", "inspect", "--format",
                "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}",
                "ticket-dispatcher-postgres",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        if result.stdout.strip() == "healthy":
            return
        time.sleep(1)
    raise RuntimeError("PostgreSQL 容器未在 90 秒内健康")


def _update_api_env(database_url: str) -> Path:
    if not API_ENV.is_file():
        raise RuntimeError(f"API 环境文件不存在: {API_ENV}")
    backup_dir = ETC_DIR / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"api.env.before-runtime-postgres-{datetime.now():%Y%m%d-%H%M%S}"
    shutil.copy2(API_ENV, backup)
    kept = []
    for line in API_ENV.read_text(encoding="utf-8").splitlines():
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key not in MANAGED_KEYS:
            kept.append(line)
    capacity_plan = RuntimeCapacityPlan.for_current_host(environ={})
    kept.extend([
        "TICKET_STATE_BACKEND=postgres",
        f"TICKET_STATE_DATABASE_URL={database_url}",
        f"TICKET_STATE_POOL_SIZE={capacity_plan.state_pool_connections}",
    ])
    _atomic_write(API_ENV, "\n".join(kept).rstrip() + "\n")
    return backup


def _health_port() -> int:
    try:
        return int(_parse_env(API_ENV).get("API_PORT") or 8000)
    except ValueError:
        return 8000


def _wait_api(timeout: float = 60) -> None:
    url = f"http://127.0.0.1:{_health_port()}/healthz"
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as response:  # noqa: S310
                if response.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001
            last_error = exc
        time.sleep(1)
    raise RuntimeError(f"API 切换后健康检查失败: {last_error}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replace", action="store_true", help="明确替换非空目标表")
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit("必须使用 root 执行")

    password = _ensure_postgres_env()
    _run([
        "docker", "compose", "-f", str(COMPOSE_FILE), "up", "-d",
    ])
    _wait_container()
    database_url = (
        "postgresql://ticket_dispatcher:"
        f"{quote(password, safe='')}@127.0.0.1:5432/ticket_dispatcher"
    )
    migration_env = os.environ.copy()
    migration_env["TICKET_STATE_DATABASE_URL"] = database_url

    # 停止 API 冻结文件写入，迁移失败时原环境文件尚未改变，可直接恢复服务。
    _run(["systemctl", "stop", SERVICE])
    try:
        _backup_sqlite_state()
        command = [
            sys.executable,
            str(ROOT / "scripts" / "migrate_runtime_state.py"),
            "import",
            "--config-dir",
            str(ROOT / "config"),
        ]
        if args.replace:
            command.extend([
                "--replace", "--replace-ack", "REPLACE_RUNTIME_STATE",
            ])
        _run(command, env=migration_env)
        _run([
            sys.executable,
            str(ROOT / "scripts" / "migrate_sqlite_hot_state.py"),
            "--database-url",
            database_url,
        ], env=migration_env)
    except Exception:
        _run(["systemctl", "start", SERVICE], check=False)
        raise

    api_backup = _update_api_env(database_url)
    try:
        _run(["systemctl", "start", SERVICE])
        _wait_api()
    except Exception:
        shutil.copy2(api_backup, API_ENV)
        os.chmod(API_ENV, 0o600)
        _run(["systemctl", "restart", SERVICE], check=False)
        raise
    print(
        "PostgreSQL 运行状态迁移成功；API 已健康，原 YAML/JSON/SQLite "
        "保留为只读回滚备份。"
    )


if __name__ == "__main__":
    main()
