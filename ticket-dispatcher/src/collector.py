"""结果收集器（替代 engine）。

降级后没有调度循环——这只是一个被动后台线程：
  1. drain bus 的 AttemptResult → 落 SQLite 历史 + 广播 job_result 事件
  2. drain worker 生命周期事件 → 落 SQLite

无 tick、无模式切换、无 worker 分配、无防重。worker 的实时状态由 bus 心跳
（list_workers）直接表达，API 直接读，不经这里。
"""
from __future__ import annotations
from concurrent.futures import Future, ThreadPoolExecutor
import logging
import re
import time

from .bus import Bus, get_bus
from .models import AttemptResult
from .notify import Notifier
from .store import Store

log = logging.getLogger("collector")

_BILITICKET_ORDER_RETRY_INTERVAL = 3.0
_BILITICKET_ORDER_LOOKUP_WINDOW = 15 * 60
_BILITICKET_ORDER_RESTART_RECOVERY_WINDOW = 24 * 60 * 60
# Worker 结果与原始日志走不同 Redis 通道，正常情况下以 output_complete 为准。
# 若 Worker 已离线且该事件在进程退出时丢失，短暂等待后允许订单核对继续，
# 避免成功结果因空订单号永久不进入审计。
_BILITICKET_OUTPUT_COMPLETE_GRACE = 15.0
# 订单核对是外部 HTTP I/O。6 路足以覆盖本次每分钟 32 笔的峰值，又不会在
# 2 核 API 主机上制造几十个同时请求；最多只预排一轮，避免未来数百任务时
# ThreadPoolExecutor 的内部队列无界增长。
_BILITICKET_ORDER_WORKERS = 6
_BILITICKET_ORDER_MAX_IN_FLIGHT = _BILITICKET_ORDER_WORKERS * 2
# 云释放包含阿里云 API 与防火墙清理，独立限为 3 路，不能阻塞订单确认循环。
_CLOUD_RELEASE_WORKERS = 3


class Collector:
    def __init__(self, bus: Bus = None, store: Store = None, notifier: Notifier = None):
        self.bus = bus or get_bus()
        self.store = store or Store()
        # 购票后统一推送：成败结果都经这里，一处发推送 = 全 worker 生效（见 src/notify.py）
        self.notifier = notifier if notifier is not None else Notifier()
        self._running = False
        self._last_event_seq = 0   # Lua 增量过滤用的 seq 游标
        # Biliticket 的订单核对只在开票后运行，网络请求放在线程里，不能阻塞结果收集。
        self._biliticket_order_pool = ThreadPoolExecutor(
            max_workers=_BILITICKET_ORDER_WORKERS,
            thread_name_prefix="biliticket-order",
        )
        self._cloud_release_pool = ThreadPoolExecutor(
            max_workers=_CLOUD_RELEASE_WORKERS,
            thread_name_prefix="cloud-release",
        )
        self._biliticket_order_futures: dict[str, Future] = {}
        self._biliticket_order_next_check: dict[str, float] = {}
        self._biliticket_order_pending: dict[str, float] = {}
        # 订单列表已确认、但 Worker 原始日志仍在回流的任务。严格匹配证据先暂存，
        # 正常等待 output_complete；事件丢失或心跳卡住时由短宽限期兜底完成。
        self._biliticket_order_confirmed: dict[str, tuple[dict, dict]] = {}
        self._biliticket_order_last_scan = 0.0
        now = time.time()
        for row in self.store.get_unresolved_biliticket_results(
            now - _BILITICKET_ORDER_RESTART_RECOVERY_WINDOW
        ):
            job_id = str(row.get("job_id") or "")
            if job_id:
                # 重启后重新给近期遗留结果一个完整查单窗口，不能沿用已经过期的
                # 原结果时间，否则服务一启动就会再次丢弃它。
                self._biliticket_order_pending[job_id] = (
                    now + _BILITICKET_ORDER_LOOKUP_WINDOW
                )

    def start(self):
        self._running = True
        log.info("Collector 启动：drain results + worker events → store")
        while self._running:
            try:
                self._drain_results()
                self._drain_worker_events()
                self._poll_biliticket_order_checks()
                self._flush_biliticket_order_confirmed()
                self._schedule_biliticket_order_checks()
                time.sleep(0.2)
            except KeyboardInterrupt:
                break
            except Exception as e:  # noqa: BLE001
                log.error("Collector 异常: %s", e, exc_info=True)
                time.sleep(1)
        self._shutdown()

    def stop(self):
        self._running = False

    def _drain_results(self):
        for _ in range(50):
            result = self.bus.pop_result(timeout=0)
            if result is None:
                break
            processed = self._process_result(result)
            if processed is None:
                break
            self.bus.ack_result()

    def _process_result(self, result: AttemptResult) -> bool | None:
        if str(result.task_id or "").startswith("cpp-task-"):
            from .cpp_business.cloud_execution import handle_result
            from .cpp_business.router import repository as cpp_repository

            processed = handle_result(cpp_repository, result)
            if processed:
                self.bus.publish({
                    "type": "cpp_job_result", "job_id": result.job_id,
                    "task_id": result.task_id, "worker_id": result.worker_id,
                    "success": result.success, "order_id": result.order_id,
                })
            return processed
        get_attempt = getattr(self.store, "get_attempt", None)
        attempt = (get_attempt(result.job_id) or {}) if callable(get_attempt) else {}
        is_biliticket = str(attempt.get("program") or "").lower() == "biliticket"
        existing = self.store.get_result(result.job_id)
        if existing and bool(existing.get("success")):
            if result.success and result.order_id and not existing.get("order_id"):
                if not self.store.record_result(result):
                    return None
                from .public_task_state import persist_public_task_result

                persist_public_task_result(result)
                if is_biliticket:
                    self._queue_biliticket_order_check(result)
                elif float(result.order_created_at or 0) > 0:
                    self._clear_biliticket_order_check(result.job_id)
                else:
                    self._queue_biliticket_order_check(result)
                self.bus.publish({
                    "type": "job_result",
                    "job_id": result.job_id,
                    "task_id": result.task_id,
                    "worker_id": result.worker_id,
                    "success": True,
                    "order_id": result.order_id,
                    "reason": result.reason,
                    "detail": result.detail,
                    "order_created_at": result.order_created_at,
                })
                log.info(
                    "成功结果已补回订单号: job=%s order=%s",
                    result.job_id,
                    result.order_id,
                )
                if not is_biliticket:
                    self._notify_result(result)
            elif result.success and (
                not existing.get("order_id")
                or not float(existing.get("order_created_at") or 0)
            ):
                self._queue_biliticket_order_check(result)
            log.info("忽略重复成功结果: job=%s", result.job_id)
            return False
        if existing and not result.success:
            log.info("忽略重复失败结果: job=%s", result.job_id)
            return False

        log.info("收到结果: job=%s success=%s order=%s reason=%s",
                 result.job_id, result.success, result.order_id, result.reason)
        if not self.store.record_result(result):
            return None
        from .public_task_state import persist_public_task_result

        persist_public_task_result(result)
        if result.success and is_biliticket:
            # Biliticket 的原始结果只证明黑盒输出已结束；订单列表核对完成前
            # 不推送、不释放云服务器。
            self._queue_biliticket_order_check(result)
        elif result.success and (
            not result.order_id or not float(result.order_created_at or 0)
        ):
            self._queue_biliticket_order_check(result)
        self.bus.publish({
            "type": "job_result",
            "job_id": result.job_id, "task_id": result.task_id,
            "worker_id": result.worker_id, "success": result.success,
            "order_id": result.order_id, "reason": result.reason,
            "detail": result.detail,
            "order_created_at": result.order_created_at,
        })
        if result.success and not is_biliticket:
            self._release_cloud_after_success(result)
        if not (result.success and is_biliticket):
            self._notify_result(result)
        return True

    def _release_cloud_after_success(self, result: AttemptResult) -> None:
        """把成功后的云释放交给独立有界池，立即让出 Collector 主循环。"""
        try:
            self._cloud_release_pool.submit(
                self._release_cloud_after_success_now,
                result,
            )
        except RuntimeError as exc:
            log.error(
                "云释放线程池已关闭，无法提交自动释放: job=%s error=%s",
                result.job_id,
                exc,
            )

    def _release_cloud_after_success_now(self, result: AttemptResult) -> None:
        try:
            from .cloud import release_cloud_for_job

            released = release_cloud_for_job(result.job_id, reason="job_success")
            if released.get("released"):
                self.bus.publish({
                    "type": "cloud_instance_released",
                    "job_id": result.job_id,
                    "worker_id": result.worker_id,
                    "instance_id": released.get("instance_id"),
                    "reason": "job_success",
                })
                self.store.record_operation(
                    "cloud_instance_released",
                    label=result.task_id or result.job_id,
                    task_id=result.task_id,
                    worker_id=result.worker_id,
                    detail=f"成功后自动释放 {released.get('instance_id') or ''}",
                )
        except Exception as e:  # noqa: BLE001
            log.error(
                "成功结果后的云实例自动释放失败: job=%s error=%s",
                result.job_id,
                e,
                exc_info=True,
            )

    def _notify_result(self, result: AttemptResult) -> bool:
        """订单号完整后再按实例归属推送；Biliticket 回填时会再次进入这里。"""
        # 静态/测试 Notifier 可在读取上下文前快速跳过；生产环境的动态
        # Notifier 必须先拿到 owner_admin_id 才能判断该管理员是否开启推送。
        dynamic_push = bool(getattr(self.notifier, "config_resolver", None))
        if not dynamic_push and not self.notifier.wants(result.success):
            return False

        # 所有平台结果都在这里按任务归属读取管理员推送配置。上下文中的
        # owner_admin_id 决定接收者；attempts 缺失时从 Redis job stream 兜底。
        ctx = self.store.get_attempt(result.job_id) or {}
        if not ctx:
            ctx = self.bus.get_job_context(result.job_id, result.worker_id) or {}
            if ctx:
                log.info("推送上下文从 Redis job stream 补全: job=%s screen=%s sku=%s",
                         result.job_id, ctx.get("screen_name"), ctx.get("sku_desc"))
            else:
                log.warning("推送上下文为空（attempts + job stream 均无 job_id=%s），消息将缺归属和票务信息",
                            result.job_id)
        if result.success and not str(result.order_id or "").strip():
            log.info(
                "%s 成功结果等待订单号后再推送: job=%s",
                str(ctx.get("program") or "未知工具"),
                result.job_id,
            )
            return False
        if not self.notifier.notify_result(result, ctx):
            log.debug(
                "未发送推送: job=%s owner=%s success=%s",
                result.job_id,
                ctx.get("owner_admin_id") or 0,
                result.success,
            )
            return False
        return True

    def _queue_biliticket_order_check(self, result: AttemptResult) -> None:
        attempt = self.store.get_attempt(result.job_id) or {}
        if str(attempt.get("program") or "").lower() != "biliticket":
            return
        self._biliticket_order_pending[result.job_id] = (
            time.time() + _BILITICKET_ORDER_LOOKUP_WINDOW
        )
        self._biliticket_order_next_check.setdefault(result.job_id, 0.0)
        log.info("Biliticket 成功结果资料待补齐，已进入后台订单核对: job=%s", result.job_id)

    def _clear_biliticket_order_check(self, job_id: str) -> None:
        self._biliticket_order_pending.pop(job_id, None)
        self._biliticket_order_next_check.pop(job_id, None)
        self._biliticket_order_confirmed.pop(job_id, None)

    def _biliticket_worker_is_active(self, job_id: str, attempt: dict) -> bool:
        list_workers = getattr(self.bus, "list_workers", None)
        if not callable(list_workers):
            return False
        worker_id = str(attempt.get("worker_id") or "")
        worker = (list_workers() or {}).get(worker_id) or {}
        return (
            str(worker.get("current_job_id") or "") == str(job_id)
            and str(worker.get("status") or "").lower() in ("busy", "paused")
        )

    def _biliticket_output_is_complete(self, job_id: str, attempt: dict) -> bool:
        if float(attempt.get("output_completed_at") or 0) > 0:
            return True
        latest = self.store.get_attempt(job_id) or {}
        return float(latest.get("output_completed_at") or 0) > 0

    def _biliticket_output_is_settled(self, job_id: str, attempt: dict) -> bool:
        """确认不会再有原始输出回流；兼容 Worker 退出时漏掉完成事件。"""
        worker_active = self._biliticket_worker_is_active(job_id, attempt)
        if self._biliticket_output_is_complete(job_id, attempt) and not worker_active:
            return True
        result = self.store.get_result(job_id) or {}
        result_ts = float(result.get("ts") or 0)
        # 结构化成功已经落库且平台订单严格匹配后，15 秒足够最后一批 stdout
        # 通过独立事件通道回流。超过宽限期仍无完成标记时，视为完成事件或
        # Worker 心跳丢失，不能再让真实订单永久卡住。
        return (
            bool(result.get("success"))
            and result_ts > 0
            and time.time() - result_ts >= _BILITICKET_OUTPUT_COMPLETE_GRACE
        )

    def _stage_or_process_biliticket_order_match(
        self, job_id: str, attempt: dict, match: dict
    ) -> None:
        # 只有 Worker 已结束时才能处理订单列表确认。即使已收到结构化成功结果，
        # 只要心跳仍显示该 job 活跃，就继续等待原始 stdout 全部回流。
        if self._biliticket_output_is_settled(job_id, attempt):
            self._process_biliticket_order_match(job_id, attempt, match)
            return
        self._biliticket_order_confirmed[job_id] = (dict(attempt), dict(match))
        # 已拿到严格匹配的平台证据后不再受“未找到订单”的15分钟发现窗口影响。
        self._biliticket_order_pending[job_id] = float("inf")
        log.info(
            "Biliticket 平台订单已确认，等待黑盒结束并完成原始日志回流: job=%s",
            job_id,
        )

    def _flush_biliticket_order_confirmed(self) -> None:
        for job_id, (attempt, match) in list(
            self._biliticket_order_confirmed.items()
        ):
            if self._biliticket_output_is_settled(job_id, attempt):
                # 先移出暂存，避免 _process_result 中的清理与本轮迭代互相覆盖。
                self._biliticket_order_confirmed.pop(job_id, None)
                self._process_biliticket_order_match(job_id, attempt, match)

    def _detect_biliticket_success_log(self, event: dict) -> None:
        from .driver.biliticket import is_biliticket_success_text

        lines = [str(line or "") for line in event.get("lines") or []]
        joined = "\n".join(lines)
        if not is_biliticket_success_text(joined):
            return
        job_id = str(event.get("job_id") or "")
        worker_id = str(event.get("worker_id") or "")
        if not job_id or not worker_id:
            return
        attempt = self.store.get_attempt(job_id) or {}
        if str(attempt.get("program") or "").lower() != "biliticket":
            return
        if self.store.get_result(job_id):
            return
        order_match = re.search(r"订单号[：:\s]*(\d{10,})", joined)
        result = AttemptResult(
            job_id=job_id,
            task_id=str(event.get("task_id") or attempt.get("task_id") or ""),
            worker_id=worker_id,
            success=True,
            order_id=order_match.group(1) if order_match else "",
            reason="ok",
            buyers_secured=list(attempt.get("buyer_ids") or []),
        )
        self._process_result(result)

    def _process_biliticket_order_match(
        self, job_id: str, attempt: dict, match: dict
    ) -> None:
        if not self._biliticket_output_is_settled(job_id, attempt):
            self._biliticket_order_confirmed[job_id] = (dict(attempt), dict(match))
            self._biliticket_order_pending[job_id] = float("inf")
            log.info("Biliticket 订单确认等待原始日志完成: job=%s", job_id)
            return
        existing = self.store.get_result(job_id)
        if existing and not bool(existing.get("success")):
            return
        matched_order_id = str(match.get("order_id") or "")
        matched_created_at = float(match.get("created_at") or 0)
        existing_order_id = str((existing or {}).get("order_id") or "")
        if existing_order_id and existing_order_id != matched_order_id:
            log.warning(
                "Biliticket 订单核对与已存订单号不一致，拒绝确认: job=%s stored=%s matched=%s",
                job_id,
                existing_order_id,
                matched_order_id,
            )
            return
        if (
            existing_order_id
            and float((existing or {}).get("order_created_at") or 0) > 0
            and str((existing or {}).get("detail") or "")
            == "confirmed_by_bilibili_order_list"
        ):
            self._clear_biliticket_order_check(job_id)
            return
        worker_id = str(attempt.get("worker_id") or "")
        result = AttemptResult(
            job_id=job_id,
            task_id=str((existing or {}).get("task_id") or attempt.get("task_id") or ""),
            worker_id=str((existing or {}).get("worker_id") or worker_id),
            success=True,
            order_id=existing_order_id or matched_order_id,
            reason="ok",
            detail="confirmed_by_bilibili_order_list",
            buyers_secured=list(
                (existing or {}).get("buyers_secured") or attempt.get("buyer_ids") or []
            ),
            order_created_at=matched_created_at,
            ts=float((existing or {}).get("ts") or time.time()),
        )
        # 订单列表在这一刻已经返回真实状态，必须与订单号一起落库；否则账号
        # 之后失效或订单移出近期列表时，审计页只剩成功结果却没有状态证据。
        from .platform.order_list import normalize_order_status

        detected_status = normalize_order_status(
            {
                "order_id": result.order_id,
                "status": match.get("status"),
                "refund_status": match.get("refund_status"),
                "status_text": match.get("status_text"),
                "ctime": match.get("ctime"),
            },
            str(attempt.get("account_id") or ""),
            time.time(),
        )
        if detected_status["account_id"] and int(detected_status["status"] or 0) > 0:
            self.store.record_order_statuses([detected_status])
        if not self.store.record_result(result):
            return
        from .public_task_state import persist_public_task_result

        persist_public_task_result(result)
        self._clear_biliticket_order_check(job_id)
        self.bus.publish({
            "type": "job_result",
            "job_id": job_id,
            "task_id": result.task_id,
            "worker_id": result.worker_id,
            "success": True,
            "order_id": result.order_id,
            "reason": result.reason,
            "detail": result.detail,
            "order_created_at": result.order_created_at,
        })
        confirmation_line = (
            "[ticket-dispatcher] 已通过账号订单列表确认 Biliticket 抢票成功，"
            f"订单号 {result.order_id}，正在自动释放云服务器"
        )
        confirmation_ts = time.time()
        if not self.store.record_worker_logs(
            result.worker_id,
            job_id=job_id,
            task_id=result.task_id,
            lines=[confirmation_line],
            ts=confirmation_ts,
        ):
            log.error("Biliticket 订单确认日志落库失败，暂不释放云服务器: job=%s", job_id)
            self._queue_biliticket_order_check(result)
            return
        self.bus.publish({
            "type": "worker_log",
            "worker_id": result.worker_id,
            "job_id": job_id,
            "task_id": result.task_id,
            "lines": [confirmation_line],
            "ts": confirmation_ts,
            "collector_persisted": True,
        })
        self._notify_result(result)
        self._release_cloud_after_success(result)

    def _poll_biliticket_order_checks(self) -> None:
        for job_id, future in list(self._biliticket_order_futures.items()):
            if not future.done():
                continue
            del self._biliticket_order_futures[job_id]
            now = time.time()
            self._biliticket_order_next_check[job_id] = (
                now + _BILITICKET_ORDER_RETRY_INTERVAL
            )
            attempt = self.store.get_attempt(job_id) or {}
            try:
                match = future.result()
            except Exception as exc:  # noqa: BLE001
                log.warning("Biliticket 订单核对失败，稍后重试: job=%s error=%s", job_id, exc)
                continue
            if match:
                self._stage_or_process_biliticket_order_match(job_id, attempt, match)
            elif now >= self._biliticket_order_pending.get(job_id, float("inf")):
                self._clear_biliticket_order_check(job_id)
                log.warning("Biliticket 订单号核对超时: job=%s", job_id)

    def _schedule_biliticket_order_checks(self) -> None:
        now = time.time()
        if now - self._biliticket_order_last_scan < 1:
            return
        self._biliticket_order_last_scan = now
        from .biliticket_order import verify_biliticket_order

        # 成功结果出现后立即查询平台订单；严格匹配证据可以先暂存，最终落库、
        # 推送和释放仍由 _biliticket_output_is_settled 的日志宽限期控制。
        for job_id, expires_at in list(self._biliticket_order_pending.items()):
            if len(self._biliticket_order_futures) >= _BILITICKET_ORDER_MAX_IN_FLIGHT:
                break
            if job_id in self._biliticket_order_confirmed:
                continue
            result = self.store.get_result(job_id) or {}
            if (
                now >= expires_at
                or not bool(result.get("success"))
                or (
                    bool(result.get("order_id"))
                    and float(result.get("order_created_at") or 0) > 0
                )
            ):
                self._clear_biliticket_order_check(job_id)
                continue
            attempt = self.store.get_attempt(job_id) or {}
            if (
                job_id in self._biliticket_order_futures
                or now < self._biliticket_order_next_check.get(job_id, 0)
            ):
                continue
            if result.get("ts"):
                attempt["result_ts"] = float(result["ts"])
            if str(attempt.get("program") or "").lower() != "biliticket":
                self._clear_biliticket_order_check(job_id)
                continue
            self._biliticket_order_futures[job_id] = (
                self._biliticket_order_pool.submit(
                    verify_biliticket_order,
                    dict(attempt),
                    True,
                )
            )

    def _drain_worker_events(self):
        if getattr(self.bus, "supports_durable_events", False):
            # Redis Stream 是可靠持久化队列：逐条落库，成功后才 ack。与用于 UI
            # 回放的 1000 条 List 解耦，Collector 阻塞时也不会丢失日志尾部。
            for _ in range(500):
                ev = self.bus.pop_persistence_event(timeout=0)
                if ev is None:
                    break
                if not self._persist_worker_event(ev):
                    break
                self.bus.ack_persistence_event()
            return

        # 用 events_since（Lua 服务端过滤）替代 recent_events(200)（全量 LRANGE）。
        # 旧方式每 0.2s 拉 200 条全量 JSON（133B×200=27KB×5/s=133KB/s≈1Mbps 网络流量）。
        # 新方式只拉 seq > last 的新事件，无新事件时传输量接近 0。
        events = self.bus.events_since(self._last_event_seq, n=200)
        for ev in events:
            if not self._persist_worker_event(ev):
                break
            seq = ev.get("seq", 0)
            if seq > self._last_event_seq:
                self._last_event_seq = seq

    def _persist_worker_event(self, ev: dict) -> bool:
        worker_types = {"worker_registered", "worker_offline", "worker_error"}
        seq = ev.get("seq", 0)
        etype = ev.get("type", "")
        is_cpp_event = (
            str(ev.get("task_id") or "").startswith("cpp-task-")
            or str(ev.get("worker_id") or "").startswith("cpp-cloud-")
            or str(ev.get("program") or "").lower() == "cppticket"
        )
        if is_cpp_event:
            from .cpp_business.cloud_execution import handle_worker_event
            from .cpp_business.router import repository as cpp_repository

            handle_worker_event(cpp_repository, ev)
            return True
        if etype == "job_started":
            self.store.mark_attempt_started(
                str(ev.get("job_id") or ""),
                started_at=ev.get("ts") or time.time(),
            )
        elif etype == "job_output_complete":
            persisted = self.store.mark_attempt_output_complete(
                str(ev.get("job_id") or ""),
                completed_at=ev.get("ts") or time.time(),
            )
            if not persisted:
                log.warning(
                    "Worker 输出完成标记未落库，保留事件等待重试: worker=%s seq=%s",
                    ev.get("worker_id", ""),
                    seq,
                )
                return False
        elif etype == "worker_log":
            persisted = bool(ev.get("collector_persisted")) or (
                self.store.record_worker_logs(
                    ev.get("worker_id", ""),
                    job_id=ev.get("job_id", ""),
                    task_id=ev.get("task_id", ""),
                    lines=ev.get("lines") or [],
                    ts=ev.get("ts") or time.time(),
                    source_event_uid=str(ev.get("event_uid") or "") or None,
                )
            )
            if not persisted:
                log.warning(
                    "Worker 日志未落库，保留事件等待重试: worker=%s seq=%s",
                    ev.get("worker_id", ""),
                    seq,
                )
                return False
            self._detect_biliticket_success_log(ev)
        elif etype == "worker_error":
            self.store.record_worker_event(
                ev.get("worker_id", ""), f"error:{ev.get('reason', '')}",
                ev.get("detail", "") or str(ev.get("task_id", "")))
        elif etype in worker_types:
            self.store.record_worker_event(
                ev.get("worker_id", ""), etype,
                str({k: v for k, v in ev.items() if k not in ("type", "ts")}))
        return True

    def _shutdown(self):
        log.info("Collector 关闭")
        self._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
        # 已确认订单绝不能因 API 正常重启而跳过服务器释放；最多 3 路并发，
        # 等待队列收口后再关闭 Store，避免后台线程写已关闭的 SQLite 连接。
        self._cloud_release_pool.shutdown(wait=True, cancel_futures=False)
        self.store.close()
