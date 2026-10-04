#!/usr/bin/env python3
"""把账号、公开申请和公开会话从 YAML/JSON 一次性迁移到 PostgreSQL。"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.postgres_state_repository import (  # noqa: E402
    PostgresAccountRepository,
    PostgresPublicSessionRepository,
    PostgresPublicTaskRepository,
    ensure_runtime_state_schema,
    runtime_state_counts,
)
from src.public_state_repository import canonical_account_id  # noqa: E402
from src.state_backend import state_database_url  # noqa: E402


REPLACE_ACK = "REPLACE_RUNTIME_STATE"
STATE_FILES = ("accounts.yaml", "public_tasks.json", "public_sessions.json")


def _read_source(config_dir: Path) -> tuple[list[dict], list[dict], list[dict]]:
    accounts_path = config_dir / "accounts.yaml"
    tasks_path = config_dir / "public_tasks.json"
    sessions_path = config_dir / "public_sessions.json"
    accounts_data = (
        yaml.safe_load(accounts_path.read_text(encoding="utf-8")) or {}
        if accounts_path.is_file()
        else {}
    )
    tasks = (
        json.loads(tasks_path.read_text(encoding="utf-8"))
        if tasks_path.is_file()
        else []
    )
    session_map = (
        json.loads(sessions_path.read_text(encoding="utf-8"))
        if sessions_path.is_file()
        else {}
    )
    accounts = [item for item in accounts_data.get("accounts") or [] if isinstance(item, dict)]
    tasks = [item for item in tasks if isinstance(item, dict)]
    sessions = [item for item in session_map.values() if isinstance(item, dict)]
    return accounts, tasks, sessions


def _source_counts(config_dir: Path) -> dict[str, int]:
    accounts, tasks, sessions = _read_source(config_dir)
    session_accounts = {
        canonical_account_id(
            str(item.get("account_id") or ""), item.get("uid") or 0
        )
        for item in sessions
        if item.get("account_id") or item.get("uid")
    }
    return {
        "accounts": len({
            canonical_account_id(
                str(item.get("account_id") or ""), item.get("uid") or 0
            )
            for item in accounts
        }),
        "tasks": len({str(item.get("task_id") or "") for item in tasks if item.get("task_id")}),
        # 同一账号只保留一个有效 token，和仓库登录契约一致。
        "sessions": len(session_accounts),
    }


def _backup(config_dir: Path, backup_root: Path) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = backup_root / f"runtime-state-before-postgres-{timestamp}"
    target.mkdir(parents=True, exist_ok=False)
    for name in STATE_FILES:
        source = config_dir / name
        if source.is_file():
            shutil.copy2(source, target / name)
    return target


def _truncate() -> None:
    from src.postgres_state_repository import _pool

    with _pool().connection() as connection, connection.transaction():
        connection.execute(
            "TRUNCATE runtime_public_sessions, runtime_public_tasks, runtime_accounts "
            "RESTART IDENTITY"
        )


def _import(config_dir: Path) -> dict[str, int]:
    accounts, tasks, sessions = _read_source(config_dir)
    account_repository = PostgresAccountRepository()
    task_repository = PostgresPublicTaskRepository()
    session_repository = PostgresPublicSessionRepository()
    if accounts:
        account_repository.upsert_many(accounts)
    if tasks:
        task_repository.upsert_many(tasks)
    # 从旧到新导入；同账号后出现的 token 替换旧 token，并合并会话字段。
    sessions.sort(key=lambda item: float(item.get("last_seen") or 0))
    if sessions:
        session_repository.put_many(sessions)
    return runtime_state_counts()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=("init", "import", "verify"),
        help="init 只建表；import 备份并导入；verify 校验记录数",
    )
    parser.add_argument("--config-dir", type=Path, default=ROOT / "config")
    parser.add_argument(
        "--backup-root",
        type=Path,
        default=ROOT / "config" / "backups",
    )
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--replace-ack", default="")
    args = parser.parse_args()

    # 提前校验，错误信息中不会打印包含密码的连接地址。
    state_database_url()
    ensure_runtime_state_schema()
    if args.action == "init":
        print(json.dumps(runtime_state_counts(), ensure_ascii=False))
        return

    config_dir = args.config_dir.expanduser().resolve()
    expected = _source_counts(config_dir)
    if args.action == "verify":
        actual = runtime_state_counts()
        if actual != expected:
            raise SystemExit(
                "校验失败: "
                + json.dumps({"expected": expected, "actual": actual}, ensure_ascii=False)
            )
        print(json.dumps({"verified": True, "counts": actual}, ensure_ascii=False))
        return

    current = runtime_state_counts()
    if any(current.values()):
        if not args.replace or args.replace_ack != REPLACE_ACK:
            raise SystemExit(
                "目标运行状态表非空；确认替换时必须同时传入 "
                "--replace --replace-ack REPLACE_RUNTIME_STATE"
            )
    backup = _backup(config_dir, args.backup_root.expanduser().resolve())
    if any(current.values()):
        _truncate()
    actual = _import(config_dir)
    if actual != expected:
        raise SystemExit(
            "导入后校验失败: "
            + json.dumps({"expected": expected, "actual": actual}, ensure_ascii=False)
        )
    print(json.dumps({
        "imported": True,
        "counts": actual,
        "backup": str(backup),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
