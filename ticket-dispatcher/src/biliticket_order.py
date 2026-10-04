"""Biliticket 成功兜底：用账号的票务订单列表核对当前任务。

这个模块只走 Bilibili 的直接 HTTP 订单接口，不导入 BHYG 的运行核心。
终端成功文案仍是主通道；这里仅在开票后用于防止黑盒文案变化或日志丢失。
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Optional

from .config import load_account
from .platform.order_list import fetch_order_list


VALID_ORDER_STATUSES = {1, 2}  # 待支付、已完成
CANCELLED_ORDER_STATUS = 4


def _as_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _created_at(order: dict) -> float:
    for key in ("create_at", "ctime_micro"):
        value = _as_int(order.get(key))
        if value:
            # 部分接口虽名为 micro，实际仍返回秒；同时兼容毫秒/微秒。
            while value > 10_000_000_000:
                value //= 1000
            return float(value)
    text = str(order.get("ctime") or "").strip()
    if text:
        try:
            return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").timestamp()
        except ValueError:
            pass
    return 0.0


def match_biliticket_order(
    orders: list[dict],
    attempt: dict,
    *,
    include_cancelled: bool = False,
) -> Optional[dict]:
    """返回与当前任务严格匹配的新订单。

    正常轮询只认待支付/已完成。若黑盒已明确返回成功，后台补单时也可
    接受已取消订单：订单号仍是真实的创建证据，当前状态由审计页另行实时展示。
    """
    project_id = _as_int(attempt.get("project_id"))
    screen_id = _as_int(attempt.get("screen_id"))
    sku_id = _as_int(attempt.get("sku_id"))
    if not all((project_id, screen_id, sku_id)):
        return None

    created_at = float(attempt.get("created_at") or 0)
    deadline = float(attempt.get("deadline") or 0)
    # 容许黑盒/平台时钟有少量误差，但绝不把任务创建前的历史订单算作本次成功。
    cutoff = max(created_at - 30, deadline - 30)

    allowed_statuses = set(VALID_ORDER_STATUSES)
    if include_cancelled:
        allowed_statuses.add(CANCELLED_ORDER_STATUS)
    result_ts = float(attempt.get("result_ts") or 0)

    for order in orders:
        order_status = _as_int(order.get("status"))
        if order_status not in allowed_statuses:
            continue
        status_text = str(order.get("sub_status_name") or "")
        if (
            not include_cancelled
            and any(word in status_text for word in ("取消", "关闭", "退款"))
        ):
            continue
        if _as_int(order.get("item_id")) != project_id:
            continue
        order_created_at = _created_at(order)
        if order_created_at < cutoff:
            continue
        if result_ts and order_created_at > result_ts + 30:
            continue

        matching_skus = [
            sku for sku in (order.get("order_sku") or [])
            if isinstance(sku, dict)
            and _as_int(sku.get("item_id")) == project_id
            and _as_int(sku.get("screen_id")) == screen_id
            and _as_int(sku.get("sku_id")) == sku_id
        ]
        if not matching_skus:
            continue
        order_id = str(order.get("order_id") or "").strip()
        if order_id:
            return {
                "order_id": order_id,
                "created_at": order_created_at,
                "status": order_status,
                "refund_status": _as_int(order.get("refund_status")) or 0,
                "status_text": str(
                    order.get("sub_status_name")
                    or order.get("status_name")
                    or ""
                ),
                "ctime": str(order.get("ctime") or ""),
            }
    return None


def verify_biliticket_order(
    attempt: dict,
    include_cancelled: bool = False,
) -> Optional[dict]:
    """查询一次账号最近订单并严格匹配。供 Collector 的后台线程调用。"""
    account_id = str(attempt.get("account_id") or "")
    account = load_account(account_id)
    if account is None:
        raise LookupError(f"Biliticket 订单核对找不到账号 {account_id}")

    response = asyncio.run(fetch_order_list(account, page=0, page_size=20))
    if response.get("code") not in (0, None):
        raise RuntimeError(
            f"Biliticket 订单列表查询失败: {response.get('message') or response.get('code')}"
        )
    data = response.get("data")
    orders = data.get("list") if isinstance(data, dict) else None
    if not isinstance(orders, list):
        raise RuntimeError("Biliticket 订单列表返回格式异常")
    return match_biliticket_order(
        orders,
        attempt,
        include_cancelled=include_cancelled,
    )
