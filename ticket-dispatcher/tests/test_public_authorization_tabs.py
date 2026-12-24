"""同一浏览器多个用户端页面的授权不得互相覆盖。"""
import sqlite3

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from src import api as api_mod
from src.admin_auth import AdminAuthService
from src.cpp_business import router as cpp


@pytest.fixture
def authorization_app(tmp_path, monkeypatch):
    service = AdminAuthService(str(tmp_path / "auth.db"), secret=b"public-tabs-fixture-secret-32-bytes", cookie_secure=False)
    with sqlite3.connect(service.db_path) as db:
        db.execute("INSERT INTO admin_users (username,email,password_hash,role,active,created_at,updated_at) VALUES ('owner','owner@example.com','unused','super_admin',1,1000,1000)")
    service.set_client_code({"id": 1, "role": "super_admin"}, 1, "secure1", ip_address="203.0.113.1")
    monkeypatch.setattr(api_mod, "_admin_auth", service)
    app = FastAPI()
    app.add_api_route("/public/authorization/verify", api_mod.public_verify_authorization, methods=["POST"])
    app.add_api_route("/cpp/public/authorization/verify", cpp.verify_authorization, methods=["POST"])
    app.add_api_route("/public/bilibili/sms/send", api_mod.public_sms_send, methods=["POST"])
    app.add_api_route("/cpp/public/login/sms/send", cpp.login_sms_send, methods=["POST"])

    @app.post("/public/check")
    def check_bilibili(body: dict, request: Request):
        return api_mod._public_authorization(body, request)

    @app.post("/cpp/public/check")
    def check_cpp(body: dict, request: Request):
        return cpp._public_grant(body, request)

    return app, service


@pytest.mark.parametrize("prefix", ["/public", "/cpp/public"])
def test_same_code_in_three_pages_keeps_all_grants_valid(authorization_app, prefix):
    app, _ = authorization_app
    browser = TestClient(app, base_url="https://testserver")
    tokens = []
    for _ in range(3):
        response = browser.post(f"{prefix}/authorization/verify", json={"code": "secure1"})
        assert response.status_code == 200
        tokens.append(response.json()["authorization_token"])
        for token in tokens:
            check = browser.post(f"{prefix}/check", json={"authorization_token": token})
            assert check.status_code == 200, "另一个页面输入同一授权码不应使已验证页面失效"
            assert check.json()["id"] == 1
    # 真实登录入口也必须接受所有页面的许可；缺少手机号时只做本地校验，不发送短信。
    login_path = "/public/bilibili/sms/send" if prefix == "/public" else "/cpp/public/login/sms/send"
    for token in tokens:
        checked = browser.post(login_path, json={"authorization_token": token})
        assert checked.status_code == 400
        assert "手机号" in checked.json()["detail"]


@pytest.mark.parametrize("prefix", ["/public", "/cpp/public"])
def test_issuing_a_second_grant_does_not_revoke_first_signed_grant(authorization_app, prefix):
    app, service = authorization_app
    browser = TestClient(app, base_url="https://testserver")
    first = browser.post(f"{prefix}/authorization/verify", json={"code": "secure1"})
    first_binding = next(iter(first.cookies.values()))
    second = browser.post(f"{prefix}/authorization/verify", json={"code": "secure1"})
    second_binding = next(iter(second.cookies.values()))
    assert first_binding != second_binding
    assert service.verify_client_grant(first.json()["authorization_token"], binding=first_binding)["id"] == 1
    print(f"{prefix}: 新许可签发后旧签名许可仍有效；每次签发使用独立绑定值")


@pytest.mark.parametrize("prefix", ["/public", "/cpp/public"])
@pytest.mark.parametrize("reverse_responses", [False, True])
def test_simultaneous_initial_pages_work_with_either_cookie_response_order(authorization_app, prefix, reverse_responses):
    app, _ = authorization_app
    # 两个请求发出时都没有 Cookie，响应随后才进入同一浏览器的共享 Cookie 存储。
    responses = [TestClient(app, base_url="https://testserver").post(f"{prefix}/authorization/verify", json={"code": "secure1"}) for _ in range(2)]
    shared_browser = TestClient(app, base_url="https://testserver")
    for response in responses[::(-1 if reverse_responses else 1)]:
        shared_browser.cookies.update(response.cookies)
    for response in responses:
        check = shared_browser.post(f"{prefix}/check", json={"authorization_token": response.json()["authorization_token"]})
        assert check.status_code == 200


@pytest.mark.parametrize("prefix", ["/public", "/cpp/public"])
def test_copied_grant_is_rejected_in_another_authorized_browser(authorization_app, prefix):
    app, _ = authorization_app
    first_browser = TestClient(app, base_url="https://testserver")
    second_browser = TestClient(app, base_url="https://testserver")
    first = first_browser.post(f"{prefix}/authorization/verify", json={"code": "secure1"})
    second = second_browser.post(f"{prefix}/authorization/verify", json={"code": "secure1"})
    assert second.status_code == 200
    assert second_browser.post(f"{prefix}/check", json={"authorization_token": first.json()["authorization_token"]}).status_code == 401
    assert first_browser.post(f"{prefix}/check", json={"authorization_token": first.json()["authorization_token"]}).status_code == 200


@pytest.mark.parametrize("prefix,legacy_cookie", [("/public", "td_public_auth_binding"), ("/cpp/public", "td_cpp_auth_binding")])
def test_pre_upgrade_grants_survive_verification_in_another_tab(authorization_app, prefix, legacy_cookie):
    app, service = authorization_app
    binding = "legacy-binding-fixture"
    old = service.issue_client_grant("secure1", binding=binding)
    browser = TestClient(app, base_url="https://testserver")
    browser.cookies.set(legacy_cookie, binding, domain="testserver.local", path=f"{prefix}/")
    assert browser.post(f"{prefix}/check", json={"authorization_token": old["authorization_token"]}).status_code == 200
    assert browser.post(f"{prefix}/authorization/verify", json={"code": "secure1"}).status_code == 200
    assert browser.post(f"{prefix}/check", json={"authorization_token": old["authorization_token"]}).status_code == 200


@pytest.mark.parametrize("prefix", ["/public", "/cpp/public"])
def test_binding_cookie_keeps_security_flags_and_grant_expiry(authorization_app, prefix):
    app, _ = authorization_app
    response = TestClient(app, base_url="https://testserver").post(f"{prefix}/authorization/verify", json={"code": "secure1"})
    header = response.headers["set-cookie"].lower()
    assert "httponly" in header
    assert "secure" in header
    assert "samesite=strict" in header
    assert f"path={prefix}/" in header
    assert f'max-age={response.json()["expires_in"]}' in header
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("prefix", ["/public", "/cpp/public"])
def test_authorization_expiry_still_invalidates_all_pages(authorization_app, prefix, monkeypatch):
    from src import admin_auth
    app, _ = authorization_app
    browser = TestClient(app, base_url="https://testserver")
    tokens = [browser.post(f"{prefix}/authorization/verify", json={"code": "secure1"}).json()["authorization_token"] for _ in range(2)]
    expired_time = admin_auth._now() + admin_auth.PUBLIC_AUTH_GRANT_TTL + 1
    monkeypatch.setattr(admin_auth, "_now", lambda: expired_time)
    for token in tokens:
        assert browser.post(f"{prefix}/check", json={"authorization_token": token}).status_code == 401


@pytest.mark.parametrize("prefix", ["/public", "/cpp/public"])
def test_replacing_authorization_code_revokes_all_pages(authorization_app, prefix):
    app, service = authorization_app
    browser = TestClient(app, base_url="https://testserver")
    tokens = [browser.post(f"{prefix}/authorization/verify", json={"code": "secure1"}).json()["authorization_token"] for _ in range(2)]
    service.set_client_code({"id": 1, "role": "super_admin"}, 1, "secure2", ip_address="203.0.113.1")
    for token in tokens:
        assert browser.post(f"{prefix}/check", json={"authorization_token": token}).status_code == 401
