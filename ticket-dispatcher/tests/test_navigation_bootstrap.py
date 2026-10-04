import pytest
from fastapi import HTTPException
from starlette.requests import Request
from starlette.middleware.gzip import GZipMiddleware

from src import api as api_mod
from src.platform import xianyu as xianyu_mod


def _request(user):
    request = Request({"type": "http", "headers": []})
    request.state.admin_user = user
    return request


def test_large_navigation_payloads_are_compressed():
    assert any(middleware.cls is GZipMiddleware for middleware in api_mod.app.user_middleware)


def test_navigation_bootstrap_returns_only_requested_fresh_parts(monkeypatch):
    monkeypatch.setattr(
        api_mod,
        "_navigation_bootstrap_loaders",
        lambda request: {
            "core": lambda: {"workers": {}, "accounts": {}, "metrics": {}},
            "instances": lambda: {"tasks": [{"task_id": "fresh-task"}]},
            "settings": lambda: {"push": {}},
            "audit": lambda: {"results": [], "applications": []},
            "adminUsers": lambda: [{"id": 1}],
            "ticketCatalog": lambda: [{"project_id": 100}],
        },
    )

    payload = api_mod.admin_navigation_bootstrap(
        request=_request({"id": 1, "role": "super_admin"}),
        parts="core,instances",
    )

    assert set(payload["parts"]) == {"core", "instances"}
    assert set(payload["parts"]["core"]) == {"workers", "accounts", "metrics"}
    assert payload["parts"]["instances"]["tasks"][0]["task_id"] == "fresh-task"
    assert payload["generated_at"] > 0
    assert payload["covered_parts"] == []


def test_navigation_bootstrap_rejects_unknown_parts(monkeypatch):
    monkeypatch.setattr(api_mod, "_navigation_bootstrap_loaders", lambda request: {"core": lambda: {}})

    with pytest.raises(HTTPException) as error:
        api_mod.admin_navigation_bootstrap(
            request=_request({"id": 1, "role": "super_admin"}),
            parts="core,unknown",
        )

    assert error.value.status_code == 400


def test_navigation_bootstrap_allows_regular_admin_read_only_management_parts(monkeypatch):
    monkeypatch.setattr(
        api_mod,
        "_navigation_bootstrap_loaders",
        lambda request: {
            "adminUsers": lambda: [],
            "ticketCatalog": lambda: [],
        },
    )

    payload = api_mod.admin_navigation_bootstrap(
        request=_request({"id": 2, "role": "admin"}),
        parts="adminUsers,ticketCatalog",
    )

    assert payload["parts"] == {"adminUsers": [], "ticketCatalog": []}


def test_first_screen_loaders_merge_revenue_and_management_data(monkeypatch):
    user = {"id": 7, "role": "admin"}
    request = _request(user)
    monkeypatch.setattr(api_mod, "_request_admin", lambda _request: user)
    monkeypatch.setattr(api_mod, "history_audit_attempts", lambda _request: [{"job_id": "j1"}])
    monkeypatch.setattr(api_mod, "history_audit_applications", lambda _request: [{"id": "a1"}])
    monkeypatch.setattr(api_mod, "admin_ticket_catalog", lambda _request: [{"project_id": 100}])
    monkeypatch.setattr(api_mod._admin_auth, "management_users_for", lambda _user: [{"id": 7}])
    monkeypatch.setattr(api_mod._admin_auth, "invitation_code_for", lambda _user: {"invitation_code": "ABC123"})
    monkeypatch.setattr(
        xianyu_mod,
        "xianyu_cached_revenue_snapshot",
        lambda _request, audit=None: {
            "session": {"connected": True},
            "orders": [{"order_id": "1"}],
        },
    )
    monkeypatch.setattr(
        xianyu_mod,
        "xianyu_management_snapshot",
        lambda _request: {"session": {"connected": True}, "sessions": [{"owner_admin_id": 7}]},
    )

    loaders = api_mod._navigation_bootstrap_loaders(request)

    assert loaders["revenue"]() == {
        "audit": {"results": [{"job_id": "j1"}], "applications": [{"id": "a1"}]},
        "session": {"connected": True},
        "orders": [{"order_id": "1"}],
    }
    assert loaders["management"]() == {
        "users": [{"id": 7}],
        "invitation_code": "ABC123",
        "xianyu_session": {"connected": True},
        "xianyu_sessions": [{"owner_admin_id": 7}],
        "ticket_catalog": [{"project_id": 100}],
    }
