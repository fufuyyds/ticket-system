"""管理端双 Token、注册与角色边界测试。"""
import base64
import hashlib
import os
import sqlite3

import pytest
from fastapi import FastAPI, HTTPException, Response
from fastapi.testclient import TestClient

from src import admin_auth as auth_mod
from src.admin_auth import (
    CSRF_COOKIE,
    REFRESH_COOKIE,
    AdminAuthService,
    _session_response,
    create_auth_router,
)


def _service(tmp_path, sent):
    return AdminAuthService(
        str(tmp_path / "admin_auth.db"),
        secret=b"test-secret-that-is-long-enough-for-hmac-signing",
        access_ttl=600,
        refresh_ttl=3600,
        cookie_secure=False,
        send_email=lambda email, code: sent.append((email, code)),
        verify_geetest=lambda scene, payload: payload["lot_number"].startswith(
            f"test-{scene}-lot-"
        ),
    )


def _geetest(scene, marker):
    return {
        "lot_number": f"test-{scene}-lot-{marker}",
        "captcha_output": "output",
        "pass_token": "pass",
        "gen_time": "1722100000",
    }


def _legacy_scrypt_hash(password: str) -> str:
    salt = b"fixed-legacy-salt"
    derived = hashlib.scrypt(
        password.encode(),
        salt=salt,
        n=2**15,
        r=8,
        p=1,
        dklen=32,
        maxmem=64 * 1024 * 1024,
    )
    encode = lambda value: base64.urlsafe_b64encode(value).rstrip(b"=").decode()
    return f"scrypt$32768$8$1${encode(salt)}${encode(derived)}"


def _register(service, sent, username="admin01", email="admin01@example.com"):
    invitation_code = _registration_invitation_code(service)
    return _register_with_invitation(
        service,
        sent,
        invitation_code,
        username=username,
        email=email,
    )


def _register_with_invitation(
    service,
    sent,
    invitation_code,
    *,
    username,
    email,
):
    service.request_registration_code(
        username,
        email,
        _geetest("register", username),
        invitation_code,
    )
    code = sent[-1][1]
    return service.register(
        username,
        email,
        "correct-horse-battery",
        code,
        invitation_code,
    )


def _registration_invitation_code(service):
    """空测试库先放入系统引导超级管理员，再通过真实邀请码注册。"""
    users = service.list_users()
    super_user = next((user for user in users if user["role"] == "super_admin"), None)
    if not super_user:
        now = auth_mod._now()
        with service._connect() as db:
            cursor = db.execute(
                """
                INSERT INTO admin_users
                    (username, email, password_hash, role, active, created_at, updated_at)
                VALUES ('系统超级管理员', 'bootstrap@example.com', ?,
                        'super_admin', 1, ?, ?)
                """,
                (auth_mod._password_hash("bootstrap-password-123"), now, now),
            )
            super_id = int(cursor.lastrowid)
        service._ensure_invitation_codes()
    else:
        super_id = int(super_user["id"])
    return service.invitation_code_for({"id": super_id})["invitation_code"]


def _open_fds_for(path):
    fd_root = "/proc/self/fd"
    if not os.path.isdir(fd_root):
        pytest.skip("该回归测试需要 Linux /proc 文件描述符视图")
    target = os.path.realpath(path)
    count = 0
    for name in os.listdir(fd_root):
        try:
            linked = os.path.realpath(os.path.join(fd_root, name))
        except OSError:
            continue
        if linked == target or linked.startswith(f"{target}-"):
            count += 1
    return count


def test_repeated_admin_queries_close_sqlite_connections(tmp_path):
    service = _service(tmp_path, [])
    baseline = _open_fds_for(service.db_path)

    for _ in range(50):
        service.owner_name(1)

    assert _open_fds_for(service.db_path) <= baseline + 2


def test_owner_names_resolves_a_batch_with_one_connection(tmp_path, monkeypatch):
    service = _service(tmp_path, [])
    original_connect = service._connect
    connection_count = 0

    def counted_connect():
        nonlocal connection_count
        connection_count += 1
        return original_connect()

    monkeypatch.setattr(service, "_connect", counted_connect)

    names = service.owner_names([1, 1, 999999])

    assert names[1]
    assert names[999999] == "已删除管理员"
    assert connection_count == 1


def test_registration_is_always_admin_and_access_token_is_verified(tmp_path):
    sent = []
    service = _service(tmp_path, sent)

    user = _register(service, sent)
    assert user["role"] == "admin"
    with sqlite3.connect(service.db_path) as db:
        stored_hash = db.execute(
            "SELECT password_hash FROM admin_users WHERE id=?", (user["id"],)
        ).fetchone()[0]
    assert stored_hash.startswith("$argon2id$")

    session = service.login(
        "admin01@example.com",
        "correct-horse-battery",
        ip_address="203.0.113.10",
        user_agent="pytest",
    )
    verified = service.verify_access(session.access_token)
    assert verified["id"] == user["id"]
    assert verified["role"] == "admin"

    # 32 字节 HMAC 的 Base64URL 末字符只有高 4 位有效。选择同组的另一个
    # 字符，确保文本被篡改但宽松解码器会得到相同字节，锁定非规范编码绕过。
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    last_index = alphabet.index(session.access_token[-1])
    replacement = alphabet[(last_index & ~3) | ((last_index + 1) & 3)]
    tampered = session.access_token[:-1] + replacement
    with pytest.raises(HTTPException) as exc:
        service.verify_access(tampered)
    assert exc.value.status_code == 401


def test_invitation_codes_create_two_level_agent_hierarchy_and_visibility(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    super_code = _registration_invitation_code(service)
    super_user = next(user for user in service.list_users() if user["role"] == "super_admin")

    level_one = _register_with_invitation(
        service,
        sent,
        super_code,
        username="一级甲",
        email="level1@example.com",
    )
    assert level_one["agent_level"] == 1
    assert level_one["parent_admin_id"] is None
    assert level_one["invited_by_admin_id"] == super_user["id"]

    level_one_code = service.invitation_code_for(level_one)["invitation_code"]
    level_two = _register_with_invitation(
        service,
        sent,
        level_one_code,
        username="二级甲",
        email="level2-a@example.com",
    )
    assert level_two["agent_level"] == 2
    assert level_two["parent_admin_id"] == level_one["id"]
    assert level_two["invited_by_admin_id"] == level_one["id"]

    # 二级代理的邀请码继续在同一个一级团队内创建二级代理，不产生第三级。
    level_two_code = service.invitation_code_for(level_two)["invitation_code"]
    sibling = _register_with_invitation(
        service,
        sent,
        level_two_code,
        username="二级乙",
        email="level2-b@example.com",
    )
    assert sibling["agent_level"] == 2
    assert sibling["parent_admin_id"] == level_one["id"]
    assert sibling["invited_by_admin_id"] == level_two["id"]

    level_one_session = service.login(
        "level1@example.com",
        "correct-horse-battery",
        ip_address="203.0.113.20",
        user_agent="pytest",
    )
    verified_level_one = service.verify_access(level_one_session.access_token)
    assert set(verified_level_one["visible_owner_ids"]) == {
        level_one["id"],
        level_two["id"],
        sibling["id"],
    }
    directory = service.owner_directory_for(verified_level_one)
    assert {user["id"] for user in directory} == set(
        verified_level_one["visible_owner_ids"]
    )
    assert all("email" not in user and "invitation_code" not in user for user in directory)

    level_two_session = service.login(
        "level2-a@example.com",
        "correct-horse-battery",
        ip_address="203.0.113.21",
        user_agent="pytest",
    )
    assert service.verify_access(level_two_session.access_token)["visible_owner_ids"] == [
        level_two["id"]
    ]


def test_existing_accounts_receive_unique_encrypted_six_character_invites(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    _registration_invitation_code(service)
    _register(service, sent, "代理甲", "agent-a@example.com")
    _register(service, sent, "代理乙", "agent-b@example.com")

    users = service.list_users()
    codes = [user["invitation_code"] for user in users]
    assert len(set(codes)) == len(users)
    assert all(auth_mod.INVITATION_CODE_RE.fullmatch(code) for code in codes)
    assert all(any(char.isalpha() for char in code) for code in codes)
    assert all(any(char.isdigit() for char in code) for code in codes)
    with sqlite3.connect(service.db_path) as db:
        encrypted = db.execute(
            "SELECT code_hash, code_ciphertext FROM admin_invitation_codes"
        ).fetchall()
    assert len(encrypted) == len(users)
    assert all(code not in value for code in codes for row in encrypted for value in row)


def test_refresh_rotates_and_reuse_revokes_the_family(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    _register(service, sent)
    first = service.login(
        "admin01@example.com",
        "correct-horse-battery",
        ip_address="203.0.113.10",
        user_agent="pytest",
    )

    second = service.refresh(
        first.refresh_token,
        first.csrf_token,
        ip_address="203.0.113.10",
        user_agent="pytest",
    )
    assert second.refresh_token != first.refresh_token

    with pytest.raises(HTTPException) as reused:
        service.refresh(
            first.refresh_token,
            first.csrf_token,
            ip_address="203.0.113.10",
            user_agent="pytest",
        )
    assert reused.value.status_code == 401

    with pytest.raises(HTTPException) as family_revoked:
        service.refresh(
            second.refresh_token,
            second.csrf_token,
            ip_address="203.0.113.10",
            user_agent="pytest",
        )
    assert family_revoked.value.status_code == 401


def test_remember_password_controls_cookie_persistence_and_survives_refresh(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    _register(service, sent)

    session_only = service.login(
        "admin01@example.com",
        "correct-horse-battery",
        ip_address="203.0.113.10",
        user_agent="pytest",
        remember_password=False,
    )
    session_response = Response()
    _session_response(session_response, session_only, secure=True)
    session_cookies = session_response.headers.getlist("set-cookie")
    assert all("Max-Age" not in cookie for cookie in session_cookies)

    persistent = service.login(
        "admin01@example.com",
        "correct-horse-battery",
        ip_address="203.0.113.10",
        user_agent="pytest",
        remember_password=True,
    )
    rotated = service.refresh(
        persistent.refresh_token,
        persistent.csrf_token,
        ip_address="203.0.113.10",
        user_agent="pytest",
    )
    assert rotated.remember_password is True

    persistent_response = Response()
    _session_response(persistent_response, rotated, secure=True)
    persistent_cookies = persistent_response.headers.getlist("set-cookie")
    assert len(persistent_cookies) == 2
    assert all("Max-Age=3600" in cookie for cookie in persistent_cookies)
    assert any(cookie.startswith(f"{REFRESH_COOKIE}=") for cookie in persistent_cookies)
    assert any(cookie.startswith(f"{CSRF_COOKIE}=") for cookie in persistent_cookies)


def test_only_super_admin_can_manage_other_admins(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    first = _register(service, sent, "admin01", "admin01@example.com")
    second = _register(service, sent, "admin02", "admin02@example.com")

    with sqlite3.connect(service.db_path) as db:
        db.execute(
            "UPDATE admin_users SET role='super_admin' WHERE id=?",
            (first["id"],),
        )
    actor = service.verify_access(
        service.login(
            "admin01@example.com",
            "correct-horse-battery",
            ip_address="203.0.113.10",
            user_agent="pytest",
        ).access_token
    )
    second_session = service.login(
        "admin02@example.com",
        "correct-horse-battery",
        ip_address="203.0.113.11",
        user_agent="pytest",
    )
    updated = service.update_user(
        actor,
        second["id"],
        role="super_admin",
        active=True,
        ip_address="203.0.113.10",
    )
    assert updated["role"] == "super_admin"
    with pytest.raises(HTTPException) as stale_access:
        service.verify_access(second_session.access_token)
    assert stale_access.value.status_code == 401

    with pytest.raises(HTTPException) as self_change:
        service.update_user(
            actor,
            first["id"],
            role="admin",
            active=True,
            ip_address="203.0.113.10",
        )
    assert self_change.value.status_code == 400


def test_super_admin_controls_unique_client_codes_and_grants_are_revoked(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    first = _register(service, sent, "admin01", "admin01@example.com")
    second = _register(service, sent, "admin02", "admin02@example.com")
    with sqlite3.connect(service.db_path) as db:
        db.execute("UPDATE admin_users SET role='super_admin' WHERE id=?", (first["id"],))
    actor_access = service.login(
        "admin01@example.com", "correct-horse-battery",
        ip_address="203.0.113.10", user_agent="pytest",
    ).access_token
    actor = service.verify_access(actor_access)

    service.set_client_code(actor, second["id"], "agent-2026-secure", ip_address="203.0.113.10")
    grant = service.issue_client_grant("agent-2026-secure")
    assert service.verify_client_grant(grant["authorization_token"])["id"] == second["id"]
    users = {user["id"]: user for user in service.list_users()}
    assert users[second["id"]]["authorization_code_enabled"] is True
    assert users[second["id"]]["authorization_code"] == "agent-2026-secure"
    with sqlite3.connect(service.db_path) as db:
        stored_hash, stored_ciphertext = db.execute(
            "SELECT code_hash, code_ciphertext FROM admin_client_codes WHERE user_id=?",
            (second["id"],),
        ).fetchone()
    assert stored_hash != "agent-2026-secure"
    assert "agent-2026-secure" not in stored_ciphertext

    app = FastAPI()
    app.include_router(create_auth_router(service))
    response = TestClient(app).get(
        "/auth/admin/users",
        headers={"Authorization": f"Bearer {actor_access}"},
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert next(
        user for user in response.json() if user["id"] == second["id"]
    )["authorization_code"] == "agent-2026-secure"

    service.set_client_code(actor, second["id"], "agent-2027-secure", ip_address="203.0.113.10")
    users = {user["id"]: user for user in service.list_users()}
    assert users[second["id"]]["authorization_code"] == "agent-2027-secure"
    with pytest.raises(HTTPException):
        service.issue_client_grant("agent-2026-secure")
    with pytest.raises(HTTPException) as replaced_grant:
        service.verify_client_grant(grant["authorization_token"])
    assert replaced_grant.value.status_code == 401
    current_grant = service.issue_client_grant("agent-2027-secure")

    service.set_client_code_enabled(actor, second["id"], False, ip_address="203.0.113.10")
    with pytest.raises(HTTPException) as revoked:
        service.verify_client_grant(current_grant["authorization_token"])
    assert revoked.value.status_code == 401
    with pytest.raises(HTTPException):
        service.issue_client_grant("agent-2027-secure")


def test_agent_management_view_is_full_but_scoped_to_self_and_direct_children(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    root = _register(service, sent, "root01", "root01@example.com")
    parent = _register(service, sent, "parent01", "parent01@example.com")
    child = _register(service, sent, "child01", "child01@example.com")
    outsider = _register(service, sent, "outside01", "outside01@example.com")
    with sqlite3.connect(service.db_path) as db:
        db.execute("UPDATE admin_users SET role='super_admin' WHERE id=?", (root["id"],))
        db.execute(
            "UPDATE admin_users SET parent_admin_id=? WHERE id=?",
            (parent["id"], child["id"]),
        )

    root_actor = service.verify_access(service.login(
        "root01@example.com", "correct-horse-battery",
        ip_address="203.0.113.1", user_agent="pytest",
    ).access_token)
    service.set_client_code(root_actor, parent["id"], "parent-code", ip_address="203.0.113.1")
    service.set_client_code(root_actor, child["id"], "child-code", ip_address="203.0.113.1")
    service.set_client_code(root_actor, outsider["id"], "outside-code", ip_address="203.0.113.1")

    parent_actor = service.verify_access(service.login(
        "parent01@example.com", "correct-horse-battery",
        ip_address="203.0.113.2", user_agent="pytest",
    ).access_token)
    visible = service.management_users_for(parent_actor)

    assert {user["id"] for user in visible} == {parent["id"], child["id"]}
    assert {user["authorization_code"] for user in visible} == {"parent-code", "child-code"}
    assert all(user["email"] for user in visible)


def test_web_presence_uses_foreground_leases_and_aggregates_multiple_tabs(
    tmp_path,
    monkeypatch,
):
    sent = []
    service = _service(tmp_path, sent)
    user = _register(service, sent)
    actor = service.verify_access(service.login(
        "admin01@example.com", "correct-horse-battery",
        ip_address="203.0.113.2", user_agent="pytest",
    ).access_token)
    clock = [1_800_000_000]
    monkeypatch.setattr(auth_mod, "_now", lambda: clock[0])

    service.update_web_presence(actor, "foreground_tab_1", True)
    clock[0] += 1
    service.update_web_presence(actor, "foreground_tab_2", True)
    clock[0] += 1
    service.update_web_presence(actor, "foreground_tab_1", False)

    current = next(item for item in service.list_users() if item["id"] == user["id"])
    assert current["online"] is True
    assert current["last_online_at"] == clock[0]

    clock[0] += auth_mod.WEB_PRESENCE_LEASE_SECONDS
    expired = next(item for item in service.list_users() if item["id"] == user["id"])
    assert expired["online"] is False
    assert expired["last_online_at"] == 1_800_000_002


def test_presence_endpoint_requires_auth_and_boolean_foreground_state(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    _register(service, sent)
    session = service.login(
        "admin01@example.com", "correct-horse-battery",
        ip_address="203.0.113.2", user_agent="pytest",
    )
    app = FastAPI()
    app.include_router(create_auth_router(service))
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {session.access_token}"}

    active = client.post(
        "/auth/presence",
        headers=headers,
        json={"client_id": "foreground_tab_1", "active": True},
    )
    assert active.status_code == 200
    assert active.headers["cache-control"] == "no-store"
    assert active.json()["online"] is True

    invalid = client.post(
        "/auth/presence",
        headers=headers,
        json={"client_id": "foreground_tab_1", "active": "true"},
    )
    assert invalid.status_code == 400
    assert client.post(
        "/auth/presence",
        json={"client_id": "foreground_tab_1", "active": True},
    ).status_code == 401


def test_super_admin_level_one_perspective_is_globally_downgraded(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    root = _register(service, sent, "root02", "root02@example.com")
    child = _register(service, sent, "child02", "child02@example.com")
    outsider = _register(service, sent, "outside02", "outside02@example.com")
    with sqlite3.connect(service.db_path) as db:
        db.execute("UPDATE admin_users SET role='super_admin' WHERE id=?", (root["id"],))
        db.execute(
            "UPDATE admin_users SET parent_admin_id=? WHERE id=?",
            (root["id"], child["id"]),
        )

    session = service.login(
        "root02@example.com",
        "correct-horse-battery",
        ip_address="203.0.113.30",
        user_agent="pytest",
    )
    headers = {
        "Authorization": f"Bearer {session.access_token}",
        "X-Admin-Perspective": "level_one",
    }
    app = FastAPI()
    app.include_router(create_auth_router(service))
    client = TestClient(app)

    response = client.get("/auth/admin/management-users", headers=headers)
    assert response.status_code == 200
    assert {user["id"] for user in response.json()} == {root["id"], child["id"]}
    assert outsider["id"] not in {user["id"] for user in response.json()}

    forbidden = client.patch(
        f"/auth/admin/users/{outsider['id']}",
        headers=headers,
        json={"active": False},
    )
    assert forbidden.status_code == 403

    ticket_response = client.post("/auth/ws-ticket", headers=headers)
    assert ticket_response.status_code == 200
    websocket_actor = service.consume_ws_ticket(ticket_response.json()["ticket"])
    assert websocket_actor["actual_role"] == "super_admin"
    assert websocket_actor["role"] == "admin"
    assert set(websocket_actor["visible_owner_ids"]) == {root["id"], child["id"]}


def test_client_authorization_requires_six_character_code_and_binds_grant(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    first = _register(service, sent, "admin01", "admin01@example.com")
    second = _register(service, sent, "admin02", "admin02@example.com")
    with sqlite3.connect(service.db_path) as db:
        db.execute("UPDATE admin_users SET role='super_admin' WHERE id=?", (first["id"],))
    actor = service.verify_access(service.login(
        "admin01@example.com",
        "correct-horse-battery",
        ip_address="203.0.113.10",
        user_agent="pytest",
    ).access_token)

    with pytest.raises(HTTPException) as weak:
        service.set_client_code(
            actor,
            second["id"],
            "abc-1",
            ip_address="203.0.113.10",
        )
    assert weak.value.status_code == 400

    service.set_client_code(
        actor,
        second["id"],
        "customer-code-2026",
        ip_address="203.0.113.10",
    )
    grant = service.issue_client_grant(
        "customer-code-2026",
        client_id="203.0.113.20",
        binding="browser-binding-a",
    )
    assert service.verify_client_grant(
        grant["authorization_token"],
        binding="browser-binding-a",
    )["id"] == second["id"]
    with pytest.raises(HTTPException) as replayed:
        service.verify_client_grant(
            grant["authorization_token"],
            binding="browser-binding-b",
        )
    assert replayed.value.status_code == 401


def test_client_authorization_failure_lock_survives_service_restart(tmp_path, monkeypatch):
    sent = []
    service = _service(tmp_path, sent)
    monkeypatch.setattr(auth_mod, "_now", lambda: 1_000_000)
    client_id = "198.51.100.25"

    for _ in range(auth_mod.PUBLIC_AUTH_FAILURE_LIMIT):
        with pytest.raises(HTTPException):
            service.issue_client_grant("wrong-code-2026", client_id=client_id)

    restarted = _service(tmp_path, sent)
    with pytest.raises(HTTPException) as locked:
        restarted.issue_client_grant("another-code-2026", client_id=client_id)
    assert locked.value.status_code == 429
    assert int(locked.value.headers["Retry-After"]) == auth_mod.PUBLIC_AUTH_LOCK_SECONDS


def test_registration_accepts_chinese_username_and_rejects_geetest_replay(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    user = _register(service, sent, "运营管理员", "zh@example.com")
    assert user["username"] == "运营管理员"

    with pytest.raises(HTTPException) as replay:
        service.request_registration_code(
            "另一管理员",
            "other@example.com",
            _geetest("register", "运营管理员"),
            _registration_invitation_code(service),
        )
    assert replay.value.status_code == 400


def test_password_reset_requires_login_geetest_and_revokes_sessions(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    user = _register(service, sent)
    existing = service.login(
        "admin01@example.com",
        "correct-horse-battery",
        ip_address="203.0.113.10",
        user_agent="pytest",
        remember_password=True,
    )

    service.request_password_reset_code(
        "admin01@example.com",
        _geetest("login", "password-reset"),
    )
    code = sent[-1][1]
    service.reset_password(
        "admin01@example.com",
        code,
        "new-correct-horse-battery",
    )

    with pytest.raises(HTTPException) as old_password:
        service.login(
            "admin01@example.com",
            "correct-horse-battery",
            ip_address="203.0.113.10",
            user_agent="pytest",
        )
    assert old_password.value.status_code == 401

    with pytest.raises(HTTPException) as old_session:
        service.refresh(
            existing.refresh_token,
            existing.csrf_token,
            ip_address="203.0.113.10",
            user_agent="pytest",
        )
    assert old_session.value.status_code == 401
    with pytest.raises(HTTPException) as old_access:
        service.verify_access(existing.access_token)
    assert old_access.value.status_code == 401

    fresh = service.login(
        "admin01@example.com",
        "new-correct-horse-battery",
        ip_address="203.0.113.10",
        user_agent="pytest",
    )
    assert fresh.user["id"] == user["id"]


def test_super_admin_can_delete_other_admin_but_not_self(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    first = _register(service, sent, "admin01", "admin01@example.com")
    second = _register(service, sent, "admin02", "admin02@example.com")
    with sqlite3.connect(service.db_path) as db:
        db.execute(
            "UPDATE admin_users SET role='super_admin' WHERE id=?",
            (first["id"],),
        )
    actor = service.verify_access(
        service.login(
            "admin01@example.com",
            "correct-horse-battery",
            ip_address="203.0.113.10",
            user_agent="pytest",
        ).access_token
    )

    service.delete_user(
        actor,
        second["id"],
        ip_address="203.0.113.10",
    )
    assert all(user["id"] != second["id"] for user in service.list_users())

    with pytest.raises(HTTPException) as self_delete:
        service.delete_user(
            actor,
            first["id"],
            ip_address="203.0.113.10",
        )
    assert self_delete.value.status_code == 400


def test_login_endpoint_uses_login_geetest_scene(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    _register(service, sent)
    app = FastAPI()
    app.include_router(create_auth_router(service))
    client = TestClient(app)

    response = client.post(
        "/auth/login",
        json={
            "email": "admin01@example.com",
            "password": "correct-horse-battery",
            "geetest": _geetest("login", "sign-in"),
        },
    )
    assert response.status_code == 200
    assert response.json()["user"]["email"] == "admin01@example.com"

    wrong_scene = client.post(
        "/auth/login",
        json={
            "email": "admin01@example.com",
            "password": "correct-horse-battery",
            "geetest": _geetest("register", "wrong-scene"),
        },
    )
    assert wrong_scene.status_code == 400


def test_register_and_login_publish_different_geetest_ids(tmp_path, monkeypatch):
    service = _service(tmp_path, [])
    monkeypatch.setenv("ADMIN_GEETEST_REGISTER_CAPTCHA_ID", "register-id")
    monkeypatch.setenv("ADMIN_GEETEST_REGISTER_CAPTCHA_KEY", "register-key")
    monkeypatch.setenv("ADMIN_GEETEST_LOGIN_CAPTCHA_ID", "login-id")
    monkeypatch.setenv("ADMIN_GEETEST_LOGIN_CAPTCHA_KEY", "login-key")

    register = service.geetest_config("register")
    login = service.geetest_config("login")

    assert register == {
        "scene": "register",
        "configured": True,
        "captcha_id": "register-id",
    }
    assert login == {
        "scene": "login",
        "configured": True,
        "captcha_id": "login-id",
    }


def test_https_refresh_restores_remembered_login(tmp_path):
    sent = []
    service = AdminAuthService(
        str(tmp_path / "admin_auth.db"),
        secret=b"test-secret-that-is-long-enough-for-hmac-signing",
        access_ttl=600,
        refresh_ttl=3600,
        cookie_secure=True,
        send_email=lambda email, code: sent.append((email, code)),
        verify_geetest=lambda scene, payload: payload["lot_number"].startswith(
            f"test-{scene}-lot-"
        ),
    )
    _register(service, sent)
    app = FastAPI()
    app.include_router(create_auth_router(service))
    client = TestClient(app, base_url="https://testserver")

    login = client.post(
        "/auth/login",
        json={
            "email": "admin01@example.com",
            "password": "correct-horse-battery",
            "remember_password": True,
            "geetest": _geetest("login", "remembered-login"),
        },
    )
    assert login.status_code == 200
    assert all(
        "Secure" in cookie
        and "SameSite=strict" in cookie
        and "Max-Age=3600" in cookie
        for cookie in login.headers.get_list("set-cookie")
    )
    assert any(
        cookie.startswith(f"{REFRESH_COOKIE}=") and "HttpOnly" in cookie
        for cookie in login.headers.get_list("set-cookie")
    )

    refresh = client.post(
        "/auth/refresh",
        headers={"X-CSRF-Token": client.cookies.get(CSRF_COOKIE)},
        json={},
    )
    assert refresh.status_code == 200
    assert refresh.json()["user"]["email"] == "admin01@example.com"
    assert refresh.json()["ws_ticket"]
    assert service.consume_ws_ticket(refresh.json()["ws_ticket"])["email"] == "admin01@example.com"


@pytest.mark.parametrize(
    "token",
    [
        "",
        "not-a-jwt",
        "a.b.c",
        "....",
        "x" * 5000,
    ],
)
def test_malformed_access_tokens_are_always_rejected_as_401(tmp_path, token):
    service = _service(tmp_path, [])
    with pytest.raises(HTTPException) as rejected:
        service.verify_access(token)
    assert rejected.value.status_code == 401


def test_repeated_password_guessing_temporarily_locks_account(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    _register(service, sent)

    for _ in range(5):
        with pytest.raises(HTTPException) as wrong:
            service.login(
                "admin01@example.com",
                "definitely-the-wrong-password",
                ip_address="203.0.113.10",
                user_agent="pytest",
            )
        assert wrong.value.status_code == 401

    with pytest.raises(HTTPException) as locked:
        service.login(
            "admin01@example.com",
            "correct-horse-battery",
            ip_address="203.0.113.10",
            user_agent="pytest",
        )
    assert locked.value.status_code == 401
    with sqlite3.connect(service.db_path) as db:
        state = db.execute(
            """
            SELECT failed_login_count, locked_until
            FROM admin_users WHERE email='admin01@example.com'
            """
        ).fetchone()
    assert state[0] == 5
    assert state[1] is not None


def test_short_legacy_password_logs_in_and_is_transparently_rehashed(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    user = _register(service, sent)
    legacy_password = "legacy-pass"
    with sqlite3.connect(service.db_path) as db:
        db.execute(
            "UPDATE admin_users SET password_hash=? WHERE id=?",
            (_legacy_scrypt_hash(legacy_password), user["id"]),
        )

    session = service.login(
        "admin01@example.com",
        legacy_password,
        ip_address="203.0.113.10",
        user_agent="pytest",
    )

    assert session.user["id"] == user["id"]
    with sqlite3.connect(service.db_path) as db:
        upgraded = db.execute(
            "SELECT password_hash FROM admin_users WHERE id=?", (user["id"],)
        ).fetchone()[0]
    assert upgraded.startswith("$argon2id$")


def test_each_admin_has_isolated_push_settings(tmp_path):
    sent = []
    service = _service(tmp_path, sent)
    first = _register(service, sent, "admin01", "admin01@example.com")
    second = _register(service, sent, "admin02", "admin02@example.com")

    first_config = {
        "push_actions": ["server_chan"],
        "server_chan": {"send_key": "SCT-FIRST"},
    }
    second_config = {
        "push_actions": ["pushplus"],
        "pushplus": {"token": "SECOND-TOKEN"},
    }
    service.save_push_config(first["id"], first_config)
    service.save_push_config(second["id"], second_config)

    assert service.load_push_config(first["id"]) == first_config
    assert service.load_push_config(second["id"]) == second_config
    assert service.load_push_config(999999) is None

    with pytest.raises(HTTPException) as unsafe_action:
        service.save_push_config(first["id"], {
            "push_actions": ["run_command"],
            "run_command": {"command": "echo no"},
        })
    assert unsafe_action.value.status_code == 400
