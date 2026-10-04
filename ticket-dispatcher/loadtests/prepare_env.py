"""创建完全隔离、可重复的压测业务数据。"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

from .safety import MARKER_NAME, production_config_dir


DEFAULT_PASSWORD = "LoadTest-Only-2026!"
PROJECT_ID = 1004021
SCREEN_ID = 10
SKU_ID = 101


def _phone(index: int) -> str:
    return f"139{index % 100_000_000:08d}"


def _uid(index: int) -> int:
    return 900_000_000 + index


def _write_json(path: Path, value) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def prepare(config_dir: Path, public_users: int, admin_users: int, reset: bool) -> Path:
    config_dir = config_dir.expanduser().resolve()
    if config_dir == production_config_dir():
        raise RuntimeError("拒绝覆盖生产 config 目录")
    if config_dir.exists() and any(config_dir.iterdir()):
        marker = config_dir / MARKER_NAME
        if not reset:
            raise RuntimeError("目标目录非空；请换新目录，或对已标记目录使用 --reset")
        if not marker.is_file():
            raise RuntimeError("拒绝清理没有压测标记的目录")
        shutil.rmtree(config_dir)
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / MARKER_NAME).write_text("isolated load-test data\n", encoding="utf-8")

    from src import admin_auth as auth_mod
    from src.admin_auth import AdminAuthService

    service = AdminAuthService(
        str(config_dir / "admin_auth.db"),
        secret=b"load-test-secret-not-for-production-0123456789",
        cookie_secure=False,
    )
    users = service.list_users()
    now = int(time.time())
    if not users:
        with service._connect() as db:
            db.execute(
                """
                INSERT INTO admin_users
                    (username, email, password_hash, role, active, created_at, updated_at)
                VALUES (?, ?, ?, 'super_admin', 1, ?, ?)
                """,
                (
                    "load_super",
                    "load-super@example.invalid",
                    auth_mod._password_hash(DEFAULT_PASSWORD),
                    now,
                    now,
                ),
            )
        service._ensure_invitation_codes()
        users = service.list_users()
    super_user = next(user for user in users if user["role"] == "super_admin")

    # 1 位超管、最多 5 位一级代理，其余为二级代理，覆盖真实可见范围。
    level_one_ids: list[int] = []
    with service._connect() as db:
        for index in range(1, admin_users):
            parent_id = None
            if index > min(5, admin_users - 1) and level_one_ids:
                parent_id = level_one_ids[(index - 1) % len(level_one_ids)]
            cursor = db.execute(
                """
                INSERT INTO admin_users
                    (username, email, password_hash, role, active,
                     parent_admin_id, invited_by_admin_id, created_at, updated_at)
                VALUES (?, ?, ?, 'admin', 1, ?, ?, ?, ?)
                """,
                (
                    f"load_admin_{index:02d}",
                    f"load-admin-{index:02d}@example.invalid",
                    auth_mod._password_hash(DEFAULT_PASSWORD),
                    parent_id,
                    int(super_user["id"]),
                    now + index,
                    now + index,
                ),
            )
            user_id = int(cursor.lastrowid)
            if index <= min(5, admin_users - 1):
                level_one_ids.append(user_id)

    service._ensure_invitation_codes()
    all_users = sorted(service.list_users(), key=lambda item: int(item["id"]))
    actor = next(user for user in all_users if user["role"] == "super_admin")
    admins = []
    for index, user in enumerate(all_users[:admin_users]):
        code = f"LT{int(user['id']):04d}SAFE{index:02d}"
        service.set_client_code(actor, int(user["id"]), code, ip_address="127.0.0.1")
        admins.append({
            "id": int(user["id"]),
            "username": user["username"],
            "email": user["email"],
            "password": DEFAULT_PASSWORD,
            "role": user["role"],
            "parent_admin_id": user.get("parent_admin_id"),
            "authorization_code": code,
            "seed_account_id": f"bili_{980_000_000 + index}",
        })

    accounts = []
    sessions = []
    public_manifest = []
    for index in range(public_users):
        admin = admins[index % len(admins)]
        uid = _uid(index)
        phone = _phone(index)
        token = f"load-session-{index:06d}-isolated"
        account_id = f"bili_{uid}"
        accounts.append({
            "account_id": account_id,
            "program": "bhyg",
            "uid": uid,
            "username": f"压测用户{index:04d}",
            "phone": phone,
            "cookie": {
                "sess_data": f"mock-sess-{uid}",
                "bili_jct": f"mock-csrf-{uid}",
                "DedeUserID": str(uid),
            },
            "buyers": [{
                "id": 1,
                "name": f"购票人{index:04d}",
                "tel": phone,
                "personal_id": f"31010119900101{index % 10_000:04d}",
                "id_type": 0,
                "uid": str(uid),
            }],
            "status": "ready",
            "cookie_status": "valid",
            "owner_admin_id": admin["id"],
            "activity_project_id": PROJECT_ID,
        })
        session = {
            "token": token,
            "account_id": account_id,
            "uid": uid,
            "username": f"压测用户{index:04d}",
            "phone": phone,
            "created_at": time.time(),
            "last_seen": time.time(),
            "owner_admin_id": admin["id"],
        }
        sessions.append(session)
        public_manifest.append({
            "index": index,
            "phone": phone,
            "uid": uid,
            "token": token,
            "account_id": account_id,
            "authorization_code": admin["authorization_code"],
            "owner_admin_id": admin["id"],
        })

    # 管理端手工申请使用独立账号，不能拒绝或修改用户端压测会话的申请。
    for index, admin in enumerate(admins):
        uid = 980_000_000 + index
        phone = f"137{index:08d}"
        accounts.append({
            "account_id": admin["seed_account_id"],
            "program": "bhyg",
            "uid": uid,
            "username": f"管理员压测账号{index:02d}",
            "phone": phone,
            "cookie": {
                "sess_data": f"mock-admin-sess-{uid}",
                "bili_jct": f"mock-admin-csrf-{uid}",
                "DedeUserID": str(uid),
            },
            "buyers": [{
                "id": 1,
                "name": f"管理员购票人{index:02d}",
                "tel": phone,
                "personal_id": f"31010119880101{index:04d}",
                "id_type": 0,
                "uid": str(uid),
            }],
            "status": "ready",
            "cookie_status": "valid",
            "owner_admin_id": admin["id"],
            "activity_project_id": PROJECT_ID,
        })

    _write_json(config_dir / "accounts.yaml", {"accounts": accounts})
    _write_json(config_dir / "settings.yaml", {
        "workers": [],
        "proxy_pools": {},
        "bhyg": {
            "order_interval": 0.3,
            "after_sale_begin_delay": 0.0,
            "debug": False,
            "push_config": {"push_actions": []},
        },
        "push": {"enabled": False, "channels": []},
    })
    _write_json(
        config_dir / "public_sessions.json",
        {session["token"]: session for session in sessions},
    )
    _write_json(config_dir / "public_tasks.json", [])
    _write_json(config_dir / "public_ticket_catalog.json", [{
        "project_id": PROJECT_ID,
        "display_name": "压测专用活动",
        "created_at": time.time(),
        "updated_at": time.time(),
        "created_by": int(super_user["id"]),
    }])

    manifest_path = config_dir / "loadtest-manifest.json"
    _write_json(manifest_path, {
        "generated_at": time.time(),
        "project": {"project_id": PROJECT_ID, "screen_id": SCREEN_ID, "sku_id": SKU_ID},
        "admins": admins,
        "public_users": public_manifest,
    })
    return manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-dir", required=True, type=Path)
    parser.add_argument("--public-users", type=int, default=500)
    parser.add_argument("--admin-users", type=int, default=20)
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    if args.public_users < 1 or args.admin_users < 1:
        parser.error("用户数和管理员数必须大于 0")
    manifest = prepare(args.config_dir, args.public_users, args.admin_users, args.reset)
    print(manifest)


if __name__ == "__main__":
    main()
