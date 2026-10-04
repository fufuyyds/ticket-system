"""CPP 日志 WebSocket 必须消费断开帧，避免 API 关机被连接永久阻塞。"""
from __future__ import annotations

import asyncio

from src import api as api_mod
from src.cpp_business import router as cpp_router


class _Auth:
    def consume_ws_ticket(self, _ticket):
        return {"id": 1, "role": "super_admin"}


class _IdleBus:
    def recent_events(self, _count):
        return [{"seq": 1}]

    def events_since(self, _seq, _count):
        return []


class _DisconnectedWebSocket:
    def __init__(self):
        self.query_params = {"ticket": "test-ticket"}
        self.receive_calls = 0

    async def accept(self):
        return None

    async def close(self, **_kwargs):
        return None

    async def receive(self):
        self.receive_calls += 1
        raise RuntimeError("peer disconnected")

    async def send_json(self, _event):
        return None


def test_cpp_log_websocket_consumes_disconnect_and_returns(monkeypatch):
    websocket = _DisconnectedWebSocket()
    monkeypatch.setattr(api_mod, "_admin_auth", _Auth())
    monkeypatch.setattr(api_mod, "_bus", _IdleBus())

    async def scenario():
        await asyncio.wait_for(
            cpp_router.admin_worker_log_stream(websocket),
            timeout=1.0,
        )

    asyncio.run(scenario())

    assert websocket.receive_calls == 1
