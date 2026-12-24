"""按完整购买人和票务识别同一抢票需求，不包含抢票账号或闲鱼订单号。"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata


def booking_demand_key(task: dict, buyers: list[dict] | None = None, *, business: str = "bilibili") -> str:
    body = task.get("assign_body") or {}

    def value(*names):
        for name in names:
            for source in (task, body):
                item = source.get(name)
                if item is not None and str(item).strip():
                    return str(item).strip()
        return ""

    people = buyers if buyers is not None else task.get("buyer_snapshot") or []
    identities = []
    for buyer in people:
        if not isinstance(buyer, dict):
            return ""
        identity = unicodedata.normalize("NFKC", str(buyer.get("personal_id") or ""))
        identity = re.sub(r"\s+", "", identity).upper()
        # 证件缺失或已经脱敏时不能仅凭姓名猜测是同一个人。
        if not re.fullmatch(r"[A-Z0-9-]{5,32}", identity):
            return ""
        identities.append(identity)
    try:
        count = int(value("ticket_count", "count", "quantity") or len(identities))
    except (TypeError, ValueError):
        return ""
    if not identities or len(identities) != count or len(set(identities)) != count:
        return ""
    if business == "cpp":
        target = [value("event_id") or value("event_name"), value("session_name"), value("ticket_name")]
    else:
        target = [value("project_id"), value("screen_id"), value("sku_id")]
        if any(item in {"", "0"} for item in target):
            return ""
    if not all(target):
        return ""
    from .config import _parse_time

    try:
        raw_deadline = value("deadline", "sale_time")
        deadline = round(float(raw_deadline) if re.fullmatch(r"\d+(?:\.\d+)?", raw_deadline) else _parse_time(raw_deadline))
    except (TypeError, ValueError, OverflowError):
        return ""
    if deadline <= 0 or value("owner_admin_id") in {"", "0"}:
        return ""
    canonical = [business, value("owner_admin_id"), target, deadline, count, sorted(identities)]
    encoded = json.dumps(canonical, ensure_ascii=False, separators=(",", ":")).encode()
    return "demand:v1:" + hashlib.sha256(encoded).hexdigest()
