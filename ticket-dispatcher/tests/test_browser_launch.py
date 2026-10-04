import io
import json
from types import SimpleNamespace
import zipfile

import pytest
from fastapi import HTTPException

from src import api as api_mod
from src.browser_launch import BrowserLaunchGrantStore


def test_browser_launch_grant_is_single_use_and_expires():
    store = BrowserLaunchGrantStore(ttl_seconds=60)
    token, grant = store.issue(
        account_id="bili_42",
        account_owner_id=7,
        actor_id=7,
        now=100,
    )

    assert grant.account_id == "bili_42"
    assert store.consume(token, now=120) == grant
    assert store.consume(token, now=121) is None

    expired_token, _grant = store.issue(
        account_id="bili_43",
        account_owner_id=7,
        actor_id=7,
        now=200,
    )
    assert store.consume(expired_token, now=261) is None


def test_browser_helper_exchanges_ticket_without_putting_cookie_in_launch_response(
    monkeypatch,
):
    account = SimpleNamespace(
        uid=42,
        username="测试账号",
        owner_admin_id=7,
        cookie_status="valid",
        cookie={
            "sess_data": "session-secret",
            "bili_jct": "csrf-secret",
            "DedeUserID": "42",
        },
    )
    store = BrowserLaunchGrantStore(ttl_seconds=60)
    request = SimpleNamespace(state=SimpleNamespace(admin_user={"id": 7}))
    monkeypatch.setattr(api_mod, "_browser_launch_grants", store)
    monkeypatch.setattr("src.config.load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(
        api_mod,
        "require_account_access",
        lambda _request, _account_id: {"id": 7},
    )

    launch = api_mod.issue_account_browser_launch("bili_42", request)

    assert launch["account_id"] == "bili_42"
    assert "cookie" not in launch
    assert "session-secret" not in json.dumps(launch)

    response = api_mod.exchange_browser_launch({"ticket": launch["ticket"]})
    payload = json.loads(response.body)
    assert payload["account"] == {
        "id": "bili_42",
        "uid": "42",
        "username": "测试账号",
    }
    assert {cookie["name"] for cookie in payload["cookies"]} == {
        "SESSDATA",
        "bili_jct",
        "DedeUserID",
    }
    assert all(cookie["domain"] == ".bilibili.com" for cookie in payload["cookies"])
    assert response.headers["cache-control"] == "no-store"

    with pytest.raises(HTTPException) as reused:
        api_mod.exchange_browser_launch({"ticket": launch["ticket"]})
    assert reused.value.status_code == 401


def test_browser_launch_rejects_invalid_saved_cookie(monkeypatch):
    account = SimpleNamespace(
        uid=42,
        username="测试账号",
        owner_admin_id=7,
        cookie_status="invalid",
        cookie={"sess_data": "expired", "bili_jct": "csrf", "DedeUserID": "42"},
    )
    monkeypatch.setattr("src.config.load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(
        api_mod,
        "require_account_access",
        lambda _request, _account_id: {"id": 7},
    )

    with pytest.raises(HTTPException) as error:
        api_mod.issue_account_browser_launch(
            "bili_42",
            SimpleNamespace(state=SimpleNamespace(admin_user={"id": 7})),
        )
    assert error.value.status_code == 400
    assert "失效" in error.value.detail


def test_windows_helper_download_contains_code_but_no_account_secret():
    response = api_mod.download_browser_helper_windows()
    archive = zipfile.ZipFile(io.BytesIO(response.body))

    assert "ticket-bilibili-helper/start-install.cmd" in archive.namelist()
    assert "ticket-bilibili-helper/helper.py" in archive.namelist()
    assert "ticket-bilibili-helper/README.txt" in archive.namelist()
    combined = b"".join(archive.read(name) for name in archive.namelist())
    assert b"SESSDATA=" not in combined
    assert response.headers["cache-control"] == "no-store"


def test_windows_helper_launcher_is_windows_encoded_and_always_exposes_failures():
    response = api_mod.download_browser_helper_windows()
    archive = zipfile.ZipFile(io.BytesIO(response.body))
    launcher = archive.read("ticket-bilibili-helper/start-install.cmd")
    installer = archive.read("ticket-bilibili-helper/install-windows.ps1")

    assert launcher.count(b"\n") == launcher.count(b"\r\n")
    assert b"INSTALL_LOG" in launcher
    assert b"notepad.exe" in launcher
    assert b"pause" in launcher.lower()
    assert installer.startswith(b"\xef\xbb\xbf")
    assert installer.count(b"\n") == installer.count(b"\r\n")
    assert b"Start-Transcript" in installer
    assert b"catch" in installer
