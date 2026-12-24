"""三个订单页共用的卖家订单预览。只缓存筛选所需字段，不缓存权限、回执或操作凭证。"""
from asyncio import sleep
import logging
import re
import time
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException

from .xianyu_broadcast import _parse_order

_PREVIEW_TTL = 60
_FULL_PREVIEW_TTL = 300
_MAX_PREVIEW_PAGES = 100
_MAX_INCREMENTAL_PAGES = 4
_MAX_ORDER_RECHECKS = 8
_ORDER_ID = re.compile(r"[0-9]{12,24}")
_CHANGING_STATUSES = {"pending_payment", "processing", "pending_ship", "shipped", "refunding", "unknown"}
log = logging.getLogger(__name__)


def _quantity(value):
    text = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,9}", text):
        return None
    return int(text) or None


def _parse_shipping_order(item):
    order = _parse_order(item)
    if order:
        order["purchase_quantity"] = _quantity((item.get("priceVO") or {}).get("buyNum"))
    return order


def _has_close_action(item, order_id):
    for button in (item.get("rightVO") or {}).get("btnList") or []:
        if not isinstance(button, dict) or str(button.get("buttonDisable")).lower() != "false":
            continue
        action = (button.get("clickEvent") or {}).get("data") or {}
        params = action.get("params") or {}
        if (action.get("code") == "CLOSE_ORDER" and str(params.get("orderId")) == order_id
                and str(params.get("isSeller")).lower() == "true"):
            return True
    return False


def _buyer_refund_id(item, order_id):
    for button in (item.get("rightVO") or {}).get("btnList") or []:
        if (not isinstance(button, dict) or button.get("tradeAction") != "DEAL_REFUND"
                or str(button.get("buttonDisable")).lower() != "false"):
            continue
        action = button.get("clickEvent") or {}
        url = (action.get("data") or {}).get("url")
        if action.get("type") != "openPage" or not isinstance(url, str):
            continue
        try:
            target = urlsplit(url)
            params = parse_qs(target.query, max_num_fields=20)
        except ValueError:
            continue
        if (target.scheme != "https" or target.netloc != "h5.m.goofish.com"
                or target.path != "/wow/moyu/moyu-project/idle-reverse/pages/refundDetail"
                or params.get("orderId") != [order_id]):
            continue
        refund_ids = params.get("refundId") or []
        if len(refund_ids) == 1 and _ORDER_ID.fullmatch(refund_ids[0]):
            return refund_ids[0]
    return ""


def _parse_refund_order(item):
    order = _parse_order(item)
    if not order:
        return None
    _add_refund_fields(order, item)
    return order


def _add_refund_fields(order, item):
    from . import xianyu as xy

    common = item["commonData"]
    total = str((item.get("priceVO") or {}).get("totalPrice") or "").strip()
    order["amount_cents"] = xy._yuan_to_cents(total) if re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", total) else 0
    paid_order = (common.get("paySuccessTime") and order["amount_cents"] > 0
                  and order["buyer"].isdigit() and order["buyer"] != "0" and order["item_id"].isdigit())
    order_id = order["order_id"]
    order["can_close"] = bool(paid_order and order["status"] == "pending_ship" and _has_close_action(item, order_id))
    order["buyer_refund_id"] = _buyer_refund_id(item, order_id) if paid_order and order["status"] == "refunding" else ""


def _review_order(item):
    order = _parse_order(item)
    if not order:
        return None
    return _review_row(order, item.get("commonData") or {})


def _review_row(order, common):
    status = order["status"]
    if status == "unknown" and common.get("orderStatus") in {"已收货", "买家已确认收货"}:
        status = "completed"
    if status != "completed":
        return None
    # 参考仓库 order_service.py 使用 4 表示已评价；rate_service.py 使用 5 查询待评价。
    state = str(common.get("sellerRateStatusText") or common.get("sellerRateStatus") or "").strip()
    state = {"4": "已评价", "5": "待评价"}.get(state, state)
    return {
        "order_id": order["order_id"], "item_id": order["item_id"],
        "title": order["title"], "spec": order["spec"], "nickname": order["nickname"],
        "status": status, "finished_at": str(common.get("finishTime") or ""),
        "review_status": state if state in {"待评价", "已评价"} else "评价状态待核对",
    }


def _parse_preview_order(item):
    order = _parse_shipping_order(item)
    if order:
        _add_refund_fields(order, item)
        order["review"] = _review_row(order, item["commonData"])
    return order


def mark_order_preview_dirty(cache, order_id):
    # 下次同步实查本次操作过的订单，同时保留增量同步所需的旧列表。
    cache.preview_dirty.add(order_id)


def _needs_status_check(order):
    review = order.get("review")
    return (order.get("status") in _CHANGING_STATUSES
            or bool(review and review["review_status"] != "已评价"))


async def _read_preview_page(client, query):
    """只重试预览读请求，不重放提交操作或提交前的核验。"""
    from . import xianyu as xy

    for delay in (2, 5):
        try:
            return await xy._merchant_mtop_request(client, query)
        except xy.XianyuMerchantSystemError:
            log.info("闲鱼订单预览 COMMON_SYSTEM_ERROR，第 %d 页，每页 %d 笔，%d 秒后重试",
                     query["pageNumber"], query["rowsPerPage"], delay)
            await sleep(delay)
    return await xy._merchant_mtop_request(client, query)


async def _finish_full_sync(client, latest, total, page, page_size):
    """复查请求更多时，接着已读页面翻页完成全量同步。"""
    from . import xianyu as xy

    feed = await xy._fetch_merchant_orders(
        client, "all", max_pages=_MAX_PREVIEW_PAGES - page, start_page=page + 1,
        page_size=page_size, parse_order=_parse_preview_order, request_page=_read_preview_page,
    )
    rest = feed["orders"]
    if (feed["truncated"] or feed["total_count"] != total or len(latest) + len(rest) != total
            or any(row["order_id"] in latest for row in rest)):
        return None
    return list(latest.values()) + rest, True, (total + page_size - 1) // page_size


async def _sync_incremental(client, previous, dirty, page_size):
    """返回订单及是否读完整列表。分页或单笔响应不可靠时交给全量路径。"""
    from . import xianyu as xy

    previous_ids = [row["order_id"] for row in previous]
    known = set(previous_ids)
    latest = {}
    total = full_pages = 0
    for page in range(1, _MAX_INCREMENTAL_PAGES + 1):
        feed = await xy._fetch_merchant_orders(
            client, "all", max_pages=1, start_page=page, page_size=page_size,
            parse_order=_parse_preview_order, request_page=_read_preview_page,
        )
        if page == 1:
            total = feed["total_count"]
            if total < len(previous):
                return None
            full_pages = (total + page_size - 1) // page_size
        orders = feed["orders"]
        count = len(latest) + len(orders)
        if (total != feed["total_count"]
                or len(orders) != min(page_size, total - len(latest))
                or feed["truncated"] != (count < total)
                or any(row["order_id"] in latest for row in orders)):
            return None
        latest.update((row["order_id"], row) for row in orders)
        if len(latest) != count:
            return None
        if count == total:
            return list(latest.values()), True, page
        added = total - len(previous)
        if count > added:
            # 新订单应在最前，且重叠的一段订单号与旧快照顺序一致。
            # 总数相同但分页被重排、跳页或缺页时，也不能沿用历史尾部。
            latest_ids = list(latest)
            if (known.intersection(latest_ids[:added])
                    or latest_ids[added:] != previous_ids[:count - added]):
                return None
            break
        if page + 1 >= full_pages:
            return await _finish_full_sync(client, latest, total, page, page_size)
    else:
        return await _finish_full_sync(client, latest, total, page, page_size)

    if dirty - known - latest.keys():
        return None
    to_check = [
        row["order_id"] for row in previous if row["order_id"] not in latest
        and (row["order_id"] in dirty or _needs_status_check(row))
    ]
    if len(to_check) > _MAX_ORDER_RECHECKS or page + len(to_check) >= full_pages:
        return await _finish_full_sync(client, latest, total, page, page_size)
    for order_id in to_check:
        feed = await xy._fetch_merchant_orders(
            client, "all", max_pages=1, order_id=order_id,
            parse_order=_parse_preview_order, request_page=_read_preview_page,
        )
        orders = feed["orders"]
        if feed["truncated"] or len(orders) != 1 or orders[0]["order_id"] != order_id:
            return None
        latest[order_id] = orders[0]
    # 复查旧订单只替换状态，列表顺序仍按闲鱼的最新页和原顺序拼接。
    new_ids = list(latest)[:added]
    return [latest[order_id] for order_id in new_ids] + [
        latest.get(row["order_id"], row) for row in previous
    ], False, page + len(to_check)


async def preview_orders(client, cache, *, force=False, allow_partial=False):
    """同一卖家会话共享预览，提交操作仍实时核对订单。"""
    from . import xianyu as xy

    started = time.monotonic()
    previous = cache.preview
    if (not force and previous is not None and not cache.preview_dirty
            and started - cache.preview_at < _PREVIEW_TTL
            and started - cache.preview_full_at < _FULL_PREVIEW_TTL):
        return previous, False
    # 同步失败或取得的名单不完整时，不继续使用上次的预览。
    cache.preview = None
    result = feed = None
    page_size = 100
    try:
        if previous and started - cache.preview_full_at < _FULL_PREVIEW_TTL:
            result = await _sync_incremental(client, previous, cache.preview_dirty, cache.preview_page_size)
        if result is None:
            feed = await xy._fetch_merchant_orders(
                client, "all", max_pages=_MAX_PREVIEW_PAGES, page_size=page_size,
                parse_order=_parse_preview_order, request_page=_read_preview_page,
            )
    except xy.XianyuMerchantSystemError:
        log.warning("闲鱼订单预览重试后仍返回 COMMON_SYSTEM_ERROR，改用每页 %d 笔全量同步",
                    xy._MERCHANT_ORDER_PAGE_SIZE)
    if result is not None:
        orders, complete, requests = result
        if not complete:
            log.info("闲鱼订单增量同步：%d 笔，请求 %d 次，耗时 %.2f 秒",
                     len(orders), requests, time.monotonic() - started)
    else:
        if feed is None or (not feed["truncated"] and feed["total_count"] > len(feed["orders"])):
            # 重试耗尽或分页边界不一致时，从第一页重新读取一次，不混用两种分页结果。
            page_size = xy._MERCHANT_ORDER_PAGE_SIZE
            feed = await xy._fetch_merchant_orders(
                client, "all", max_pages=_MAX_PREVIEW_PAGES, parse_order=_parse_preview_order,
            )
        if feed["truncated"] or feed["total_count"] > len(feed["orders"]):
            if allow_partial:
                return feed["orders"], True
            raise HTTPException(409, "闲鱼订单列表不完整，请稍后刷新")
        orders = feed["orders"]
        cache.preview_page_size = page_size
        complete = True
    cache.preview = orders
    cache.preview_at = time.monotonic()
    if complete:
        cache.preview_full_at = cache.preview_at
        log.info("闲鱼订单全量同步：%d 笔，耗时 %.2f 秒", len(orders), time.monotonic() - started)
    cache.preview_dirty.clear()
    return orders, False
