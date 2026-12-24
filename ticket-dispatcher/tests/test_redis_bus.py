"""RedisBus 契约测试（用 fakeredis，纯内存模拟 redis streams + 消费者组，无需真 redis）。

降级前 RedisBus 是多机部署的传输层，但「从未在真实 redis 上跑过」（见 CLAUDE.md 瓶颈#1），
导致 `pop_job` 的 `xreadgroup` 用错了关键字参数（`group=`/`consumer=`）——redis-py 的签名是
`xreadgroup(groupname, consumername, streams, ...)`，只能用位置参数。错误调用抛 TypeError，
又被 `except Exception: return None` 吞掉，于是 **Redis 模式下 worker 永远拿不到任何 Job 且毫无报错**。

这一套契约把 RedisBus 焊死，覆盖：
  - push_job → pop_job → ack → push_result → pop_result 全链路（修复点的回归守卫）
  - 定向投递（job 只到目标 worker）
  - PEL 崩溃恢复（pop 不 ack，重启后重新拿到同一条）
  - ack 后从 PEL 移除（不再重复消费）
  - 控制信号 FIFO + 排空
  - 心跳 / list_workers / 事件
fakeredis 缺失时整文件跳过（生产部署不装它）。
"""
from __future__ import annotations
import pytest

fakeredis = pytest.importorskip("fakeredis")

from src.models import AttemptResult, Buyer, ControlSignal, Job
from src.queue import RedisBus


@pytest.fixture
def make_bus(monkeypatch):
    """返回一个工厂：每次调用都新建一个 RedisBus，但全部共享同一个 FakeServer，
    以模拟「多个进程/多次重启连同一个 redis 服务端」。"""
    server = fakeredis.FakeServer()

    def _factory(*_args, **kwargs):
        # 忽略 host/port/db，统一连到共享的内存 server；保留 decode_responses 等其它 kwargs
        for k in ("host", "port", "db"):
            kwargs.pop(k, None)
        return fakeredis.FakeStrictRedis(server=server, **kwargs)

    monkeypatch.setattr("redis.Redis", _factory)

    def _make() -> RedisBus:
        return RedisBus(host="ignored")

    return _make


def _job(job_id="job-1", worker_id="w1", deadline=1000.0) -> Job:
    return Job.build(
        job_id=job_id, task_id="ComicQuest VIP", worker_id=worker_id,
        program="scripted", project_id=42, screen_id=1, sku_id=1, count=1,
        pay_money=100, deadline=deadline,
        account={"uid": 1, "username": "u", "cookie": {}},
        buyers=[Buyer(id=501, name="甲")])


# ── 回归守卫：就是被修掉的那个 bug ──

def test_pop_job_returns_job_not_none(make_bus):
    """push 一个 job 后 pop 必须拿到 Job 本身。

    修复前 pop_job 的 xreadgroup 用了 group=/consumer= 关键字 → TypeError → 被吞 → 永远 None。
    """
    bus = make_bus()
    bus.push_job(_job("job-1", "w1"))
    got = bus.pop_job("w1", timeout=0.1)
    assert got is not None, "pop_job 必须拿到 Job（修复前永远返回 None）"
    assert got.job_id == "job-1"
    assert got.buyer_ids == [501]


# ── 全链路：指派 → 消费 → ack → 结果回流 ──

def test_job_result_roundtrip(make_bus):
    api_bus = make_bus()      # API 节点侧
    worker_bus = make_bus()   # Worker 节点侧（不同实例，同一 server）

    api_bus.push_job(_job("job-1", "w1"))

    job = worker_bus.pop_job("w1", timeout=0.1)
    assert job is not None and job.job_id == "job-1"
    worker_bus.ack_job()      # executor.start 成功后 ack

    worker_bus.push_result(AttemptResult(
        job_id="job-1", task_id=job.task_id, worker_id="w1",
        success=True, order_id="ORDER-9", buyers_secured=[501]))

    result = api_bus.pop_result(timeout=0.1)
    assert result is not None
    assert result.job_id == "job-1" and result.success is True
    assert result.order_id == "ORDER-9" and result.buyers_secured == [501]


def test_unacknowledged_result_survives_collector_restart(make_bus):
    producer = make_bus()
    collector = make_bus()
    producer.push_result(AttemptResult(
        job_id="result-crash",
        task_id="task-1",
        worker_id="w1",
        success=True,
    ))

    assert collector.pop_result(timeout=0.1).job_id == "result-crash"

    restarted = make_bus()
    assert restarted.pop_result(timeout=0.1).job_id == "result-crash"
    restarted.ack_result()
    assert restarted.pop_result(timeout=0.1) is None


# ── 定向投递：job 只到目标 worker ──

def test_job_targeted_to_worker(make_bus):
    bus = make_bus()
    bus.push_job(_job("job-w1", "w1"))

    assert bus.pop_job("w2", timeout=0.1) is None, "w2 不该看到投给 w1 的 job"
    got = bus.pop_job("w1", timeout=0.1)
    assert got is not None and got.job_id == "job-w1"


# ── PEL 崩溃恢复：pop 不 ack，重启后重新拿到同一条 ──

def test_pel_crash_recovery(make_bus):
    worker_bus = make_bus()
    worker_bus.push_job(_job("job-crash", "w1"))

    # 第一次消费但「崩溃」——没来得及 ack
    first = worker_bus.pop_job("w1", timeout=0.1)
    assert first is not None and first.job_id == "job-crash"
    # 不调用 ack_job()，模拟进程崩溃

    # worker 重启（新 RedisBus 实例，同一 server）→ 应从 PEL 恢复同一条 job
    restarted = make_bus()
    recovered = restarted.pop_job("w1", timeout=0.1)
    assert recovered is not None, "未 ack 的 job 必须能从 PEL 恢复"
    assert recovered.job_id == "job-crash"


# ── ack 后从 PEL 移除：不再重复消费 ──

def test_ack_removes_from_pel(make_bus):
    bus = make_bus()
    bus.push_job(_job("job-1", "w1"))

    got = bus.pop_job("w1", timeout=0.1)
    assert got is not None
    bus.ack_job()

    # ack 之后再 pop（含 PEL 恢复路径）应为空——这一条已确认消费完成
    assert bus.pop_job("w1", timeout=0.1) is None, "ack 后不该再被消费"


# ── 控制信号：FIFO + 一次性排空 ──

def test_signals_fifo_and_clear(make_bus):
    api_bus = make_bus()
    worker_bus = make_bus()

    api_bus.push_signal(ControlSignal(signal="cancel", worker_id="w1", job_id="a"))
    api_bus.push_signal(ControlSignal(signal="cancel", worker_id="w1", job_id="b"))

    sigs = worker_bus.drain_signals("w1")
    assert [s.job_id for s in sigs] == ["a", "b"], "信号应按 FIFO 排空"
    assert worker_bus.drain_signals("w1") == [], "排空后应为空"


# ── 心跳 / list_workers ──

def test_heartbeat_and_list_workers(make_bus):
    worker_bus = make_bus()
    api_bus = make_bus()

    worker_bus.heartbeat("w1", {"worker_id": "w1", "status": "busy", "busy_slots": 1})
    live = api_bus.list_workers()
    assert "w1" in live
    assert live["w1"]["status"] == "busy" and live["w1"]["busy_slots"] == 1
    assert "ts" in live["w1"], "心跳应带时间戳"


# ── 事件：publish + recent_events ──

def test_publish_recent_events(make_bus):
    bus = make_bus()
    bus.publish({"type": "job_dispatched", "job_id": "job-1", "worker_id": "w1"})
    bus.publish({"type": "job_result", "job_id": "job-1", "success": True})

    events = bus.recent_events(n=10)
    assert len(events) >= 2
    assert events[-1]["type"] == "job_result"
    assert events[-2]["type"] == "job_dispatched"


def test_event_seq_monotonic_for_ws_cursor(make_bus):
    """每条事件带严格单调自增 seq——WS 游标靠它而非墙钟 ts。

    回归守卫（实时日志推不出去的根因）：WS 用 `ts > last_ts` 过滤增量时，
    同一墙钟 tick 内成批 publish 的事件 ts 相同 → 推完一批后剩余同 ts 事件被永久滤掉。
    改用 seq 后，即使所有事件 ts 完全相同，seq 仍严格递增、不丢任何一条。
    """
    bus = make_bus()
    for i in range(50):
        bus.publish({"type": "worker_log", "worker_id": "w1", "lines": [f"line {i}"]})

    events = bus.recent_events(n=100)
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs), "seq 必须单调"
    assert len(set(seqs)) == len(seqs), "seq 必须唯一（不重复）"

    # 模拟 WS 游标：从中途某条之后增量取，必须恰好取到剩余全部，一条不漏
    last_seq = seqs[len(seqs) // 2]
    delta = [e for e in events if e["seq"] > last_seq]
    assert len(delta) == len(events) - (len(seqs) // 2 + 1)


def test_events_since_returns_only_newer(make_bus):
    """events_since(seq) 只返回 seq 严格大于给定值的事件（WS 增量推送 API）。"""
    bus = make_bus()
    bus.publish({"type": "a", "i": 1})
    bus.publish({"type": "b", "i": 2})
    bus.publish({"type": "c", "i": 3})

    all_events = bus.recent_events(10)
    mid_seq = all_events[1]["seq"]  # seq of event 'b'

    newer = bus.events_since(mid_seq, n=100)
    assert len(newer) == 1, "events_since 应只返回 c（b 的 seq 不满足 > 条件）"
    assert newer[0]["type"] == "c"
    assert newer[0]["seq"] > mid_seq


def test_events_since_empty_if_none_newer(make_bus):
    bus = make_bus()
    bus.publish({"type": "a"})
    last = bus.recent_events(1)[-1]["seq"]
    assert bus.events_since(last, n=100) == [], "末尾 seq 之后应为空"


def test_persistence_stream_keeps_event_after_realtime_window_rolls_over(make_bus):
    """实时 List 被 1000 条新消息覆盖，也不能挤掉尚未落库的成功尾部日志。"""
    worker_bus = make_bus()
    collector_bus = make_bus()
    worker_bus.publish({
        "type": "worker_log",
        "worker_id": "w-success",
        "job_id": "job-success",
        "lines": ["啊~肘击成功了~♡~"],
    })
    for index in range(1100):
        worker_bus.publish({"type": "noise", "index": index})

    assert not any(
        event.get("job_id") == "job-success"
        for event in collector_bus.recent_events(1000)
    )
    first = collector_bus.pop_persistence_event(timeout=0)
    assert first["job_id"] == "job-success"
    assert first["lines"] == ["啊~肘击成功了~♡~"]
    collector_bus.ack_persistence_event()


def test_unacked_persistence_event_is_replayed_after_collector_restart(make_bus):
    worker_bus = make_bus()
    first_collector = make_bus()
    worker_bus.publish({"type": "job_output_complete", "job_id": "job-1"})

    first = first_collector.pop_persistence_event(timeout=0)
    assert first["job_id"] == "job-1"
    # 模拟数据库落库前 Collector 崩溃：不 ack，重建 API 侧 Bus。
    restarted_collector = make_bus()
    replayed = restarted_collector.pop_persistence_event(timeout=0)
    assert replayed["event_uid"] == first["event_uid"]
    restarted_collector.ack_persistence_event()
    assert restarted_collector.pop_persistence_event(timeout=0) is None


def test_partial_persistence_batch_confirmation_replays_unconfirmed_prefix(make_bus):
    publisher = make_bus()
    for phase in ("log-1", "log-2", "started"):
        publisher.publish({"type": phase})
    collector = make_bus()
    batch = collector.read_persistence_batch(10)
    assert [event["type"] for _, event in batch] == ["log-1", "log-2", "started"]
    collector.ack_persistence_batch([batch[0][0]])
    restarted = make_bus()
    assert restarted.read_persistence_batch(10) == batch[1:]
    restarted.ack_persistence_batch([message_id for message_id, _ in batch[1:]])
    assert restarted.read_persistence_batch(10) == []


def test_split_services_recover_success_log_without_duplicate_notification(make_bus, tmp_path, monkeypatch):
    from src import public_task_state
    from src.collector import Collector
    from src.store import Store

    monkeypatch.setattr(public_task_state, "PUBLIC_TASKS_PATH", str(tmp_path / "tasks.json"))
    store = Store(str(tmp_path / "results.db"))
    job = _job()
    job.program = "biliticket"
    assert store.record_attempt(job)
    publisher = make_bus()
    logs = Collector(make_bus(), store, role="logs")
    results = Collector(make_bus(), store, role="results")
    notified = []
    monkeypatch.setattr(results, "_notify_result", notified.append)
    publisher.publish({"type": "worker_log", "worker_id": "w1", "job_id": job.job_id,
                       "lines": ["啊~肘击成功了~♡~"]})
    publisher.publish({"type": "job_output_complete", "worker_id": "w1", "job_id": job.job_id})
    results.tick()
    assert not store.get_worker_logs("w1")
    def offline(_result):
        raise ConnectionError("模拟投递中断")
    monkeypatch.setattr(logs.bus, "push_result", offline)
    with pytest.raises(ConnectionError):
        logs.tick()
    logs._shutdown()
    logs = Collector(make_bus(), store, role="logs")
    assert logs.tick()
    assert not store.get_result(job.job_id)
    assert len(store.get_worker_logs("w1")) == 1
    results._drain_results()
    assert store.get_result(job.job_id)["success"]
    assert not notified
    attempt = store.get_attempt(job.job_id)
    match = {"order_id": "12345678901", "created_at": 1700000000}
    results._process_biliticket_order_match(job.job_id, attempt, match)
    results._process_biliticket_order_match(job.job_id, attempt, match)
    assert [r.order_id for r in notified] == ["12345678901"]
    logs._shutdown()
    results._shutdown()
    store.close()


def test_log_subscription_batches_preserve_order_and_timestamps(make_bus):
    from src.clock import FakeClock
    from src.worker_agent import WorkerAgent

    clock = FakeClock(100)
    bus = make_bus()
    agent = WorkerAgent("w1", bus, clock=clock)
    job = _job()
    agent._publish_worker_log_lines(job, ["重复"])
    clock.advance(2)
    agent._publish_worker_log_lines(job, ["重复"])
    assert not bus.read_persistence_batch(2)
    clock.advance(3)
    agent._pump_logs()
    [(message, batch)] = bus.read_persistence_batch(2)
    assert batch["lines"] == ["重复", "重复"]
    assert batch["line_ts"] == [100, 102]
    bus.ack_persistence_batch([message])
    agent._publish_worker_log_lines(job, ["账号异常"])
    assert bus.read_persistence_batch(2)[0][1]["priority"]
    assert bus.recent_events(5) == []
    agent._publish_worker_log_lines(job, ["订阅前"])
    bus.mark_log_interest("w1")
    clock.advance(1)
    agent._pump_logs()
    assert bus.recent_events(1)[0]["lines"] == ["订阅前"]
    agent._publish_worker_log_lines(job, ["订阅中"])
    assert bus.recent_events(1)[0]["lines"] == ["订阅中"]


def test_order_hint_recovery_before_archival_does_not_confirm_order(make_bus, tmp_path, monkeypatch):
    from src import public_task_state
    from src.collector import Collector
    from src.store import Store
    from src.worker_agent import WorkerAgent

    monkeypatch.setattr(public_task_state, "PUBLIC_TASKS_PATH", str(tmp_path / "tasks.json"))
    store = Store(str(tmp_path / "jobs.db"))
    job = _job()
    job.program = "biliticket"
    assert store.record_attempt(job)
    bus = make_bus()
    agent = WorkerAgent("w1", bus)
    agent._publish_worker_log_lines(job, ["开始"])
    agent._publish_worker_log_lines(job, ["请尽快支付"])
    assert not bus.recent_events(5)
    assert bus.read_order_hints(1)  # 取出未确认，模拟结果服务重启
    results = Collector(make_bus(), store, role="results")
    logs = Collector(make_bus(), store, role="logs")
    notified = []
    monkeypatch.setattr(results, "_notify_result", notified.append)
    with monkeypatch.context() as ctx:
        ctx.setattr(results, "_save_result", lambda *args, **kwargs: False)
        results._drain_order_hints()
    assert bus.read_order_hints(1)
    results._drain_order_hints()
    assert not bus.read_order_hints(1)
    assert not store.get_worker_logs("w1")
    assert job.job_id in results._biliticket_order_pending
    assert not notified and not store.get_result(job.job_id)["order_created_at"]
    assert logs.tick()
    assert [row["line"] for row in store.get_worker_logs("w1")] == ["开始", "请尽快支付"]
    assert bus.pop_result(timeout=0) is None
    logs._shutdown()
    results._shutdown()
    store.close()


def test_final_buffer_retries_before_completion_with_same_event_id(make_bus, monkeypatch):
    from src.worker_agent import WorkerAgent

    job = _job()
    job.program = "biliticket"
    bus = make_bus()
    agent = WorkerAgent("w1", bus)
    agent._publish_worker_log_lines(job, ["未满五秒"])
    result = AttemptResult(job_id=job.job_id, worker_id="w1", task_id=job.task_id, success=True)
    ticks = iter([([(job, result)], []), ([], [])])
    monkeypatch.setattr(agent.executor, "tick", lambda: next(ticks))
    publish = bus.publish
    def lost_response(event):
        publish(event)
        raise ConnectionError("应答中断")
    with monkeypatch.context() as ctx:
        ctx.setattr(bus, "publish", lost_response)
        with pytest.raises(ConnectionError):
            agent._poll_results()
    assert bus.pop_result(timeout=0) is None
    agent._poll_results()
    events = [event for _, event in bus.read_persistence_batch(5)]
    assert [e["type"] for e in events] == ["worker_log", "worker_log", "job_output_complete"]
    assert events[0]["event_uid"] == events[1]["event_uid"]
    assert bus.pop_result(timeout=0).job_id == job.job_id


def test_worker_shutdown_archives_pending_and_cancelled_output(make_bus, monkeypatch):
    from src.clock import FakeClock
    from src.worker_agent import WorkerAgent
    from tests.scripted_driver import Behavior, ScriptedDriver

    clock = FakeClock(100)
    job = _job()
    bus = make_bus()
    agent = WorkerAgent("w1", bus, clock=clock)
    driver = ScriptedDriver(default=Behavior(never_finish=True), clock=clock)
    monkeypatch.setattr(driver, "new_output", lambda handle: ["取消尾行"] if handle.cancelled else [])
    assert agent.executor.start(job, driver)
    agent._publish_worker_log_lines(job, ["尚未到期"])
    agent.request_shutdown()
    agent._shutdown()
    events = [event for _, event in bus.read_persistence_batch(3)]
    assert events[0]["lines"] == ["尚未到期", "取消尾行"]
    assert events[1]["type"] == "worker_offline"


def test_targeted_heartbeat_lookup_skips_missing_and_unrelated(make_bus, monkeypatch):
    from src.bus import worker_heartbeats

    bus = make_bus()
    bus.heartbeat("a", {"status": "busy"})
    bus.heartbeat("b", {"status": "idle"})
    monkeypatch.setattr(bus.redis, "hgetall", lambda *_: pytest.fail("不应全量读取"))
    assert worker_heartbeats(bus, [None, ""]) == {}
    assert worker_heartbeats(bus, ["a", "a"])["a"]["status"] == "busy"
    assert list(worker_heartbeats(bus, ["b", "missing"])) == ["b"]
    bus.forget_worker("a")
    assert worker_heartbeats(bus, ["a"]) == {}


def test_idle_worker_keeps_heartbeat_and_resets_polling_on_signal(make_bus):
    from src.clock import FakeClock
    from src.worker_agent import WorkerAgent

    clock = FakeClock(100)
    bus = make_bus()
    agent = WorkerAgent("w1", bus, clock=clock)
    agent._running = True
    agent._beat_now()
    for _ in range(10):
        delay = agent._next_poll_delay()
        assert agent.poll_interval <= delay <= 1
        clock.advance(delay)
        agent.tick_once()
        assert clock.now() - agent._last_hb < agent.heartbeat_interval
    assert agent._next_poll_delay() > agent.poll_interval
    bus.push_signal(ControlSignal(worker_id="w1", signal="pause"))
    agent.tick_once()
    assert bus.get_workers(["w1"])["w1"]["status"] == "paused"
    assert agent._next_poll_delay() == agent.poll_interval


def test_log_stagger_is_stable_and_flushes_at_deadline(make_bus):
    from src.clock import FakeClock
    from src.worker_agent import WorkerAgent

    clock = FakeClock(100)
    bus = make_bus()
    agent = WorkerAgent("w1", bus, clock=clock)
    assert 3.5 <= agent._log_interval <= 5
    assert 32 <= agent._log_threshold <= 40
    assert agent._log_interval == WorkerAgent("w1", bus, clock=clock)._log_interval
    assert agent._log_interval != WorkerAgent("w2", bus, clock=clock)._log_interval
    agent._publish_worker_log_lines(_job(), ["普通日志"])
    clock.advance(agent._log_interval - 0.01)
    agent._pump_logs()
    assert not bus.read_persistence_batch(1)
    clock.advance(0.02)
    agent._pump_logs()
    assert bus.read_persistence_batch(1)[0][1]["lines"] == ["普通日志"]
