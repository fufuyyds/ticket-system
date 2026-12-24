"""CPP 独立云 Worker 生命周期；只复用传输与 ECS，不读写 B 站业务状态。"""
from __future__ import annotations

import hashlib
import threading
import time
from datetime import datetime

from src.bus import worker_heartbeats
from src.cloud import AliyunConfig, AliyunEcsClient, allow_redis_from_ip, delete_redis_firewall_for_ip
from src.driver.cppticket import cppticket_config
from src.models import AttemptResult, ControlSignal, Job


# CPP 成功订单的 ECS 释放独立于 B 站任务。阿里云实例刚创建完成时会短暂
# 返回 IncorrectInstanceStatus.Initializing；与 B 站相同，保留成功结果并
# 在后台重试释放，避免成功卡片携带一台闲置服务器。
_SUCCESS_RELEASE_RETRY_LOCK = threading.Lock()
_SUCCESS_RELEASE_RETRY_TASK_IDS: set[str] = set()
_SUCCESS_RELEASE_RETRY_ATTEMPTS = 60
_SUCCESS_RELEASE_RETRY_INTERVAL = 3.0


def _bus():
    from src import api as api_module

    return api_module._bus


def cloud_enabled() -> bool:
    cfg = AliyunConfig.from_env()
    return bool(
        _bus()
        and cfg.access_key_id
        and cfg.access_key_secret
        and (cfg.bootstrap_url or cfg.repo_url)
    )


def _worker_id(task_id: str, launch_attempt: int = 0) -> str:
    """同一次启动保持幂等；释放后重新派发必须使用新的 Worker 身份。"""
    attempt = max(0, int(launch_attempt or 0))
    seed = f"cpp:{task_id}" if attempt == 0 else f"cpp:{task_id}:{attempt}"
    digest = hashlib.sha256(seed.encode()).hexdigest()[:12]
    return f"cpp-cloud-{digest}"


def _instance_missing(exc: Exception) -> bool:
    text = str(exc)
    return "InvalidInstanceId.NotFound" in text or "InvalidInstance.NotFound" in text


def _next_launch_attempt(task: dict) -> int:
    cloud = dict(task.get("cloud") or {})
    previous = max(0, int(cloud.get("launch_attempt") or 0))
    return previous + 1 if cloud.get("instance_id") or cloud.get("released_at") else previous


def _retire_previous_cloud(task: dict, client) -> None:
    """重新派发前回收旧 CPP Worker；实例已不存在视为回收完成。"""
    bus = _bus()
    worker_id = str(task.get("worker_id") or "")
    job_id = str(task.get("job_id") or "")
    cloud = dict(task.get("cloud") or {})
    instance_id = str(cloud.get("instance_id") or "")
    if bus and worker_id:
        if job_id:
            bus.drop_job(worker_id, job_id)
            bus.push_signal(ControlSignal(
                signal="cancel", worker_id=worker_id, job_id=job_id,
                reason="server_replaced", detail="CPP 重新派发，更换云服务器",
            ))
        bus.push_signal(ControlSignal(
            signal="shutdown", worker_id=worker_id, job_id=job_id,
            reason="server_replaced", detail="CPP 重新派发，更换云服务器",
        ))
        bus.forget_worker(worker_id)
    if instance_id and not cloud.get("released_at"):
        try:
            client.delete_instance(instance_id, force=True)
        except Exception as exc:
            if not _instance_missing(exc):
                raise
    public_ip = str(cloud.get("public_ip") or "")
    if public_ip:
        delete_redis_firewall_for_ip(public_ip, AliyunConfig.from_env().redis_port)


def _deadline(value) -> float:
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        number = float(text)
        return number / 1000 if number > 10_000_000_000 else number
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _selected_ticket(event: dict, task: dict) -> dict:
    desired = str(task.get("ticket_name") or "").strip()
    matches = [
        dict(item)
        for item in event.get("tickets") or []
        if isinstance(item, dict) and str(item.get("name") or "").strip() == desired
    ]
    if len(matches) != 1:
        raise ValueError(f"CPP 官方票档中无法唯一匹配：{desired or '未填写票种'}")
    ticket = matches[0]
    if not str(ticket.get("ticket_id") or "").isdigit():
        raise ValueError("CPP 官方票档缺少有效票种 ID")
    ticket["event_name"] = str(event.get("name") or task.get("event_name") or "")
    return ticket


def _job(task: dict, account: dict, session_snapshot: dict, worker_id: str, ticket: dict) -> Job:
    available_buyers = {
        str(item.get("id") or "").strip(): dict(item)
        for item in account.get("buyers") or []
        if str(item.get("id") or "").strip()
    }
    requested_buyer_ids = [
        str(item).strip() for item in task.get("buyer_ids") or [] if str(item).strip()
    ]
    if requested_buyer_ids:
        if len(requested_buyer_ids) != len(set(requested_buyer_ids)):
            raise ValueError("CPP 申请中的购票人 ID 重复，请重新提交申请")
        buyers = [available_buyers[item] for item in requested_buyer_ids if item in available_buyers]
        if len(buyers) != len(requested_buyer_ids):
            raise ValueError("CPP 购票人与账号最新数据不一致，请刷新账号后重试")
    else:
        # 兼容 buyer_ids 迁移前的历史申请；新申请始终优先使用提交时保存的 ID。
        requested_names = [str(item).strip() for item in task.get("buyers") or [] if str(item).strip()]
        names = set(requested_names)
        buyers = [item for item in available_buyers.values() if str(item.get("name") or "") in names]
        if len(buyers) != len(names):
            raise ValueError("CPP 购票人与账号最新数据不一致，请刷新账号后重试")
    project_id = int(task.get("event_id") or 0)
    job_id = f"cpp-job-{int(time.time() * 1000)}-{hashlib.sha256(task['task_id'].encode()).hexdigest()[:6]}"
    return Job.build(
        job_id=job_id,
        worker_id=worker_id,
        program="cppticket",
        task_id=task["task_id"],
        project_id=project_id,
        project_name=str(task.get("event_name") or project_id),
        screen_id=0,
        sku_id=int(ticket["ticket_id"]),
        screen_name=str(task.get("session_name") or ""),
        sku_desc=str(task.get("ticket_name") or ""),
        count=int(task.get("quantity") or len(buyers) or 1),
        pay_money=int(task.get("expected_revenue_cents") or 0),
        unit_price=int(ticket.get("price") or 0),
        deadline=_deadline(ticket.get("sale_start") or task.get("sale_time")),
        account=session_snapshot,
        buyers=buyers,
        push_config={
            "push_actions": [],
            "cpp_sale_time": str(ticket.get("sale_start") or task.get("sale_time") or ""),
            "cpp_ticket": ticket,
        },
    )


def _validated_job(task: dict, account: dict, session_snapshot: dict, worker_id: str, ticket: dict) -> Job:
    """在创建或重启云服务器前，生成一次与 Worker 完全相同的 cppticket 配置。"""
    job = _job(task, account, session_snapshot, worker_id, ticket)
    cppticket_config(job)
    return job


def start_task(repository, runtime, task: dict, actor: str) -> dict:
    """只校验会话并持久化CPP创建队列；ECS由独立进程创建。"""
    if task.get("status") in {"success", "failed", "rejected", "terminated"}:
        raise ValueError("该 CPP 申请已结束，不能创建或重新派发云服务器")
    if task.get("status") in {
        "provision_queued", "provisioning", "worker_booting", "dispatching", "instance_starting",
    }:
        raise ValueError("CPP 云服务器已在创建、启动或派发中，请勿重复提交")
    # 会话读取只访问当前进程内存，不调用 ALLCPP/ECS；完整票档和配置校验在创建进程执行。
    runtime.account_snapshot(task["account_id"])
    if not account_for_task(repository, task):
        raise ValueError("CPP 登录账号不存在")
    launch_attempt = _next_launch_attempt(task)
    worker_id = _worker_id(task["task_id"], launch_attempt)
    # B 站卡片按当前 Worker 展示日志；CPP 重新派发同样从新进程的空日志开始。
    repository.clear_task_logs(task["task_id"])
    old_cloud = dict(task.get("cloud") or {})
    replace_before_provision = bool(
        old_cloud.get("instance_id") or task.get("worker_id")
    )
    queued_cloud = old_cloud if replace_before_provision else {}
    queued_cloud.update({
        "program": "cppticket",
        "provision_actor": str(actor),
        "provision_queued_at": time.time(),
        "provision_retry_count": 0,
        "replace_cloud_before_provision": replace_before_provision,
    })
    if replace_before_provision:
        queued_cloud["previous_worker_id"] = str(task.get("worker_id") or "")
        queued_cloud["previous_job_id"] = str(task.get("job_id") or "")
    queued_cloud[
        "next_launch_attempt" if replace_before_provision else "launch_attempt"
    ] = launch_attempt
    updated = repository.transition_task_execution(
        task["task_id"],
        expected_statuses={str(task.get("status") or "pending")},
        status="provision_queued",
        message="已进入 CPP 云服务器创建队列",
        worker_id=worker_id,
        job_id="",
        cloud=queued_cloud,
    )
    if not updated:
        raise ValueError("CPP 申请状态已变化，请刷新后重试")
    repository.audit(
        task["owner_admin_id"], actor, "task_provision_queued", "task", task["task_id"],
        "CPP 审批已受理并进入独立云创建队列",
    )
    return updated


def account_for_task(repository, task: dict) -> dict:
    return repository.account(task["account_id"])


def _wait_and_dispatch(repository, task: dict, session_snapshot: dict, account: dict, ticket: dict, worker_id: str, cloud: dict, timeout: float, actor: str) -> None:
    bus = _bus()
    def still_active() -> bool:
        current = repository.task(task["task_id"])
        return bool(
            current
            and str(current.get("worker_id") or "") == worker_id
            and current.get("status") in {
                "worker_booting", "instance_starting", "dispatching", "queued", "running",
            }
            and not (current.get("cloud") or {}).get("released_at")
        )

    try:
        if not still_active():
            return
        network = AliyunEcsClient().wait_instance_network(str(cloud.get("instance_id") or ""), timeout=min(timeout, 180))
        if not still_active():
            return
        public_ip = str(network.get("public_ip") or "")
        if public_ip:
            cloud.update(network)
            cloud["redis_firewall"] = allow_redis_from_ip(public_ip, AliyunConfig.from_env().redis_port)
            cloud["redis_firewall_allowed_at"] = time.time()
            repository.update_task_execution(
                task["task_id"], status="worker_booting", message="CPP Worker 正在连接",
                worker_id=worker_id, cloud=cloud,
            )
        deadline = time.time() + max(1, timeout)
        while time.time() <= deadline:
            if not still_active():
                return
            worker = worker_heartbeats(bus, [worker_id]).get(worker_id)
            if worker and worker.get("status") != "offline":
                job = _validated_job(task, account, session_snapshot, worker_id, ticket)
                repository.update_task_execution(
                    task["task_id"], status="dispatching", message="正在向 CPP Worker 派发 cppticket",
                    worker_id=worker_id, job_id=job.job_id, cloud=cloud,
                )
                bus.push_job(job)
                bus.publish({"type": "cpp_task_dispatched", "task_id": task["task_id"], "job_id": job.job_id, "worker_id": worker_id})
                repository.audit(task["owner_admin_id"], actor, "task_started", "task", task["task_id"], "CPP 云 Worker 已接管申请")
                return
            time.sleep(2)
        raise TimeoutError(f"CPP 云 Worker 在 {int(timeout)} 秒内未上线")
    except Exception as exc:
        if not still_active():
            return
        repository.update_task_execution(
            task["task_id"], status="dispatch_failed", message=str(exc), worker_id=worker_id, cloud=cloud,
        )
        repository.audit(task["owner_admin_id"], actor, "task_failed", "task", task["task_id"], str(exc))


def _wait_for_instance_stop(repository, task_id: str, instance_id: str, cloud: dict, client) -> None:
    try:
        state = client.wait_instance_status(instance_id, {"Stopped"}, timeout=180)
        current = repository.task(task_id)
        if not current or str((current.get("cloud") or {}).get("instance_id") or "") != instance_id:
            return
        instance_status = str(state.get("instance_status") or "")
        if instance_status.lower() != "stopped":
            cloud.update({"power_error": f"等待 ECS 停止超时，当前状态：{instance_status or '未知'}", "power_error_at": time.time()})
            repository.update_task_execution(
                task_id, status="instance_stop_failed", message=cloud["power_error"], cloud=cloud,
            )
            return
        previous_ip = str(cloud.get("public_ip") or "")
        if previous_ip:
            cloud["redis_firewall_delete"] = delete_redis_firewall_for_ip(previous_ip, client.config.redis_port)
        cloud.update({
            "instance_state": "stopped",
            "stopped_mode": state.get("stopped_mode") or "StopCharging",
            "stopped_at": time.time(),
            "stopped_public_ip": previous_ip,
        })
        for field in ("public_ip", "private_ip", "redis_firewall", "redis_firewall_allowed_at", "power_error", "power_error_at"):
            cloud.pop(field, None)
        repository.update_task_execution(
            task_id, status="instance_stopped", message="CPP 云实例已停止（节省停机）", job_id="", cloud=cloud,
        )
    except Exception as exc:
        cloud.update({"power_error": str(exc), "power_error_at": time.time()})
        repository.update_task_execution(
            task_id, status="instance_stop_failed", message=f"停止 CPP 云实例失败：{exc}", cloud=cloud,
        )


def stop_instance(repository, task: dict) -> dict:
    """按 B 站同款节省停机流程停止 CPP ECS，但保留服务器以便再次启动。"""
    cloud = dict(task.get("cloud") or {})
    instance_id = str(cloud.get("instance_id") or "")
    if not instance_id or cloud.get("released_at"):
        raise ValueError("该 CPP 申请没有可停止的云服务器")
    if task.get("status") == "instance_stopped":
        return task
    if task.get("status") in {"instance_stopping", "instance_starting"}:
        raise ValueError("CPP 云实例正在切换电源状态，请稍候")
    client = AliyunEcsClient()
    response = client.stop_instance(instance_id, economical=True, force=False)
    worker_id = str(task.get("worker_id") or "")
    job_id = str(task.get("job_id") or "")
    bus = _bus()
    if bus and worker_id:
        if job_id:
            bus.drop_job(worker_id, job_id)
            bus.push_signal(ControlSignal(
                signal="cancel", worker_id=worker_id, job_id=job_id,
                reason="manual_instance_stop", detail="管理员停止 CPP 云实例",
            ))
        bus.forget_worker(worker_id)
    cloud.update({
        "instance_state": "stopping", "stop_requested_at": time.time(),
        "stop_mode": "StopCharging", "stop_response": response,
    })
    updated = repository.update_task_execution(
        task["task_id"], status="instance_stopping", message="CPP 云实例正在停止",
        worker_id=worker_id, job_id="", cloud=cloud,
    )
    threading.Thread(
        target=_wait_for_instance_stop,
        args=(repository, task["task_id"], instance_id, cloud, client),
        name=f"cpp-stop-{task['task_id']}", daemon=True,
    ).start()
    return updated


def _resume_after_instance_start(
    repository, task: dict, session_snapshot: dict, account: dict, ticket: dict,
    worker_id: str, cloud: dict, client, actor: str,
) -> None:
    instance_id = str(cloud.get("instance_id") or "")
    try:
        state = client.wait_instance_status(instance_id, {"Running"}, timeout=180)
        if str(state.get("instance_status") or "").lower() != "running":
            raise TimeoutError(f"等待 ECS 启动超时，当前状态：{state.get('instance_status') or '未知'}")
        cloud.update(state)
        repository.update_task_execution(
            task["task_id"], status="worker_booting", message="CPP 云实例已启动，等待云 Worker",
            worker_id=worker_id, job_id="", cloud=cloud,
        )
        _wait_and_dispatch(
            repository, task, session_snapshot, account, ticket, worker_id, cloud,
            client.config.worker_boot_timeout, actor,
        )
    except Exception as exc:
        cloud.update({"power_error": str(exc), "power_error_at": time.time()})
        repository.update_task_execution(
            task["task_id"], status="dispatch_failed", message=f"启动 CPP 云实例失败：{exc}",
            worker_id=worker_id, job_id="", cloud=cloud,
        )


def start_instance(repository, runtime, task: dict, actor: str) -> dict:
    """启动已节省停机的 CPP ECS，Worker 上线后自动重新派发。"""
    if task.get("status") != "instance_stopped":
        raise ValueError("CPP 云实例尚未停止完成")
    cloud = dict(task.get("cloud") or {})
    instance_id = str(cloud.get("instance_id") or "")
    worker_id = str(task.get("worker_id") or "")
    if not instance_id or not worker_id or cloud.get("released_at"):
        raise ValueError("该 CPP 申请没有可启动的云服务器")
    session_snapshot = runtime.account_snapshot(task["account_id"])
    account = account_for_task(repository, task)
    event = runtime.event_info(str(task.get("event_id") or ""), {str(task["account_id"])})
    ticket = _selected_ticket(event, task)
    _validated_job(task, account, session_snapshot, worker_id, ticket)
    client = AliyunEcsClient()
    response = client.start_instance(instance_id)
    cloud.update({
        "instance_state": "starting", "start_requested_at": time.time(),
        "start_response": response,
    })
    updated = repository.update_task_execution(
        task["task_id"], status="instance_starting", message="CPP 云实例正在启动",
        worker_id=worker_id, job_id="", cloud=cloud,
    )
    threading.Thread(
        target=_resume_after_instance_start,
        args=(repository, task, session_snapshot, account, ticket, worker_id, cloud, client, actor),
        name=f"cpp-start-{task['task_id']}", daemon=True,
    ).start()
    return updated


def release_task(repository, task: dict, *, reason: str = "manual") -> dict:
    bus = _bus()
    worker_id = str(task.get("worker_id") or "")
    job_id = str(task.get("job_id") or "")
    cloud = dict(task.get("cloud") or {})
    instance_id = str(cloud.get("instance_id") or "")
    if bus and worker_id:
        if job_id:
            bus.drop_job(worker_id, job_id)
            bus.push_signal(ControlSignal(signal="cancel", worker_id=worker_id, job_id=job_id, reason=reason, detail="释放 CPP 抢票服务器"))
        bus.push_signal(ControlSignal(signal="shutdown", worker_id=worker_id, job_id=job_id, reason=reason, detail="释放 CPP 抢票服务器"))
        bus.forget_worker(worker_id)
    if instance_id:
        try:
            cloud["release_response"] = AliyunEcsClient().delete_instance(instance_id, force=True)
        except Exception as exc:
            if not _instance_missing(exc):
                raise
            cloud["release_response"] = {"already_missing": True}
    public_ip = str(cloud.get("public_ip") or "")
    if public_ip:
        cloud["redis_firewall_delete"] = delete_redis_firewall_for_ip(public_ip, AliyunConfig.from_env().redis_port)
    cloud.pop("release_error", None)
    cloud.pop("release_error_at", None)
    cloud.update({"released_at": time.time(), "release_reason": reason, "release_state": "released"})
    # 云服务器已经释放不等于订单不存在。成功任务在人工释放或成功后自动释放时，
    # 必须保留 success，避免审计、收益和下单时间图把真实成功订单过滤掉。
    succeeded = str(task.get("status") or "") == "success"
    return repository.update_task_execution(
        task["task_id"],
        status="success" if succeeded else "terminated",
        message="CPP 抢票成功，云服务器已释放" if succeeded else "CPP 抢票服务器已释放",
        worker_id=worker_id, job_id=job_id if reason == "job_success" else "", cloud=cloud,
    )


def _retryable_release_error(exc: Exception) -> bool:
    """只对 ECS 尚在初始化的可恢复状态重试，其他失败保留原始错误。"""
    return "IncorrectInstanceStatus" in str(exc)


def _mark_success_after_release(repository, task_id: str, result: AttemptResult) -> dict | None:
    current = repository.task(task_id)
    if not current:
        return None
    return repository.update_task_execution(
        task_id, status="success", message="CPP 抢票成功，云服务器已自动释放",
        worker_id=result.worker_id or str(current.get("worker_id") or ""),
        job_id=result.job_id or str(current.get("job_id") or ""),
        cloud=current.get("cloud") or {}, order_id=result.order_id or str(current.get("order_id") or ""),
    )


def _mark_success_release_pending(repository, task_id: str, result: AttemptResult, exc: Exception) -> dict | None:
    current = repository.task(task_id)
    if not current:
        return None
    cloud = dict(current.get("cloud") or {})
    attempts = int(cloud.get("release_attempts") or 0) + 1
    retry = _retryable_release_error(exc) and attempts < _SUCCESS_RELEASE_RETRY_ATTEMPTS
    cloud.update({
        "release_attempts": attempts,
        "release_state": "retrying" if retry else "failed",
        "release_error": str(exc),
        "release_error_at": time.time(),
    })
    message = "CPP 抢票成功，正在等待云服务器可释放" if retry else f"CPP 抢票成功，服务器释放失败：{exc}"
    return repository.update_task_execution(
        task_id, status="success", message=message,
        worker_id=result.worker_id or str(current.get("worker_id") or ""),
        job_id=result.job_id or str(current.get("job_id") or ""),
        cloud=cloud, order_id=result.order_id or str(current.get("order_id") or ""),
    )


def _schedule_success_release_retry(repository, task_id: str, result: AttemptResult) -> None:
    """CPP 专用的成功后释放重试；不读取或调度任何 Biliticket 状态。"""
    with _SUCCESS_RELEASE_RETRY_LOCK:
        if task_id in _SUCCESS_RELEASE_RETRY_TASK_IDS:
            return
        _SUCCESS_RELEASE_RETRY_TASK_IDS.add(task_id)

    def runner() -> None:
        try:
            for _ in range(_SUCCESS_RELEASE_RETRY_ATTEMPTS):
                time.sleep(_SUCCESS_RELEASE_RETRY_INTERVAL)
                current = repository.task(task_id)
                if not current or current.get("status") != "success":
                    return
                cloud = dict(current.get("cloud") or {})
                if cloud.get("released_at"):
                    _mark_success_after_release(repository, task_id, result)
                    return
                try:
                    release_task(repository, current, reason="job_success")
                except Exception as exc:
                    _mark_success_release_pending(repository, task_id, result, exc)
                    if _retryable_release_error(exc):
                        continue
                    return
                _mark_success_after_release(repository, task_id, result)
                return
        finally:
            with _SUCCESS_RELEASE_RETRY_LOCK:
                _SUCCESS_RELEASE_RETRY_TASK_IDS.discard(task_id)

    threading.Thread(
        target=runner, args=(), name=f"cpp-success-release-{task_id}", daemon=True,
    ).start()


def handle_worker_event(repository, event: dict) -> bool:
    task_id = str(event.get("task_id") or "")
    if not task_id.startswith("cpp-task-"):
        return False
    if event.get("type") == "job_started":
        repository.mark_task_job_started(
            task_id, str(event.get("job_id") or ""), str(event.get("worker_id") or ""),
        )
    elif event.get("type") == "worker_log":
        task = repository.task(task_id)
        if task:
            repository.append_task_logs(
                task_id, task["account_id"], event.get("lines") or [],
                event_uid=event.get("event_uid"), ts=event.get("ts"), line_ts=event.get("line_ts"),
            )
    return True


def reconcile_success_releases(repository) -> None:
    """云服务每轮最多同时释放三台 CPP 实例，失败状态写回原任务。"""
    def release(snapshot):
        task_id = snapshot["task_id"]
        try:
            current = repository.task(task_id)
            cloud = (current or {}).get("cloud") or {}
            if (not current or current["status"] != "success" or cloud.get("released_at")
                    or cloud.get("release_state") not in {"pending", "retrying"}
                    or cloud.get("release_reason") != "job_success"
                    or cloud.get("instance_id") != snapshot["cloud"]["instance_id"]
                    or current.get("job_id") != snapshot.get("job_id")):
                return
            try:
                release_task(repository, current, reason="job_success")
            except Exception as exc:
                result = AttemptResult(task_id=task_id, worker_id=current["worker_id"],
                                       job_id=current["job_id"], success=True,
                                       order_id=current.get("order_id") or "")
                _mark_success_release_pending(repository, task_id, result, exc)
        finally:
            with _SUCCESS_RELEASE_RETRY_LOCK:
                _SUCCESS_RELEASE_RETRY_TASK_IDS.discard(task_id)

    for task in repository.pending_success_releases():
        cloud = task["cloud"]
        if time.time() - float(cloud.get("release_error_at") or 0) < _SUCCESS_RELEASE_RETRY_INTERVAL:
            continue
        with _SUCCESS_RELEASE_RETRY_LOCK:
            if len(_SUCCESS_RELEASE_RETRY_TASK_IDS) >= 3:
                return
            if task["task_id"] in _SUCCESS_RELEASE_RETRY_TASK_IDS:
                continue
            _SUCCESS_RELEASE_RETRY_TASK_IDS.add(task["task_id"])
        threading.Thread(target=release, args=(task,), name="cpp-release", daemon=True).start()


def handle_result(repository, result: AttemptResult, *, defer_release: bool = False) -> bool:
    if not str(result.task_id or "").startswith("cpp-task-"):
        return False
    task = repository.task_by_job_id(result.job_id) or repository.task(result.task_id)
    updated = {}
    if task and defer_release:
        if ((task.get("job_id") and task["job_id"] != result.job_id)
                or (task.get("worker_id") and task["worker_id"] != result.worker_id)):
            # 旧 Worker 的迟到结果不能释放新实例。
            task = None
        elif task.get("status") == "success" and (not result.success or task.get("order_id")):
            return False
    if task:
        cloud = dict(task.get("cloud") or {})
        if (defer_release and result.success and cloud.get("instance_id")
                and not cloud.get("released_at") and not cloud.get("release_requested_at")):
            cloud.update(release_requested_at=time.time(), release_state="pending",
                         release_reason="job_success")
        updated = repository.update_task_execution(
            task["task_id"], status="success" if result.success else "failed",
            message=("CPP 抢票成功" if result.success else (result.detail or result.reason or "CPP 抢票失败")),
            worker_id=result.worker_id, job_id=result.job_id, cloud=cloud, order_id=result.order_id,
        )
    if not updated:
        if result.success:
            repository.record_archived_success(result.task_id, result.worker_id, result.order_id,
                                               result.order_created_at or result.ts)
        return True
    repository.audit(task["owner_admin_id"], "CPP Worker", "task_success" if result.success else "task_failed", "task", task["task_id"], result.order_id or result.detail or result.reason)
    if result.success and not defer_release:
        try:
            release_task(repository, repository.task(task["task_id"]), reason="job_success")
            _mark_success_after_release(repository, task["task_id"], result)
        except Exception as exc:
            _mark_success_release_pending(repository, task["task_id"], result, exc)
            if _retryable_release_error(exc):
                _schedule_success_release_retry(repository, task["task_id"], result)
    return True
