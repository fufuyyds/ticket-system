"""Worker agent：真正的 Worker 节点循环。

与 API 节点跑在不同进程/机器上，两者唯一的通信通道是 Bus。

生命周期：
  1. 向 bus 注册 + 周期心跳（状态变化时立即心跳，让控制台即时反映）
  2. 从 bus 消费定向到本 Worker 的 Job
  3. 交 Executor 拉起 Driver 子进程（黑盒 bot）
  4. tick() 轮询结果，上报 AttemptResult，完成后自动回 IDLE
  5. 处理 ControlSignal（cancel = 前端"停止"）：终止在飞 Job

用法：
  from worker_agent import WorkerAgent
  agent = WorkerAgent("worker_001", bus, max_slots=3)
  agent.run()  # 阻塞主循环
"""
from __future__ import annotations
import logging
import re
import uuid
import zlib
from collections import deque
from typing import Optional

from .bus import Bus
from .clock import Clock, DEFAULT_CLOCK
from .driver import get_driver
from .driver.biliticket import is_biliticket_success_text
from .executor import Executor
from .models import AttemptResult, ControlSignal, Job

log = logging.getLogger("worker")


# 只影响上传时机。成功判断仍使用 Driver 和账号订单核对逻辑。
_URGENT_LOG = re.compile(
    r"成功|订单号|失败|异常|退出|失效|过期|登录失效|风控|错误|"
    r"order[_ ]?id|success|failed|error|exception|fatal|traceback|exit code", re.I,
)
_LOG_BATCH_SECONDS = 5
_LOG_CHUNK = 40


class WorkerAgent:
    def __init__(self, worker_id: str, bus: Bus, max_slots: int = 3,
                 poll_interval: float = 0.3, heartbeat_interval: float = 1.5,
                 clock: Optional[Clock] = None, driver_factory=None,
                 program: str = "", public_ip: str = ""):
        self.worker_id = worker_id
        self.bus = bus
        self.program = program   # 本节点跑什么 bot，随心跳上报，让控制台认得自注册的活 worker
        self.public_ip = public_ip  # 随心跳上报，前端「出口」列显示
        self.clock = clock or DEFAULT_CLOCK
        # driver_factory(program) -> Driver；默认走全局工厂，测试可注入 ScriptedDriver
        self._driver_factory = driver_factory or get_driver
        self.executor = Executor(max_slots=max_slots, clock=self.clock)
        self.poll_interval = poll_interval
        self.heartbeat_interval = heartbeat_interval
        self._running = False
        self._paused = False                         # 前端「暂停」：暂停在飞进程，并停止消费新 Job
        self._current_task_id: Optional[str] = None
        self._current_job_id: Optional[str] = None
        self._current: Optional[dict] = None        # 当前在抢什么的富信息（控制台「当前」展示）
        self._last_result: Optional[dict] = None   # 供控制台展示上次抢票结果
        self._last_hb = 0.0
        self._announce_offline = True
        self._batch_logs = bool(getattr(bus, "supports_durable_events", False)
                                and callable(getattr(bus, "log_wanted", None)))
        # 不同节点采用固定的上传周期和行数门槛，重启后仍错峰。
        phase = zlib.crc32(worker_id.encode())
        self._log_interval = _LOG_BATCH_SECONDS - (phase % 1501) / 1000
        self._log_threshold = _LOG_CHUNK - (phase >> 16) % 9
        self._idle_ticks = 0
        self._watch_check_at = float("-inf")
        self._watched = False
        self._log_buffers = {}
        self._outbox = deque()
        self._pending_results = deque()

    # ── 主循环 ──

    def run(self):
        self._running = True
        self._register()
        log.info("Worker agent 启动: %s (max_slots=%d)", self.worker_id, self.executor.max_slots)
        while self._running:
            try:
                self.tick_once()
                self.clock.sleep(self._next_poll_delay())
            except KeyboardInterrupt:
                log.info("收到中断，关闭 Worker agent")
                break
            except Exception as e:  # noqa: BLE001
                log.error("主循环异常: %s", e, exc_info=True)
                self.clock.sleep(1)
        self._shutdown()

    def _next_poll_delay(self) -> float:
        """连续空闲才退让，运行中、待上报和正常心跳不受影响。"""
        if (self.executor.busy_slots or self._pending_results or self._outbox
                or self._log_buffers or not self._running):
            self._idle_ticks = 0
            return self.poll_interval
        self._idle_ticks = min(self._idle_ticks + 1, 10)
        delay = self.poll_interval * 2 ** (self._idle_ticks // 5)
        until_beat = self._last_hb + self.heartbeat_interval - self.clock.now()
        return max(self.poll_interval, min(delay, 1.0, until_beat))

    def tick_once(self):
        """单轮：心跳 + 消费 Job + 轮询结果 + 处理信号。测试可直接调用（配合 FakeClock）。"""
        now = self.clock.now()
        was_running = self._running
        # 心跳
        if now - self._last_hb >= self.heartbeat_interval:
            self._heartbeat()
            self._last_hb = now
        # 处理控制信号（先于 poll：cancel 产出的 cancelled 结果同 tick 被 _poll_results 收走）
        self._process_signals()
        if was_running and not self._running:
            return
        # 消费 Job
        self._try_consume()
        # 推送黑盒实时 log（增量）
        self._pump_logs()
        # 轮询结果（含 cancel/超时 产出的结果 → 清当前 + 立即心跳）
        self._poll_results()

    def request_shutdown(self):
        self._running = False

    def stop(self, cancel_running: bool = True, announce_offline: bool = True,
             reason: str = "worker_shutdown", detail: str = ""):
        self._running = False
        self._announce_offline = announce_offline
        if cancel_running:
            self.executor.cancel_all(graceful=False, reason=reason, detail=detail)
            self._flush_shutdown_logs()
            self._current_task_id = None
            self._current_job_id = None
            self._current = None
            if announce_offline:
                self.bus.heartbeat(self.worker_id, {
                    "worker_id": self.worker_id,
                    "status": "offline",
                    "paused": self._paused,
                    "program": self.program,
                    "public_ip": self.public_ip,
                    "busy_slots": 0,
                    "max_slots": self.executor.max_slots,
                    "current_task_id": None,
                    "current_job_id": None,
                    "current": None,
                    "last_result": self._last_result,
                })

    # ── 注册 / 心跳 ──

    def _register(self):
        self.bus.heartbeat(self.worker_id, {
            "worker_id": self.worker_id,
            "status": "idle",
            "program": self.program,
            "max_slots": self.executor.max_slots,
            "public_ip": self.public_ip,
        })
        self.bus.publish({
            "type": "worker_registered",
            "worker_id": self.worker_id, "program": self.program,
            "max_slots": self.executor.max_slots,
        })

    def _beat_now(self):
        """状态变化时立即心跳（覆盖 heartbeat_interval 节流），让控制台即时反映。"""
        self._heartbeat()
        self._last_hb = self.clock.now()

    def _heartbeat(self):
        # paused 优先：在飞 BHYG 进程已 SIGSTOP 时，控制台和用户任务都应显示为已停止。
        if self._paused:
            status = "paused"
        elif self.executor.busy_slots > 0:
            status = "busy"
        else:
            status = "idle"
        self.bus.heartbeat(self.worker_id, {
            "worker_id": self.worker_id,
            "status": status,
            "paused": self._paused,
            "program": self.program,
            "public_ip": self.public_ip,
            "busy_slots": self.executor.busy_slots,
            "max_slots": self.executor.max_slots,
            "current_task_id": self._current_task_id,
            "current_job_id": self._current_job_id,
            "current": self._current,
            "last_result": self._last_result,
        })

    # ── 当前任务富信息 ──

    @staticmethod
    def _summarize_job(job: Job) -> dict:
        """把 Job 摘成控制台「当前」要展示的富信息（在抢什么票/谁的号/哪些购票人）。"""
        acc = job.account or {}
        return {
            "label": job.task_id,
            "job_id": job.job_id,
            "program": job.program,
            "project_id": job.project_id,
            "screen_id": job.screen_id,
            "sku_id": job.sku_id,
            "screen_name": job.screen_name,
            "sku_desc": job.sku_desc,
            "account": acc.get("username") or acc.get("account_id", ""),
            "uid": acc.get("uid", 0),
            "buyers": [b.get("name", "") for b in job.buyers],
            "deadline": job.deadline,
            "assigned_at": job.created_at,   # 指派时刻（卡点单派下去挂着等开售，用于显示已挂多久）
        }

    # ── 消费 Job ──

    def _try_consume(self):
        if self._paused:
            return   # 已暂停：不消费新 Job（在飞 Job 由 _poll_results 照常收尾）
        if self.executor.free_slots <= 0:
            return
        job = self.bus.pop_job(self.worker_id, timeout=0)
        if job is None:
            return
        self._idle_ticks = 0
        configured_program = (self.program or "").strip().lower()
        job_program = (job.program or "").strip().lower()
        if configured_program and job_program != configured_program:
            detail = (
                f"Worker {self.worker_id} 固定为 {configured_program}，"
                f"拒绝执行 {job_program or '(未指定)'} 任务"
            )
            result = AttemptResult(
                job_id=job.job_id,
                task_id=job.task_id,
                worker_id=self.worker_id,
                success=False,
                reason="worker_program_mismatch",
                detail=detail,
            )
            self.bus.push_result(result)
            self._report_error(result)
            self.bus.ack_job()
            log.error(detail)
            return
        self.bus.publish({
            "type": "worker_log",
            "realtime": self._log_watched(),
            "worker_id": self.worker_id,
            "job_id": job.job_id,
            "task_id": job.task_id,
            "lines": [
                f"[ticket-dispatcher] 收到任务，准备启动 {job.program}: "
                f"{job.task_id or job.job_id}"
            ],
        })
        log.info("[%s] 收到 Job: task=%s buyers=%s attempt=%d",
                 self.worker_id, job.task_id, job.buyer_ids, job.attempt_no)
        try:
            driver = self._driver_factory(job.program)
        except Exception as e:  # noqa: BLE001
            import traceback
            tb = traceback.format_exc()
            log.error("[%s] 获取 Driver 失败: %s，上报错误结果", self.worker_id, e)
            result = AttemptResult(
                job_id=job.job_id, task_id=job.task_id, worker_id=self.worker_id,
                success=False, reason=f"driver_error:{e}", detail=tb[-4096:])
            self.bus.push_result(result)
            self._report_error(result)
            self.bus.ack_job()
            return
        try:
            driver.prepare(job)
        except Exception as e:  # noqa: BLE001
            import traceback
            tb = traceback.format_exc()
            log.error("[%s] prepare 失败: %s，上报错误结果", self.worker_id, e)
            result = AttemptResult(
                job_id=job.job_id, task_id=job.task_id, worker_id=self.worker_id,
                success=False, reason=f"prepare_error:{e}", detail=tb[-4096:])
            self.bus.push_result(result)
            self._report_error(result)
            self.bus.ack_job()
            return
        started = self.executor.start(job, driver)
        if started:
            self._current_task_id = job.task_id
            self._current_job_id = job.job_id
            self._current = {**self._summarize_job(job), "started_at": self.clock.now()}
            # 订单统计以“黑盒进程实际创建成功”为准，不以派发或审批次数为准。
            self.bus.publish({
                "type": "job_started",
                "worker_id": self.worker_id,
                "job_id": job.job_id,
                "task_id": job.task_id,
                "program": job.program,
            })
            self.bus.publish({
                "type": "worker_log",
                "realtime": self._log_watched(),
                "worker_id": self.worker_id,
                "job_id": job.job_id,
                "task_id": job.task_id,
                "lines": [
                    f"[ticket-dispatcher] {job.program} 黑盒进程已拉起，"
                    f"job={job.job_id}"
                ],
            })
            # executor.start 成功，ack Job 消息（RedisBus 路径：从 PEL 移除）
            self.bus.ack_job()
            self._beat_now()   # 立即心跳：让控制台即时看到 RUNNING

    # ── 轮询结果 ──

    def _poll_results(self):
        done, final_lines = self.executor.tick()
        self._pending_results.extend(done)
        # 完成 slot 的最后一波日志（在 slot 移除前 drain 的），推成 worker_log
        for job, lines in final_lines:
            self._publish_worker_log_lines(job, lines, defer_send=True)
        while self._pending_results:
            job, result = self._pending_results[0]
            self._flush_logs(job.job_id)
            self._send_logs()
            if str(job.program or "").lower() == "biliticket":
                # 严格位于最后一批原始 stdout 之后、结果和 idle 心跳之前。
                self.bus.publish({
                    "type": "job_output_complete",
                    "worker_id": self.worker_id,
                    "job_id": job.job_id,
                    "task_id": job.task_id,
                    "program": job.program,
                })
            log.info("[%s] Job %s 完成: success=%s order=%s reason=%s",
                     self.worker_id, job.job_id, result.success,
                     result.order_id, result.reason)
            self._last_result = {
                "job_id": result.job_id, "task_id": result.task_id,
                "success": result.success, "order_id": result.order_id,
                "reason": result.reason, "detail": result.detail, "ts": result.ts,
            }
            self.bus.push_result(result)
            self._pending_results.popleft()
            if not result.success:
                self._report_error(result)
            # 该 Job 完成 → 抢到/失败/被停都回到空闲
            if job.job_id == self._current_job_id:
                self._current_task_id = None
                self._current_job_id = None
                self._current = None
            self._beat_now()   # 立即心跳：让控制台即时看到 IDLE + last_result

    def _report_error(self, result: AttemptResult):
        """失败（非用户主动停止）→ 发 worker_error 事件，让前端实时高亮 + 落审计。"""
        if result.reason == "cancelled":
            return
        self.bus.publish({
            "type": "worker_error",
            "worker_id": self.worker_id,
            "job_id": result.job_id,
            "task_id": result.task_id,
            "reason": result.reason,
            "detail": result.detail,
        })

    # ── 实时 log 推送 ──

    def _log_watched(self) -> bool:
        if not self._batch_logs:
            return True
        now = self.clock.now()
        if now >= self._watch_check_at:
            self._watch_check_at = now + 1
            try:
                self._watched = self.bus.log_wanted(self.worker_id)
            except Exception:
                # 订阅状态异常不能阻碍归档和任务结束。
                self._watched = False
        return self._watched

    def _pump_logs(self):
        for job, lines in self.executor.drain_output():
            self._publish_worker_log_lines(job, lines, defer_send=True)
        now = self.clock.now()
        for job_id, (_, entries) in list(self._log_buffers.items()):
            if self._log_watched() or now - entries[0][0] >= self._log_interval:
                self._flush_logs(job_id)
        self._send_logs()

    def _publish_worker_log_lines(self, job: Job, lines: list, *, defer_send=False) -> None:
        if not lines:
            return
        now = self.clock.now()
        _, entries = self._log_buffers.setdefault(job.job_id, (job, []))
        entries.extend((now, line) for line in lines)
        if (len(entries) >= self._log_threshold or self._log_watched()
                or any(_URGENT_LOG.search(str(line)) or is_biliticket_success_text(line)
                       for line in lines)):
            self._flush_logs(job.job_id)
        if not defer_send:
            self._send_logs()

    def _flush_logs(self, job_id: str) -> None:
        pending = self._log_buffers.pop(job_id, None)
        if not pending:
            return
        job, entries = pending
        watched = self._log_watched()
        for start in range(0, len(entries), _LOG_CHUNK):
            times, lines = zip(*entries[start:start + _LOG_CHUNK])
            text = "\n".join(map(str, lines))
            self._outbox.append({
                "type": "worker_log", "worker_id": self.worker_id,
                "job_id": job.job_id, "task_id": job.task_id,
                "event_uid": uuid.uuid4().hex, "ts": times[0],
                "lines": list(lines), "line_ts": list(times),
                "realtime": watched,
                "priority": bool(_URGENT_LOG.search(text) or is_biliticket_success_text(text)),
                "order_hint": (str(job.program).lower() == "biliticket"
                               and is_biliticket_success_text(text)),
            })

    def _send_logs(self):
        # 失败时保留原事件标识，后续重试不会重复写入已入库的行。
        while self._outbox:
            self.bus.publish(self._outbox[0])
            self._outbox.popleft()

    def _flush_shutdown_logs(self):
        for job, lines in self.executor.take_cancelled_output():
            self._publish_worker_log_lines(job, lines, defer_send=True)
        for job_id in list(self._log_buffers):
            self._flush_logs(job_id)
        for attempt in range(3):
            try:
                self._send_logs()
                break
            except Exception:
                if attempt == 2:
                    raise
                self.clock.sleep(0.3)

    # ── 处理控制信号 ──

    def _process_signals(self):
        for sig in self.bus.drain_signals(self.worker_id):
            self._idle_ticks = 0
            sig = ControlSignal.from_dict(sig) if isinstance(sig, dict) else sig
            if sig.signal == "cancel":
                # 前端的"停止"：立即终止指定/全部在飞 Job，worker 随即回 IDLE
                reason = sig.reason or "cancelled"
                detail = sig.detail or ""
                if sig.job_id:
                    self.executor.cancel(sig.job_id, reason=reason, detail=detail)
                else:
                    self.executor.cancel_all(reason=reason, detail=detail)
                self._beat_now()
            elif sig.signal == "pause":
                # 前端「暂停」：挂起指定/全部在飞 Job，同时停止消费新 Job。
                self._paused = True
                self.executor.suspend(sig.job_id)
                self._beat_now()
            elif sig.signal == "resume":
                self.executor.resume(sig.job_id)
                self._paused = False
                self._beat_now()
            elif sig.signal == "shutdown":
                # 关闭实例：杀掉在飞黑盒进程，并让该 worker agent 退出主循环。
                self.stop(
                    cancel_running=True,
                    announce_offline=False,
                    reason=sig.reason or "worker_shutdown",
                    detail=sig.detail or "Worker 收到关闭指令",
                )
                self.bus.publish({"type": "worker_deleted", "worker_id": self.worker_id})
                return

    # ── 关闭 ──

    def _shutdown(self):
        log.info("[%s] 关闭中...", self.worker_id)
        self.executor.cancel_all(graceful=False)
        self._flush_shutdown_logs()
        if self._announce_offline:
            self.bus.heartbeat(self.worker_id, {"worker_id": self.worker_id, "status": "offline"})
            self.bus.publish({"type": "worker_offline", "worker_id": self.worker_id})
        log.info("[%s] 已关闭", self.worker_id)
