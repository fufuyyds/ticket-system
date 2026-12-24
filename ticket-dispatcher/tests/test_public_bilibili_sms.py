"""公开用户端 B 站短信登录契约。"""
from __future__ import annotations

import httpx
import pytest
from fastapi import HTTPException

from src import api as api_mod
from src.rate_limit import PublicRateLimiter


class _Response:
    def __init__(self, payload: dict, cookies: dict | None = None):
        self.payload = payload
        self.cookies = cookies or {}

    def json(self) -> dict:
        return self.payload


class _Client:
    get_response = _Response({})
    post_response = _Response({})
    last_get = None
    last_post = None
    client_cookies: dict = {}

    def __init__(self, **_kwargs):
        self.cookies = dict(self.client_cookies)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def get(self, url, **kwargs):
        type(self).last_get = (url, kwargs)
        return type(self).get_response

    def post(self, url, **kwargs):
        type(self).last_post = (url, kwargs)
        return type(self).post_response


@pytest.fixture(autouse=True)
def reset_fake_client(monkeypatch):
    _Client.get_response = _Response({})
    _Client.post_response = _Response({})
    _Client.last_get = None
    _Client.last_post = None
    _Client.client_cookies = {}
    monkeypatch.setattr(
        api_mod,
        "_public_authorization",
        lambda body, request=None: {"id": 7, "username": "owner"},
    )


def test_public_sms_captcha_proxies_current_bilibili_contract(monkeypatch):
    _Client.get_response = _Response({
        "code": 0,
        "data": {
            "type": "geetest",
            "token": "captcha-token",
            "geetest": {
                "gt": "gt-id",
                "challenge": "challenge-id",
            },
        },
    })
    monkeypatch.setattr(httpx, "Client", _Client)

    result = api_mod.public_sms_captcha()

    assert result == {
        "captcha_type": "geetest",
        "captcha_token": "captcha-token",
        "geetest": {
            "gt": "gt-id",
            "challenge": "challenge-id",
        },
    }
    assert _Client.last_get[0].endswith("/x/passport-login/captcha")
    assert _Client.last_get[1]["params"] == {"source": "main_web"}


def test_public_geetest_bootstrap_relays_and_caches_verified_script(monkeypatch):
    calls = []

    class BootstrapResponse:
        text = "window.initGeetest = function () {};"

        @staticmethod
        def raise_for_status():
            return None

    monkeypatch.setattr(api_mod, "_geetest_bootstrap_cache", "")
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **kwargs: (
            calls.append((url, kwargs))
            or BootstrapResponse()
        ),
    )

    first = api_mod.public_geetest_bootstrap()
    second = api_mod.public_geetest_bootstrap()

    assert first.status_code == 200
    assert first.media_type == "application/javascript"
    assert b"window.initGeetest" in first.body
    assert second.body == first.body
    assert len(calls) == 1
    assert calls[0][0] == api_mod._GEETEST_BOOTSTRAP_URL


def test_public_sms_send_requires_valid_phone_before_upstream(monkeypatch):
    monkeypatch.setattr(httpx, "Client", _Client)

    with pytest.raises(HTTPException, match="11 位中国大陆手机号"):
        api_mod.public_sms_send({
            "phone": "123",
            "captcha_token": "token",
            "challenge": "challenge",
            "validate": "validate",
            "seccode": "seccode",
        })

    assert _Client.last_post is None


def test_public_sms_send_forwards_geetest_result_and_returns_key(monkeypatch):
    _Client.post_response = _Response({
        "code": 0,
        "message": "OK",
        "data": {"captcha_key": "sms-key"},
    })
    monkeypatch.setattr(httpx, "Client", _Client)
    monkeypatch.setattr(
        api_mod,
        "_public_sms_phone_limiter",
        PublicRateLimiter(window_seconds=600, default_limit=5),
    )

    result = api_mod.public_sms_send({
        "phone": "+86 138-0000-0000",
        "captcha_token": "token",
        "challenge": "challenge",
        "validate": "validate",
        "seccode": "validate|jordan",
    })

    assert result["sent"] is True
    assert result["captcha_key"] == "sms-key"
    url, kwargs = _Client.last_post
    assert url.endswith("/x/passport-login/web/sms/send")
    assert kwargs["data"] == {
        "cid": "86",
        "tel": "13800000000",
        "source": "main_web",
        "token": "token",
        "challenge": "challenge",
        "validate": "validate",
        "seccode": "validate|jordan",
    }


def test_public_sms_login_passes_bilibili_cookies_to_common_login(monkeypatch):
    _Client.post_response = _Response({
        "code": 0,
        "message": "OK",
        "data": {"status": 0},
    })
    _Client.client_cookies = {
        "SESSDATA": "sess",
        "bili_jct": "csrf",
        "DedeUserID": "42",
    }
    completed = []
    monkeypatch.setattr(httpx, "Client", _Client)
    monkeypatch.setattr(
        api_mod,
        "_complete_public_bilibili_login",
        lambda cookies, owner_admin_id, phone="": completed.append((cookies, owner_admin_id, phone)) or {
            "status": 0,
            "token": "public-token",
        },
    )

    result = api_mod.public_sms_login({
        "phone": "13800000000",
        "code": "123456",
        "captcha_key": "sms-key",
    })

    assert result == {"status": 0, "token": "public-token"}
    assert completed == [({
        "SESSDATA": "sess",
        "bili_jct": "csrf",
        "DedeUserID": "42",
    }, 7, "13800000000")]
    url, kwargs = _Client.last_post
    assert url.endswith("/x/passport-login/web/login/sms")
    assert kwargs["data"]["tel"] == "13800000000"
    assert kwargs["data"]["code"] == "123456"
    assert kwargs["data"]["captcha_key"] == "sms-key"


def test_public_sms_login_limits_attempts_per_bilibili_captcha_key(monkeypatch):
    _Client.post_response = _Response({"code": -1, "message": "验证码错误"})
    monkeypatch.setattr(httpx, "Client", _Client)
    monkeypatch.setattr(
        api_mod,
        "_public_sms_login_key_limiter",
        PublicRateLimiter(window_seconds=600, default_limit=1),
    )
    body = {
        "phone": "13800000000",
        "code": "123456",
        "captcha_key": "same-sms-key",
    }

    assert api_mod.public_sms_login(body)["status"] == -1
    with pytest.raises(HTTPException) as limited:
        api_mod.public_sms_login(body)
    assert limited.value.status_code == 429


def test_common_login_returns_account_phone_instead_of_buyer_phone(monkeypatch):
    _Client.get_response = _Response({
        "data": {
            "isLogin": True,
            "uname": "tester",
            "vipStatus": 1,
            "vipType": 2,
            "vip_label": {"text": "年度大会员"},
            "level_info": {"current_level": 6},
        },
    })
    saved_accounts = []
    saved_sessions = []

    class EmptyTasks:
        @staticmethod
        def snapshot():
            return []

    monkeypatch.setattr(httpx, "Client", _Client)
    monkeypatch.setattr(api_mod, "_save_account_record", saved_accounts.append)
    monkeypatch.setattr(
        api_mod,
        "_fetch_bilibili_buyers",
        lambda _cookie: [{"id": 1, "name": "buyer", "tel": "19827688215"}],
    )
    monkeypatch.setattr(api_mod, "PublicTaskRepository", lambda _path: EmptyTasks())
    monkeypatch.setattr(api_mod, "_save_public_session", saved_sessions.append)
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(api_mod.time, "time", lambda: 1_700_000_000.0)

    result = api_mod._complete_public_bilibili_login(
        {"DedeUserID": "42", "SESSDATA": "sess"},
        7,
        phone="13800000000",
    )

    assert result["account"]["phone"] == "13800000000"
    assert result["account"]["vip_label"] == "年度大会员"
    assert result["buyers"][0]["tel"] == "19827688215"
    assert saved_accounts[0]["phone"] == "13800000000"
    assert saved_accounts[0]["vip_label"] == "年度大会员"
    assert saved_accounts[0]["level"] == 6
    assert saved_accounts[0]["last_login_at"] == 1_700_000_000.0
    assert saved_sessions[0]["phone"] == "13800000000"
    assert result["account"]["last_login_at"] == 1_700_000_000.0


def test_common_login_fetches_bound_phone_for_qr_login(monkeypatch):
    class AccountClient(_Client):
        def get(self, url, **kwargs):
            if url.endswith("/x/web-interface/nav"):
                return _Response({
                    "data": {
                        "isLogin": True,
                        "uname": "tester",
                        "level_info": {"current_level": 6},
                    },
                })
            if url.endswith("/x/safecenter/user/info"):
                return _Response({
                    "code": 0,
                    "data": {
                        "account_info": {
                            "bind_tel": True,
                            "hide_tel": "138*****000",
                        },
                    },
                })
            raise AssertionError(f"unexpected Bilibili endpoint: {url}")

    class EmptyTasks:
        @staticmethod
        def snapshot():
            return []

    monkeypatch.setattr(httpx, "Client", AccountClient)
    monkeypatch.setattr(api_mod, "_save_account_record", lambda _record: None)
    monkeypatch.setattr(api_mod, "_fetch_bilibili_buyers", lambda _cookie: [])
    monkeypatch.setattr(api_mod, "PublicTaskRepository", lambda _path: EmptyTasks())
    monkeypatch.setattr(api_mod, "_save_public_session", lambda _session: None)
    monkeypatch.setattr(api_mod, "_bus", None)

    result = api_mod._complete_public_bilibili_login(
        {"DedeUserID": "42", "SESSDATA": "sess"},
        7,
    )

    assert result["account"]["phone"] == "138*****000"


def test_qr_login_does_not_require_phone(monkeypatch):
    _Client.get_response = _Response({"data": {"code": 0, "mid": 42}})
    _Client.client_cookies = {
        "SESSDATA": "sess",
        "bili_jct": "csrf",
        "DedeUserID": "42",
    }
    completed = []
    monkeypatch.setattr(httpx, "Client", _Client)
    monkeypatch.setattr(
        api_mod,
        "_complete_public_bilibili_login",
        lambda cookies, owner_admin_id, phone="", **kwargs: completed.append(
            (cookies, owner_admin_id, phone, kwargs)
        ) or {"status": 0, "account": {"phone": "138*****000"}},
    )

    result = api_mod.public_qr_poll({
        "qrcode_key": "qr-key",
    })

    assert result["account"]["phone"] == "138*****000"
    assert completed == [({
        "SESSDATA": "sess",
        "bili_jct": "csrf",
        "DedeUserID": "42",
    }, 7, "", {"best_effort_phone_lookup": True})]


def test_qr_login_completes_before_bound_phone_backfill(monkeypatch):
    _Client.get_response = _Response({"data": {"code": 0, "mid": 42}})
    _Client.client_cookies = {
        "SESSDATA": "sess",
        "bili_jct": "csrf",
        "DedeUserID": "42",
    }
    saved_accounts = []
    saved_sessions = []
    scheduled_backfills = []

    class EmptyTasks:
        @staticmethod
        def snapshot():
            return []

    def unavailable_phone(_cookies):
        raise HTTPException(502, "B站未返回绑定手机号，请稍后重试")

    monkeypatch.setattr(httpx, "Client", _Client)
    monkeypatch.setattr(api_mod, "_fetch_bilibili_bound_phone", unavailable_phone)
    monkeypatch.setattr(api_mod, "_fetch_bilibili_buyers", lambda _cookie: [])
    monkeypatch.setattr(api_mod, "_save_account_record", saved_accounts.append)
    monkeypatch.setattr(api_mod, "_save_public_session", saved_sessions.append)
    monkeypatch.setattr(api_mod, "PublicTaskRepository", lambda _path: EmptyTasks())
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(
        api_mod,
        "_schedule_public_bilibili_phone_backfill",
        lambda account_id, cookies: scheduled_backfills.append(
            (account_id, cookies)
        ),
    )

    result = api_mod.public_qr_poll({"qrcode_key": "qr-key"})

    assert result["status"] == 0
    assert result["account"]["phone"] == ""
    assert result["account"]["phone_status"] == "pending"
    assert saved_accounts[0]["phone"] == ""
    assert saved_accounts[0]["phone_status"] == "pending"
    assert saved_sessions[0]["phone"] == ""
    assert scheduled_backfills == [(
        "bili_42",
        {
            "sess_data": "sess",
            "bili_jct": "csrf",
            "DedeUserID": "42",
        },
    )]


def test_qr_login_reports_explicitly_unbound_phone_without_backfill(monkeypatch):
    _Client.get_response = _Response({"data": {"code": 0, "mid": 42}})
    _Client.client_cookies = {"SESSDATA": "sess", "DedeUserID": "42"}
    scheduled_backfills = []

    class EmptyTasks:
        @staticmethod
        def snapshot():
            return []

    monkeypatch.setattr(httpx, "Client", _Client)
    monkeypatch.setattr(
        api_mod,
        "_fetch_bilibili_bound_phone",
        lambda _cookies: (_ for _ in ()).throw(api_mod.BilibiliPhoneNotBound()),
    )
    monkeypatch.setattr(api_mod, "_fetch_bilibili_buyers", lambda _cookie: [])
    monkeypatch.setattr(api_mod, "_save_account_record", lambda _record: None)
    monkeypatch.setattr(api_mod, "_save_public_session", lambda _session: None)
    monkeypatch.setattr(api_mod, "PublicTaskRepository", lambda _path: EmptyTasks())
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(
        api_mod,
        "_schedule_public_bilibili_phone_backfill",
        lambda *_args: scheduled_backfills.append(True),
    )

    result = api_mod.public_qr_poll({"qrcode_key": "qr-key"})

    assert result["status"] == 0
    assert result["account"]["phone"] == ""
    assert result["account"]["phone_status"] == "unbound"
    assert scheduled_backfills == []


def test_bound_phone_backfill_retries_and_updates_account(monkeypatch):
    attempts = []
    delays = []
    updates = []

    def fetch_phone(_cookies):
        attempts.append(True)
        if len(attempts) < 3:
            raise HTTPException(502, "B站未返回绑定手机号，请稍后重试")
        return "138*****000"

    monkeypatch.setattr(api_mod.time, "sleep", delays.append)
    monkeypatch.setattr(api_mod, "_fetch_bilibili_bound_phone", fetch_phone)
    monkeypatch.setattr(
        api_mod,
        "_update_account_fields",
        lambda account_id, fields: updates.append((account_id, fields)) or True,
    )

    api_mod._backfill_public_bilibili_phone(
        "bili_42",
        {"sess_data": "sess", "DedeUserID": "42"},
    )

    assert len(attempts) == 3
    assert delays == [2, 8, 30]
    assert updates == [(
        "bili_42",
        {"phone": "138*****000", "phone_status": "available"},
    )]


def test_bound_phone_backfill_marks_explicitly_unbound_without_retry(monkeypatch):
    attempts = []
    delays = []
    updates = []

    def fetch_phone(_cookies):
        attempts.append(True)
        raise api_mod.BilibiliPhoneNotBound()

    monkeypatch.setattr(api_mod.time, "sleep", delays.append)
    monkeypatch.setattr(api_mod, "_fetch_bilibili_bound_phone", fetch_phone)
    monkeypatch.setattr(
        api_mod,
        "_update_account_fields",
        lambda account_id, fields: updates.append((account_id, fields)) or True,
    )

    api_mod._backfill_public_bilibili_phone("bili_42", {"sess_data": "sess"})

    assert len(attempts) == 1
    assert delays == [2]
    assert updates == [("bili_42", {"phone": "", "phone_status": "unbound"})]


def test_public_account_status_reads_latest_local_phone_state(monkeypatch):
    class AccountState:
        account_id = "bili_42"
        uid = 42
        username = "tester"
        vip_status = 1
        level = 6
        profile_known = True
        phone = "138*****000"
        phone_status = "available"

    monkeypatch.setattr(
        api_mod,
        "_public_session",
        lambda _token: {"account_id": "bili_42"},
    )
    monkeypatch.setattr(api_mod, "_load_public_bilibili_account", lambda _id: AccountState())

    result = api_mod.public_bilibili_account_status({"token": "public-token"})

    assert result == {
        "account": {
            "account_id": "bili_42",
            "uid": 42,
            "username": "tester",
            "vip_status": 1,
            "level": 6,
            "profile_known": True,
            "phone": "138*****000",
            "phone_status": "available",
        },
    }


@pytest.mark.parametrize("status, content_type, body, expected_kind, expected_marker", [
    (403, "text/html; charset=utf-8", b"<html>Access denied private-test-value</html>", "html", "access_denied"),
    (503, "text/plain", b"Service unavailable private-test-value", "other", "gateway_error"),
    (502, "", b"", "empty", "unknown"),
])
def test_sms_non_json_logs_only_diagnostic_metadata(monkeypatch, caplog, status, content_type, body, expected_kind, expected_marker):
    _Client.post_response = httpx.Response(status, headers={"content-type": content_type}, content=body)
    monkeypatch.setattr(httpx, "Client", _Client)
    monkeypatch.setattr(api_mod, "_public_sms_phone_limiter", PublicRateLimiter(window_seconds=600, default_limit=5))
    with pytest.raises(HTTPException) as error:
        api_mod.public_sms_send({
            "phone": "13800000000", "captcha_token": "private-captcha-test",
            "challenge": "challenge", "validate": "validate", "seccode": "seccode",
        })
    assert error.value.status_code == 502
    assert f"status={status}" in caplog.text
    assert f"body_kind={expected_kind}" in caplog.text
    assert f"marker={expected_marker}" in caplog.text
    assert "private-test-value" not in caplog.text
    assert "private-captcha-test" not in caplog.text
    assert "13800000000" not in caplog.text
