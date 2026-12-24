"""结果服务负责核单与通知，日志服务负责 Worker 事件持久化。
开发环境保留同进程模式。日志中的补充成功信号交回结果队列单点处理。
"""
from __future__ import annotations
from concurrent.futures import Future, ThreadPoolExecutor
import logging
import os
import re
import time

from .bus import Bus, get_bus, worker_heartbeats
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
# 外部查单并发独立于后台审计查询，未配置时保持原有 6 路。
_BILITICKET_ORDER_WORKERS = 6
# 云释放包含阿里云 API 与防火墙清理，独立限为 3 路，不能阻塞订单确认循环。
_CLOUD_RELEASE_WORKERS = 3


def _order_workers() -> int:
    try:
        count = int(os.getenv("BILITICKET_ORDER_WORKERS", str(_BILITICKET_ORDER_WORKERS)))
        if 1 <= count <= 12:
            return count
    except ValueError:
        pass
    log.warning("BILITICKET_ORDER_WORKERS 应为 1 至 12 的整数，使用默认值 %d", _BILITICKET_ORDER_WORKERS)
    return _BILITICKET_ORDER_WORKERS


class Collector:
    def __init__(self, bus: Bus = None, store: Store = None, notifier: Notifier = None,
                 *, role: str = "combined"):
        if role not in ("combined", "logs", "results"):
            raise ValueError(role)
        self.role = role
        self.bus = bus or get_bus()
        self.store = store or Store()
        # 购票后统一推送：成败结果都经这里，一处发推送 = 全 worker 生效（见 src/notify.py）
        self.notifier = notifier if notifier is not None else Notifier()
        self._running = False
        self._last_event_seq = 0   # Lua 增量过滤用的 seq 游标
        # Biliticket 的订单核对只在开票后运行，网络请求放在线程里，不能阻塞结果收集。
        workers = _order_workers()
        self._order_max_in_flight = workers * 2
        self._biliticket_order_pool = ThreadPoolExecutor(
            max_workers=workers,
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
        if role == "logs":
            return
        now = time.time()
        since = now - _BILITICKET_ORDER_RESTART_RECOVERY_WINDOW
        rows = (self.store.get_unresolved_biliticket_results(since, limit=10000)
                if role == "results" else self.store.get_unresolved_biliticket_results(since))
        for row in rows:
            job_id = str(row.get("job_id") or "")
            if job_id:
                # 重启后重新给近期遗留结果一个完整查单窗口，不能沿用已经过期的
                # 原结果时间，否则服务一启动就会再次丢弃它。
                self._biliticket_order_pending[job_id] = (
                    now + _BILITICKET_ORDER_LOOKUP_WINDOW
                )

    def start(self):
        self._running = True
        log.info("Collector 启动，角色 %s", self.role)
        try:
            while self._running:
                try:
                    if not self.tick():
                        time.sleep(0.2)
                except KeyboardInterrupt:
                    break
                except Exception:
                    log.exception("Collector 处理失败，保留未确认消息")
                    time.sleep(1)
        finally:
            self._shutdown()

    def tick(self) -> bool:
        """两个服务不交叉消费。日志有积压时连续取批，空闲或写入失败时退让。"""
        if self.role == "logs":
            return self._drain_persistence_batch()
        # 优先处理提示，独立于原始日志队列。提示投递失败不能拖住真实结果。
        if hasattr(self.bus, "read_order_hints"):
            self._drain_order_hints()
        self._drain_results()
        if self.role == "combined":
            self._drain_worker_events()
        self._poll_biliticket_order_checks()
        self._schedule_biliticket_order_checks()
        self._flush_biliticket_order_confirmed()
        return False

    def stop(self):
        self._running = False

    def _drain_order_hints(self):
        processed = []
        try:
            for message_id, event in self.bus.read_order_hints(50):
                if self._detect_biliticket_success_log(event) is False:
                    break
                processed.append(message_id)
            if processed:
                self.bus.ack_order_hints(processed)
        except Exception:
            log.exception("优先订单提示处理失败，保留未确认消息")

    def _drain_results(self):
        for _ in range(50):
            result = self.bus.pop_result(timeout=0)
            if result is None:
                break
            processed = self._process_result(result)
            if processed is None:
                break
            self.bus.ack_result()

    def _save_result(self, result: AttemptResult, *, request_release: bool, confirmation=None) -> bool:
        from .public_task_state import persist_public_task_result

        deferred = self.role == "results" and request_release and result.success
        record = getattr(self.store, "record_dispatch_result", None)
        if self.role == "results" and callable(record):
            return record(result, request_release=deferred, confirmation=confirmation)
        if not self.store.record_result(result):
            return False
        persist_public_task_result(result, request_release=deferred)
        if confirmation:
            return self.store.record_worker_logs(
                result.worker_id, job_id=result.job_id, task_id=result.task_id,
                lines=confirmation["lines"], ts=confirmation["ts"], source_event_uid=confirmation["event_uid"],
            )
        return True

    def _process_result(self, result: AttemptResult) -> bool | None:
        if str(result.task_id or "").startswith("cpp-task-"):
            from .cpp_business.cloud_execution import handle_result
            from .cpp_business.router import repository as cpp_repository

            processed = handle_result(cpp_repository, result, defer_release=self.role == "results")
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
                if not self._save_result(result, request_release=not is_biliticket):
                    return None
                if is_biliticket:
                    self._queue_biliticket_order_check(result)
                elif float(result.order_created_at or 0) > 0:
                    self._clear_biliticket_order_check(result.job_id)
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
            elif is_biliticket and result.success and (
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
        if not self._save_result(result, request_release=not is_biliticket):
            return None
        if result.success and is_biliticket:
            # Biliticket 的原始结果只证明黑盒输出已结束；订单列表核对完成前
            # 不推送、不释放云服务器。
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
        """拆分时释放意图已随成功状态持久化，由云服务领取。"""
        if self.role == "results":
            return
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
        # 调用方已核对任务类型，重复提示无需再次查库或延长发现窗口。
        if result.job_id in self._biliticket_order_pending:
            return
        now = time.time()
        self._biliticket_order_pending[result.job_id] = now + _BILITICKET_ORDER_LOOKUP_WINDOW
        self._biliticket_order_next_check[result.job_id] = now
        log.info("Biliticket 成功结果资料待补齐，已进入后台订单核对: job=%s", result.job_id)

    def _clear_biliticket_order_check(self, job_id: str) -> None:
        self._biliticket_order_pending.pop(job_id, None)
        self._biliticket_order_next_check.pop(job_id, None)
        self._biliticket_order_confirmed.pop(job_id, None)

    def _process_biliticket_order_match(
        self, job_id: str, attempt: dict, match: dict, *, defer=False,
    ) -> None:
        # 已有严格匹配证据，不再重复查询平台。一个调度周期的回执合并检查。
        self._biliticket_order_confirmed[job_id] = (dict(attempt), dict(match))
        self._biliticket_order_pending[job_id] = float("inf")
        if not defer:
            self._flush_biliticket_order_confirmed()

    def _flush_biliticket_order_confirmed(self) -> None:
        waiting = self._biliticket_order_confirmed
        if not waiting:
            return
        states = self.store.order_output_states(waiting)
        # 仅已收到输出完成标记的任务需要检查心跳，其他任务只检查原有宽限期。
        workers = worker_heartbeats(self.bus, (
            attempt.get("worker_id") for job_id, (attempt, _) in waiting.items()
            if states.get(job_id, (False,))[0]
        ))
        for job_id, (attempt, match) in list(waiting.items()):
            complete, success, result_ts = states.get(job_id, (False, False, 0))
            worker = workers.get(attempt.get("worker_id")) or {}
            active = (
                str(worker.get("current_job_id") or "") == job_id
                and str(worker.get("status") or "").lower() in ("busy", "paused")
            )
            # 结构化成功且平台订单严格匹配后，保留完成事件丢失时的宽限期兜底。
            grace_elapsed = (
                success and result_ts > 0
                and time.time() - result_ts >= _BILITICKET_OUTPUT_COMPLETE_GRACE
            )
            if (complete and not active) or grace_elapsed:
                self._commit_biliticket_order_match(job_id, attempt, match)

    def _detect_biliticket_success_log(self, event: dict) -> bool | None:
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
        if self.role == "logs":
            # 投递失败时保留原日志消息。结果消费者按 job_id 处理重放。
            self.bus.push_result(result)
        else:
            return self._process_result(result) is not None

    def _commit_biliticket_order_match(self, job_id: str, attempt: dict, match: dict) -> None:
        existing = self.store.get_result(job_id)
        if existing and not bool(existing.get("success")):
            self._clear_biliticket_order_check(job_id)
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
            self._clear_biliticket_order_check(job_id)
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
        confirmation_line = (
            "[ticket-dispatcher] 已通过账号订单列表确认 Biliticket 抢票成功，"
            f"订单号 {result.order_id}，正在自动释放云服务器"
        )
        confirmation_ts = time.time()
        confirmation = {
            "type": "worker_log",
            "worker_id": result.worker_id,
            "job_id": job_id,
            "task_id": result.task_id,
            "lines": [confirmation_line],
            "ts": confirmation_ts,
            "collector_persisted": True,
            "event_uid": f"confirmed-{job_id}",
        }
        if not self._save_result(result, request_release=True, confirmation=confirmation):
            log.error("Biliticket 确认结果写入失败，等待重试: job=%s", job_id)
            return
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
        self.bus.publish(confirmation)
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
            try:
                match = future.result()
            except Exception as exc:  # noqa: BLE001
                log.warning("Biliticket 订单核对失败，稍后重试: job=%s error=%s", job_id, exc)
                continue
            if match:
                attempt = self.store.get_attempt(job_id) or {}
                self._process_biliticket_order_match(job_id, attempt, match, defer=True)
            elif now >= self._biliticket_order_pending.get(job_id, float("inf")):
                self._clear_biliticket_order_check(job_id)
                log.warning("Biliticket 订单号核对超时: job=%s", job_id)

    def _schedule_biliticket_order_checks(self) -> None:
        now = time.time()
        available = self._order_max_in_flight - len(self._biliticket_order_futures)
        if available <= 0 or not self._biliticket_order_pending:
            return
        from .biliticket_order import verify_biliticket_order

        # 每轮回收完成名额后立即补位，按应查时间排队，避免重试反复挤占新订单。
        due = []
        for job_id, expires_at in list(self._biliticket_order_pending.items()):
            if job_id in self._biliticket_order_confirmed or job_id in self._biliticket_order_futures:
                continue
            if now >= expires_at:
                self._clear_biliticket_order_check(job_id)
                log.warning("Biliticket 订单号核对超时: job=%s", job_id)
                continue
            next_check = self._biliticket_order_next_check.get(job_id, 0)
            if next_check <= now:
                due.append((next_check, job_id))
        due.sort(key=lambda item: item[0])
        for _, job_id in due:
            if available <= 0:
                break
            result = self.store.get_result(job_id) or {}
            if (
                not bool(result.get("success"))
                or (
                    bool(result.get("order_id"))
                    and float(result.get("order_created_at") or 0) > 0
                )
            ):
                self._clear_biliticket_order_check(job_id)
                continue
            attempt = self.store.get_attempt(job_id) or {}
            if result.get("ts"):
                attempt["result_ts"] = float(result["ts"])
            if str(attempt.get("program") or "").lower() != "biliticket":
                self._clear_biliticket_order_check(job_id)
                continue
            available -= 1
            self._biliticket_order_futures[job_id] = (
                self._biliticket_order_pool.submit(
                    verify_biliticket_order,
                    dict(attempt),
                    True,
                )
            )

    def _drain_worker_events(self):
        if getattr(self.bus, "supports_durable_events", False):
            if callable(getattr(self.bus, "read_persistence_batch", None)):
                self._drain_persistence_batch()
                return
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

    @staticmethod
    def _is_cpp_event(ev: dict) -> bool:
        return (
            str(ev.get("task_id") or "").startswith("cpp-task-")
            or str(ev.get("worker_id") or "").startswith("cpp-cloud-")
            or str(ev.get("program") or "").lower() == "cppticket"
        )
    def _drain_persistence_batch(self) -> bool:
        records = self.bus.read_persistence_batch(256)
        finished = []
        logs = []

        def flush_logs() -> bool:
            if not logs:
                return True
            events = [event for _, event in logs]
            if not self.store.record_worker_log_events(events):
                return False
            for message_id, event in logs:
                # 兼容尚未升级、不发送独立提示的 Worker。
                if not event.get("order_hint"):
                    self._detect_biliticket_success_log(event)
                finished.append(message_id)
            logs.clear()
            return True

        try:
            for message_id, event in records:
                if (event.get("type") == "worker_log" and not self._is_cpp_event(event)
                        and not event.get("collector_persisted")):
                    logs.append((message_id, event))
                    continue
                if not flush_logs() or not self._persist_worker_event(event):
                    return False
                finished.append(message_id)
            return flush_logs() and bool(finished)
        finally:
            # 只确认已落库的前缀。异常或重启后，未确认事件仍从 Redis 继续处理。
            self.bus.ack_persistence_batch(finished)

    def _persist_worker_event(self, ev: dict) -> bool:
        seq = ev.get("seq", 0)
        worker_types = {"worker_registered", "worker_offline", "worker_error"}
        etype = ev.get("type", "")
        if self._is_cpp_event(ev):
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
        if self.role == "combined":
            self.store.close()
