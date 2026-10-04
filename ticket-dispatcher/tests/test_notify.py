"""推送（src/notify.py）离线测试：渠道发送 / 消息富化 / 开关门控。

不打真网络——monkeypatch notify 模块里的 httpx。直接调 _run（同步），
绕过 notify_result 的子线程，避免测试里的时序竞争。
"""
from types import SimpleNamespace

import pytest

from src.notify import Notifier


def _result(success=True, order_id="ORD123", reason="ok", worker_id="w1", task_id="演唱会X"):
    return SimpleNamespace(success=success, order_id=order_id, reason=reason,
                           worker_id=worker_id, task_id=task_id)


def _ctx(program="bhyg"):
    return {"task_id": "演唱会X", "screen_name": "07-01 19:30", "sku_desc": "VIP ¥880",
            "account_label": "用户A", "account_id": "test_123", "buyer_names": ["张三", "李四"],
            "program": program}


class _Resp:
    def __init__(self, payload, status=200):
        self._p = payload
        self.status_code = status

    def json(self):
        return self._p

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _serverchan_notifier():
    return Notifier({"enabled": True, "on_success": True, "on_failure": False,
                     "channels": [{"type": "serverchan", "sendkey": "SCTKEY"}]})


def test_wants_gating():
    n = _serverchan_notifier()
    assert n.wants(True) is True
    assert n.wants(False) is False          # on_failure=False
    off = Notifier({"enabled": False, "channels": [{"type": "serverchan", "sendkey": "K"}]})
    assert off.wants(True) is False         # 全局关
    nochan = Notifier({"enabled": True, "channels": []})
    assert nochan.wants(True) is False      # 没渠道


def test_format_success_matches_requested_tool_specific_message():
    n = _serverchan_notifier()
    title, desp = n._format(_result(), _ctx("biliticket"))
    assert title == "【Biliticket】锁票成功，尽快支付"
    assert desp == (
        "活动：演唱会X\n"
        "账号：用户A\n"
        "购票人：张三、李四\n"
        "订单号：ORD123"
    )
    assert f"{title}\n\n{desp}" == (
        "【Biliticket】锁票成功，尽快支付\n\n"
        "活动：演唱会X\n"
        "账号：用户A\n"
        "购票人：张三、李四\n"
        "订单号：ORD123"
    )

    bhyg_title, _ = n._format(_result(), _ctx("bhyg"))
    assert bhyg_title == "【BHYG】锁票成功，尽快支付"


def test_format_failure():
    n = _serverchan_notifier()
    title, desp = n._format(_result(success=False, reason="sold_out", order_id=""), _ctx())
    assert title == "【BHYG】抢票失败"
    assert "原因：sold_out" in desp


def test_send_serverchan_posts(monkeypatch):
    sent = {}

    def fake_post(url, data=None, timeout=None):
        sent["url"] = url
        sent["data"] = data
        return _Resp({"code": 0})

    monkeypatch.setattr("src.notify.httpx.post", fake_post)
    n = _serverchan_notifier()
    n._run(_result(), _ctx())
    assert "sctapi.ftqq.com/SCTKEY.send" in sent["url"]
    assert sent["data"]["title"] == "【BHYG】锁票成功，尽快支付"
    assert "ORD123" in sent["data"]["desp"]


def test_disabled_notifier_sends_nothing(monkeypatch):
    calls = []
    monkeypatch.setattr("src.notify.httpx.post", lambda *a, **k: calls.append(1) or _Resp({"code": 0}))
    n = Notifier({"enabled": False, "channels": [{"type": "serverchan", "sendkey": "K"}]})
    n.notify_result(_result(), _ctx())
    assert calls == []


def test_dynamic_admin_push_applies_to_biliticket_success_only(monkeypatch):
    sent = []
    configs = {
        7: {
            "push_actions": ["server_chan"],
            "server_chan": {"send_key": "SCT-OWNER-7"},
        },
        8: {"push_actions": []},
    }

    def fake_get(url, params=None, timeout=None):
        sent.append((url, params))
        return _Resp({"code": 0})

    monkeypatch.setattr("src.notify.httpx.get", fake_get)
    notifier = Notifier(config_resolver=lambda owner_id: configs.get(owner_id))
    result = _result(success=True)
    result.job_id = "biliticket-job"

    ctx = {**_ctx(), "owner_admin_id": 7, "program": "biliticket"}
    assert notifier.notify_result(result, ctx) is True
    assert "SCT-OWNER-7" in sent[0][0]

    assert notifier.notify_result(result, {**ctx, "owner_admin_id": 8}) is False
    assert notifier.notify_result(_result(success=False), ctx) is False
    assert len(sent) == 1
