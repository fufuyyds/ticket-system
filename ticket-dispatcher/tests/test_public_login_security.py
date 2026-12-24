"""用户端登录授权边界与防绕过契约。"""

from types import SimpleNamespace
import sqlite3

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from src import api as api_mod
from src.admin_auth import AdminAuthService
from src.public_auth_binding import grant_binding_cookie_name
from src.rate_limit import PublicRateLimiter


def _request(cookies: dict | None = None):
    return SimpleNamespace(cookies=cookies or {})


@pytest.mark.parametrize(
    ("handler", "body"),
    [
        (api_mod.public_sms_captcha, {}),
        (api_mod.public_sms_send, {"phone": "13800000000"}),
        (api_mod.public_sms_login, {"phone": "13800000000", "code": "123456"}),
        (api_mod.public_qr_gen, {}),
        (api_mod.public_qr_poll, {"qrcode_key": "qr-key"}),
        (api_mod.public_update_task, {"phone": "13800000000", "task_id": "task-1"}),
    ],
)
def test_every_public_login_or_update_path_rejects_missing_authorization(handler, body):
    with pytest.raises(HTTPException) as denied:
        handler(body, _request())
    assert denied.value.status_code == 401


def test_bearer_grant_without_http_only_browser_binding_is_rejected(monkeypatch):
    verified = []
    monkeypatch.setattr(
        api_mod._admin_auth,
        "verify_client_grant",
        lambda *_args, **_kwargs: verified.append(True),
    )

    with pytest.raises(HTTPException) as denied:
        api_mod._public_authorization(
            {"authorization_token": "signed-but-replayed-token"},
            _request(),
        )

    assert denied.value.status_code == 401
    assert verified == []


def test_authorization_endpoint_sets_binding_cookie_required_by_grant(
    tmp_path,
    monkeypatch,
):
    service = AdminAuthService(
        str(tmp_path / "auth.db"),
        secret=b"test-secret-that-is-long-enough-for-public-binding",
        cookie_secure=False,
    )
    now = 1_000_000
    with sqlite3.connect(service.db_path) as db:
        db.execute(
            """
            INSERT INTO admin_users
                (username, email, password_hash, role, active, created_at, updated_at)
            VALUES ('owner', 'owner@example.com', 'unused', 'super_admin', 1, ?, ?)
            """,
            (now, now),
        )
    service.set_client_code(
        {"id": 1, "role": "super_admin"},
        1,
        "secure1",
        ip_address="203.0.113.10",
    )
    monkeypatch.setattr(api_mod, "_admin_auth", service)
    monkeypatch.setattr(
        api_mod,
        "_public_rate_limiter",
        PublicRateLimiter(window_seconds=60, default_limit=20),
    )

    client = TestClient(api_mod.app, base_url="https://testserver")
    response = client.post(
        "/public/authorization/verify",
        json={"code": "secure1"},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    cookie_name = grant_binding_cookie_name(api_mod._PUBLIC_AUTH_BINDING_COOKIE, response.json()["authorization_token"])
    binding = response.cookies.get(cookie_name)
    assert binding
    owner = api_mod._public_authorization(
        {"authorization_token": response.json()["authorization_token"]},
        _request({cookie_name: binding}),
    )
    assert owner["id"] == 1
