"""管理端 History 路由直接刷新与同名 API 的内容协商测试。"""

import re
from pathlib import Path

from fastapi.responses import HTMLResponse
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src import api as api_mod


def test_all_vue_history_routes_are_known_dashboard_navigation_paths():
    router_source = (
        Path(__file__).resolve().parents[1] / "dashboard/src/router.js"
    ).read_text(encoding="utf-8")
    vue_paths = set(re.findall(r"\{ path: '([^']+)'", router_source))
    assert vue_paths <= api_mod._ADMIN_DASHBOARD_PATHS


def test_accounts_browser_refresh_serves_dashboard_but_api_stays_protected(monkeypatch):
    monkeypatch.setattr(
        api_mod,
        "_dashboard_index_response",
        lambda: HTMLResponse("<html><body>dashboard</body></html>"),
    )
    client = TestClient(api_mod.app)

    page = client.get(
        "/accounts",
        headers={"Accept": "text/html,application/xhtml+xml"},
    )
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "dashboard" in page.text

    api_response = client.get(
        "/accounts",
        headers={"Accept": "application/json"},
    )
    assert api_response.status_code == 401
    assert api_response.json() == {"detail": "请先登录管理端"}


def test_admin_dashboard_entry_is_not_cached_between_builds():
    response = api_mod._dashboard_index_response()
    assert response.headers["cache-control"] == "no-store"


def test_global_api_middleware_applies_level_one_perspective(monkeypatch):
    seen = []
    actual_user = {
        "id": 7,
        "username": "root",
        "role": "super_admin",
        "visible_owner_ids": None,
    }

    monkeypatch.setattr(api_mod._admin_auth, "verify_access", lambda _token: actual_user)

    def apply_perspective(user, perspective):
        seen.append((user["role"], perspective))
        return {
            **user,
            "actual_role": "super_admin",
            "role": "admin",
            "agent_level": 1,
            "visible_owner_ids": [7],
        }

    monkeypatch.setattr(api_mod._admin_auth, "apply_perspective", apply_perspective)
    client = TestClient(api_mod.app)
    response = client.get(
        "/admin/bhyg/settings",
        headers={
            "Authorization": "Bearer test-token",
            "X-Admin-Perspective": "level_one",
        },
    )

    assert seen == [("super_admin", "level_one")]
    assert response.status_code == 403
    assert response.json() == {"detail": "全局运行参数仅超级管理员可以查看"}


def test_spa_fallback_serves_known_routes_and_rejects_unknown_endpoints(monkeypatch, tmp_path):
    """按照生产启动顺序挂载兜底，防止不存在的接口被误认为正常网页。"""
    (tmp_path / 'index.html').write_text('<html>dashboard</html>', encoding='utf-8')
    monkeypatch.setattr(api_mod, 'DASHBOARD_ADMIN_DIST', str(tmp_path))
    monkeypatch.setattr(api_mod, '_dashboard_routes_installed', False)
    application = FastAPI()
    api_mod._install_dashboard_routes(application)
    client = TestClient(application)
    for path in ['/', '/accounts', '/ticket-fufu/', '/ticket-fufu/accounts', '/ticket-fufu/management']:
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers['cache-control'] == 'no-store'
    for path in ['/nonexistent/download', '/unknown-api/exchange', '/assets/missing.js']:
        assert client.get(path).status_code == 404, path
