from types import SimpleNamespace

from src import api
from src.cpp_business.repository import CppRepository
from src.store import Store


def test_cpp_log_pages_preserve_raw_text_and_ignore_replays(tmp_path):
    repo = CppRepository(str(tmp_path / "cpp.db"))
    for _ in range(2):
        repo.append_task_logs("task", "user", [" 行 ", " 行 "], event_uid="e", line_ts=[10, 11])
    repo.append_task_logs("other", "user", ["隐藏"], event_uid="x")
    latest = repo.task_log_page("task", limit=1)
    assert latest["has_more"] and latest["lines"][0]["key"] == "e:1"
    previous = repo.task_log_page("task", before_id=latest["lines"][0]["id"])
    assert not previous["has_more"] and previous["lines"][0]["key"] == "e:0"
    assert repo.task_logs("task") == [" 行 ", " 行 "]
    assert not repo.task_log_page("task", after_id=latest["lines"][0]["id"])["lines"]


def test_recent_log_page_uses_db_only_and_renews_watch(tmp_path, monkeypatch):
    store = Store(str(tmp_path / "test.db"))
    calls = []
    bus = SimpleNamespace(mark_log_interest=lambda worker_id, ttl: calls.append((worker_id, ttl)))
    monkeypatch.setattr(api, "_bus", bus)
    monkeypatch.setattr(api, "_store", store)
    monkeypatch.setattr(api, "list_workers", lambda request: {"w": {}})
    store.record_worker_logs("w", lines=["a", "b"], source_event_uid="id")
    latest = api.recent_worker_logs("w", None, after_id=0, limit=1)
    assert latest["has_more"]
    cursor = latest["lines"][0]["id"]
    assert api.recent_worker_logs("w", None, before_id=cursor)["lines"][0]["key"] == "id:0"
    store.record_worker_logs("w", lines=["c"], source_event_uid="tail")
    assert [r["line"] for r in api.recent_worker_logs("w", None, after_id=cursor)["lines"]] == ["c"]
    assert calls == [("w", 45), ("w", 45)]
    store.close()


def test_websocket_subscription_only_narrows_existing_visibility(monkeypatch):
    import asyncio
    import json
    from src.log_pages import LogSubscription

    async def run():
        frames = iter([
            {"type": "websocket.receive", "text": json.dumps({"type": "watch_logs", "worker_id": "w"})},
            {"type": "websocket.disconnect"},
        ])

        async def receive():
            return next(frames)

        sub = LogSubscription(SimpleNamespace(query_params={"targeted": "1"}, receive=receive))
        disconnected = asyncio.Event()
        event = {"type": "worker_log", "worker_id": "w"}
        assert not sub.accepts(event)
        await sub.watch(disconnected)
        assert disconnected.is_set()
        assert sub.accepts(event)
        assert not sub.accepts({**event, "worker_id": "other"})
        assert not api._visible_event(event, {"id": 1, "role": "admin"}, (set(), set(), set(), set()))

    asyncio.run(run())
