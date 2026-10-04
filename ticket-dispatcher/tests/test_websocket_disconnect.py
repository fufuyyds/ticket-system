"""管理端 WebSocket 断开时不得继续发送整批事件。"""

import asyncio

from src import api as api_mod


class _Auth:
    def consume_ws_ticket(self, _ticket):
        return {"id": 1, "role": "super_admin"}


class _BurstBus:
    def __init__(self, event_count=1000):
        self.events = [
            {"seq": seq, "type": "worker_status", "worker_id": f"w-{seq}"}
            for seq in range(2, event_count + 2)
        ]

    def recent_events(self, _count):
        return [{"seq": 1}]

    def events_since(self, _seq, _count):
        return self.events


class _ContinuousBus(_BurstBus):
    def __init__(self, event_count=1):
        super().__init__(event_count=event_count)
        self.calls = 0
        self.requested_counts = []

    def events_since(self, _seq, count):
        self.calls += 1
        self.requested_counts.append(count)
        if self.calls == 1:
            return self.events
        raise RuntimeError("结束测试循环")


class _DisconnectingWebSocket:
    def __init__(self):
        self.query_params = {"ticket": "test-ticket"}
        self._first_send = asyncio.Event()
        self.send_count = 0

    async def accept(self):
        return None

    async def close(self, **_kwargs):
        return None

    async def receive(self):
        await self._first_send.wait()
        raise RuntimeError("客户端已断开")

    async def send_json(self, _event):
        self.send_count += 1
        self._first_send.set()
        # 模拟 ASGI 写调用本身未抛异常、也未让出事件循环的情况。


def test_websocket_stops_current_burst_as_soon_as_peer_disconnects(monkeypatch):
    ws = _DisconnectingWebSocket()
    monkeypatch.setattr(api_mod, "_admin_auth", _Auth())
    monkeypatch.setattr(api_mod, "_bus", _BurstBus())

    asyncio.run(api_mod.websocket_endpoint(ws))

    assert ws.send_count == 1


def test_websocket_backs_off_even_when_events_keep_arriving(monkeypatch):
    ws = _DisconnectingWebSocket()
    bus = _ContinuousBus()
    delays = []

    async def fake_sleep(delay):
        delays.append(delay)

    # 此用例不触发接收侧断开，只验证连续事件批次之间也会主动退让。
    async def receive_forever():
        await asyncio.Event().wait()

    ws.receive = receive_forever
    monkeypatch.setattr(api_mod, "_admin_auth", _Auth())
    monkeypatch.setattr(api_mod, "_bus", bus)
    monkeypatch.setattr(api_mod.asyncio, "sleep", fake_sleep)

    asyncio.run(api_mod.websocket_endpoint(ws))

    assert bus.requested_counts == [api_mod.WS_EVENT_BATCH_SIZE, api_mod.WS_EVENT_BATCH_SIZE]
    assert api_mod.WS_EVENT_BATCH_SIZE == 200
    assert api_mod.WS_EVENT_DELIVERY_LIMIT == 10
    assert any(delay >= api_mod.WS_EVENT_BUSY_INTERVAL for delay in delays)


def test_websocket_delivers_only_latest_events_from_a_large_live_batch(monkeypatch):
    ws = _DisconnectingWebSocket()
    bus = _ContinuousBus(event_count=100)

    async def receive_forever():
        await asyncio.Event().wait()

    async def fake_sleep(_delay):
        return None

    ws.receive = receive_forever
    monkeypatch.setattr(api_mod, "_admin_auth", _Auth())
    monkeypatch.setattr(api_mod, "_bus", bus)
    monkeypatch.setattr(api_mod.asyncio, "sleep", fake_sleep)

    asyncio.run(api_mod.websocket_endpoint(ws))

    assert ws.send_count == api_mod.WS_EVENT_DELIVERY_LIMIT


def test_visible_event_reuses_precomputed_admin_scope(monkeypatch):
    def must_not_reload(_user):
        raise AssertionError("单条事件不应重新加载完整权限范围")

    monkeypatch.setattr(api_mod, "_event_visibility_scope", must_not_reload)
    user = {"id": 7, "role": "admin"}
    scope = ({"task-7"}, {"job-7"}, {"worker-7"}, {"account-7"})

    assert api_mod._visible_event({"task_id": "task-7"}, user, scope)
    assert api_mod._visible_event({"account_id": "account-7"}, user, scope)
    assert not api_mod._visible_event({"task_id": "task-8"}, user, scope)
