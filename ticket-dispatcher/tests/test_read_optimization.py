from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from starlette.requests import Request

from src import api as api_mod
from src.read_cache import ReadSnapshotCache


def _request(user: dict) -> Request:
    request = Request({"type": "http", "headers": []})
    request.state.admin_user = user
    return request


def test_snapshot_cache_coalesces_concurrent_identical_reads():
    cache = ReadSnapshotCache()
    calls = 0
    calls_lock = threading.Lock()

    def load():
        nonlocal calls
        with calls_lock:
            calls += 1
        time.sleep(0.03)
        return {"items": [1]}

    with ThreadPoolExecutor(max_workers=16) as executor:
        values = list(executor.map(lambda _index: cache.get("same", load, ttl=1), range(32)))

    assert calls == 1
    assert values == [{"items": [1]}] * 32
    values[0]["items"].append(2)
    assert cache.get("same", load, ttl=1) == {"items": [1]}


def test_snapshot_cache_invalidation_is_namespaced():
    cache = ReadSnapshotCache()
    cache.get(("accounts", 1), lambda: "a", ttl=30)
    cache.get(("catalog", "public"), lambda: "b", ttl=30)

    cache.invalidate("accounts")

    assert cache.get(("accounts", 1), lambda: "fresh-a", ttl=30) == "fresh-a"
    assert cache.get(("catalog", "public"), lambda: "fresh-b", ttl=30) == "b"


def test_snapshot_invalidated_during_load_is_not_restored_as_stale():
    cache = ReadSnapshotCache()
    loading = threading.Event()
    release = threading.Event()

    def slow_stale_load():
        loading.set()
        assert release.wait(timeout=1)
        return "stale"

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(cache.get, ("accounts", 1), slow_stale_load, ttl=30)
        assert loading.wait(timeout=1)
        cache.invalidate("accounts")
        release.set()
        assert future.result(timeout=1) == "stale"

    assert cache.get(("accounts", 1), lambda: "fresh", ttl=30) == "fresh"


def test_navigation_core_reuses_one_worker_snapshot(monkeypatch):
    user = {"id": 1, "role": "super_admin"}
    request = _request(user)
    worker_calls = 0

    class FakeStore:
        def metrics(self, _owner_id=None):
            return {
                "total_orders": 0,
                "total_attempts": 0,
                "success_count": 0,
                "success_rate": 0,
                "reasons": {},
            }

    def workers(_request):
        nonlocal worker_calls
        worker_calls += 1
        return {"worker-1": {"status": "online"}}

    monkeypatch.setattr(api_mod, "_store", FakeStore())
    monkeypatch.setattr(api_mod, "_request_admin", lambda _request: user)
    monkeypatch.setattr(api_mod, "list_workers", workers)
    monkeypatch.setattr(
        api_mod,
        "_read_accounts_public",
        lambda _user, *, include_buyer_details=True: {
            "a": {"buyers": [] if not include_buyer_details else [{"personal_id": "secret"}]}
        },
    )

    payload = api_mod._navigation_bootstrap_loaders(request)["core"]()

    assert worker_calls == 1
    assert payload["metrics"]["worker_status_counts"] == {"online": 1}
    assert payload["accounts"]["a"]["buyers"] == []


def test_worker_route_reuses_scoped_snapshot(monkeypatch):
    user = {"id": 19, "role": "admin", "visible_owner_ids": [19]}
    request = _request(user)
    calls = 0

    def snapshot(received_user=None):
        nonlocal calls
        calls += 1
        assert received_user == user
        return {"worker-1": {"status": "online"}}

    monkeypatch.setattr(api_mod, "_list_workers_snapshot", snapshot)
    api_mod._read_cache.invalidate("workers")

    first = api_mod.list_workers(request)
    first["worker-1"]["status"] = "changed-by-caller"
    second = api_mod.list_workers(request)

    assert second == {"worker-1": {"status": "online"}}
    assert calls == 1


def test_navigation_management_omits_covered_duplicate_parts(monkeypatch):
    calls = {"management": 0, "adminUsers": 0, "ticketCatalog": 0}

    def loader(name, value):
        def load():
            calls[name] += 1
            return value
        return load

    monkeypatch.setattr(
        api_mod,
        "_navigation_bootstrap_loaders",
        lambda _request: {
            "management": loader("management", {"users": [{"id": 1}]}),
            "adminUsers": loader("adminUsers", [{"id": 1}]),
            "ticketCatalog": loader("ticketCatalog", [{"project_id": 100}]),
        },
    )

    payload = api_mod.admin_navigation_bootstrap(
        request=_request({"id": 1, "role": "super_admin"}),
        parts="management,adminUsers,ticketCatalog",
    )

    assert payload["parts"] == {"management": {"users": [{"id": 1}]}}
    assert payload["covered_parts"] == ["adminUsers", "ticketCatalog"]
    assert calls == {"management": 1, "adminUsers": 0, "ticketCatalog": 0}


def test_audit_routes_enforce_bounded_limits(monkeypatch):
    user = {"id": 1, "role": "super_admin"}
    request = _request(user)
    received = {}

    class FakeStore:
        def get_audit_attempts(self, owner_admin_id=None, limit=None, owner_admin_ids=None):
            received["attempts"] = (owner_admin_id, limit, owner_admin_ids)
            return []

        def get_audit_applications(self, owner_admin_id=None, limit=None, owner_admin_ids=None):
            received["applications"] = (owner_admin_id, limit, owner_admin_ids)
            return []

    monkeypatch.setattr(api_mod, "_store", FakeStore())
    monkeypatch.setattr(api_mod, "_request_admin", lambda _request: user)
    api_mod._read_cache.invalidate("audit_snapshot")

    assert api_mod.history_audit_attempts(request, limit=50_000) == []
    assert api_mod.history_audit_applications(request, limit=50_000) == []
    assert received == {
        "attempts": (None, api_mod.ADMIN_AUDIT_MAX_ROWS, None),
        "applications": (None, api_mod.ADMIN_AUDIT_MAX_ROWS, None),
    }


def test_team_audit_queries_only_visible_owners_and_slices_after_scope(monkeypatch):
    user = {
        "id": 7,
        "role": "admin",
        "visible_owner_ids": [7, 8],
    }
    request = _request(user)
    received = []

    class FakeStore:
        def get_audit_attempts(self, owner_admin_id=None, limit=None, owner_admin_ids=None):
            received.append((owner_admin_id, limit, owner_admin_ids))
            return [
                {"job_id": "owned-7", "owner_admin_id": 7},
                {"job_id": "owned-8", "owner_admin_id": 8},
                {"job_id": "unexpected", "owner_admin_id": 9},
            ]

        def get_audit_applications(self, owner_admin_id=None, limit=None, owner_admin_ids=None):
            return []

    monkeypatch.setattr(api_mod, "_store", FakeStore())
    monkeypatch.setattr(api_mod, "_request_admin", lambda _request: user)
    monkeypatch.setattr(api_mod._admin_auth, "owner_names", lambda ids: {value: str(value) for value in ids})
    api_mod._read_cache.invalidate("audit_snapshot")

    rows = api_mod.history_audit_attempts(request, limit=1)

    assert received == [(None, 1, (7, 8))]
    assert [row["job_id"] for row in rows] == ["owned-7"]


def test_empty_audit_scope_does_not_query_global_history(monkeypatch):
    user = {"id": 7, "role": "admin", "visible_owner_ids": []}

    class FakeStore:
        def get_audit_attempts(self, **_kwargs):
            raise AssertionError("空权限范围不应查询全局历史")

        def get_audit_applications(self, **_kwargs):
            raise AssertionError("空权限范围不应查询全局历史")

    monkeypatch.setattr(api_mod, "_store", FakeStore())
    monkeypatch.setattr(api_mod, "_request_admin", lambda _request: user)

    assert api_mod.history_audit_attempts(_request(user)) == []
    assert api_mod.history_audit_applications(_request(user)) == []


def test_navigation_revenue_covers_duplicate_audit_part(monkeypatch):
    calls = {"audit": 0, "revenue": 0}

    def audit():
        calls["audit"] += 1
        return {"results": []}

    def revenue():
        calls["revenue"] += 1
        return {"audit": {"results": []}}

    monkeypatch.setattr(
        api_mod,
        "_navigation_bootstrap_loaders",
        lambda _request: {"audit": audit, "revenue": revenue},
    )
    payload = api_mod.admin_navigation_bootstrap(
        request=_request({"id": 1, "role": "super_admin"}),
        parts="audit,revenue",
    )

    assert payload["covered_parts"] == ["audit"]
    assert set(payload["parts"]) == {"revenue"}
    assert calls == {"audit": 0, "revenue": 1}


def test_revenue_snapshot_reuses_navigation_audit_rows(monkeypatch):
    from src.platform import xianyu

    user = {"id": 1, "role": "super_admin"}
    audit = {
        "results": [{"job_id": "job-1", "result_success": True, "order_id": "bili-1"}],
        "applications": [{"job_id": "job-1", "xianyu_order_id": "1234567890123456789", "owner_admin_id": 1}],
    }
    monkeypatch.setattr(xianyu, "_request_admin", lambda _request: user)
    monkeypatch.setattr(
        xianyu,
        "_visible_success_xianyu_owners",
        lambda received_user, *, attempts=None, applications=None: (
            {"1234567890123456789": 1}
            if received_user == user
            and attempts is audit["results"]
            and applications is audit["applications"]
            else (_ for _ in ()).throw(AssertionError("未复用审计快照"))
        ),
    )

    class Repository:
        def cached_prices(self, order_ids):
            return {}

        def actual_revenue_reports(self, order_ids):
            return {}

        def status(self, owner_id):
            return {"connected": False, "owner_admin_id": owner_id}

    monkeypatch.setattr(xianyu, "_repository_for", lambda _user: Repository())
    payload = xianyu.xianyu_cached_revenue_snapshot(_request(user), audit=audit)

    assert payload["orders"][0]["order_id"] == "1234567890123456789"


def test_task_heartbeat_snapshot_is_scoped_and_commands_read_fresh(monkeypatch):
    from types import SimpleNamespace
    from src import api, read_cache
    from src.bus import InMemoryBus
    from src.clock import FakeClock

    clock = FakeClock(100)
    bus = InMemoryBus()
    monkeypatch.setattr(api, "_bus", bus)
    monkeypatch.setattr(api, "_heartbeat_snapshots", read_cache.ReadSnapshotCache(max_entries=2))
    monkeypatch.setattr(read_cache, "time", SimpleNamespace(monotonic=clock.now))
    tasks = [{"worker_id": "a"}]
    bus.heartbeat("a", {"status": "idle"})
    bus.heartbeat("b", {"status": "paused"})
    snapshot = api._public_task_worker_snapshot(tasks, cached=True)
    snapshot["a"]["status"] = "offline"
    bus.heartbeat("a", {"status": "busy"})
    assert api._public_task_worker_snapshot(tasks, cached=True)["a"]["status"] == "idle"
    assert api._public_task_worker_snapshot(tasks)["a"]["status"] == "busy"
    other = api._public_task_worker_snapshot([{"worker_id": "b"}], cached=True)
    assert set(other) == {"b"}
    clock.advance(0.51)
    assert api._public_task_worker_snapshot(tasks, cached=True)["a"]["status"] == "busy"
