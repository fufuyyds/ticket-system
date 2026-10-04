"""Bilibili 活动场次与票档的纯规则。

HTTP 请求与鉴权留在各 route adapter；本 module 只把平台原始数据转换为
公开端和管理端共同消费的活动视图。
"""
from __future__ import annotations

SALE_STATUS_MAP = {
    1: "未开售",
    2: "售卖中",
    3: "已停售",
    4: "已售罄",
    5: "不可售",
    6: "库存紧张",
    8: "暂时售罄",
    9: "无购买资格",
}
# 已售罄/暂时售罄仍可能出现回流票，允许先创建持续抢票申请。
# 已停售、不可售、无购买资格仍保持不可选。
RETURN_FLOW_SALE_FLAGS = {4, 8}
SELECTABLE_SALE_FLAGS = {1, 2, 6, *RETURN_FLOW_SALE_FLAGS}
BLOCKING_LIMIT_HINTS = (
    "无法购买",
    "无购买资格",
    "获取不到身份",
    "暂时无法购买",
    "不可购买",
)


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return default


def ticket_status_text(item: dict) -> str:
    stock = item.get("stock_text") or item.get("stock") or ""
    if stock:
        return str(stock)
    return SALE_STATUS_MAP.get(sale_flag_number(item), "状态未知")


def sale_flag_number(item: dict) -> int:
    flag = item.get("sale_flag_number")
    if flag is None and isinstance(item.get("sale_flag"), dict):
        flag = item["sale_flag"].get("number")
    if flag is None:
        flag = item.get("sale_flag")
    return _safe_int(flag, 0)


def ticket_max_per_order(sku: dict) -> int:
    static_limit = (
        sku.get("static_limit")
        if isinstance(sku.get("static_limit"), dict)
        else {}
    )
    for value in (
        static_limit.get("num"),
        sku.get("limit"),
        sku.get("buy_limit"),
        sku.get("sale_limit"),
        sku.get("max_limit"),
        sku.get("num"),
    ):
        limit = _safe_int(value, 0)
        if limit > 0:
            return limit
    return 1


def ticket_limit_reason(item: dict) -> str:
    toast = str(item.get("limit_buy_toast") or "").strip()
    if toast and any(hint in toast for hint in BLOCKING_LIMIT_HINTS):
        return toast
    return ""


def ticket_selectable(item: dict) -> bool:
    return (
        sale_flag_number(item) in SELECTABLE_SALE_FLAGS
        and not ticket_limit_reason(item)
    )


def build_event_view(
    project_id: int | str,
    info: dict,
    sale_date: str = "",
) -> dict:
    """把 Bilibili 原始项目数据转换为稳定的场次/票档视图。"""
    selected_sale_date = str(
        sale_date or info.get("_selected_sale_date") or ""
    )
    screens = []
    for screen in info.get("screen_list", []) or []:
        screen_status = ticket_status_text(screen)
        screen_selectable = ticket_selectable(screen)
        screen_reason = ticket_limit_reason(screen)
        skus = []
        for sku in screen.get("ticket_list", []) or []:
            sku_status = ticket_status_text(sku)
            sku_selectable = ticket_selectable(sku) and screen_selectable
            sku_reason = ticket_limit_reason(sku) or screen_reason
            skus.append({
                "sku_id": sku.get("id", 0),
                "desc": sku.get("desc", ""),
                "price": sku.get("price", 0),
                "stock": sku_status,
                "sale_status": sku_status,
                "sale_flag_number": sale_flag_number(sku),
                "clickable": sku.get("clickable", False),
                "selectable": sku_selectable,
                "reason": "" if sku_selectable else (
                    sku_reason or f"当前{sku_status}"
                ),
                "max_per_order": ticket_max_per_order(sku),
                "limit_buy_toast": sku.get("limit_buy_toast", ""),
                "sale_start": (
                    sku.get("sale_start") or screen.get("sale_start", "")
                ),
                "sale_end": sku.get("sale_end") or screen.get("sale_end", ""),
                "sale_date": selected_sale_date,
            })
        screens.append({
            "screen_id": screen.get("id", 0),
            "name": screen.get("name", ""),
            "sale_status": screen_status,
            "sale_flag_number": sale_flag_number(screen),
            "selectable": screen_selectable,
            "reason": "" if screen_selectable else (
                screen_reason or f"当前{screen_status}"
            ),
            "sale_start": screen.get("sale_start", ""),
            "sale_end": screen.get("sale_end", ""),
            "sale_date": selected_sale_date,
            "skus": skus,
        })
    return {
        "project_id": project_id,
        "name": info.get("name", ""),
        "venue_name": info.get("venue_name", ""),
        "city_name": info.get("city_name", ""),
        "hot_project": info.get("hotProject", False),
        "id_bind": info.get("id_bind", 1),
        "project_type": info.get("project_type", 1),
        "sales_dates": info.get("sales_dates") or [],
        "sale_date": selected_sale_date,
        "screens": screens,
    }
