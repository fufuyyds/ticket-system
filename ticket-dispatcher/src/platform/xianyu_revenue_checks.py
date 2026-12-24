"""收益订单的历史出票数量核对与人工复核。"""
from collections import defaultdict
import hashlib
import json
import re
import time

from fastapi import APIRouter, HTTPException, Request

router = APIRouter()
ORDER_ID = re.compile(r"[0-9]{12,24}")
COMICUP_NUMBER = re.compile(r"(?<![a-z0-9])(?:comicup|cp)\s*([0-9]{1,3})(?![0-9])", re.I)


def _positive_int(value):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _campaign_key(row):
    project_id = _positive_int(row.get("project_id"))
    if project_id:
        return f"project:{project_id}"
    title = row.get("project_name") or row.get("attempt_task_id") or row.get("task_id") or "未命名抢票活动"
    return "task:" + str(title).strip().lower()


def _success_rows(user, business):
    from . import xianyu as xy

    if business == "cpp":
        from ..cpp_business.router import repository

        for task in repository.audit_tasks(xy._visible_owner_ids_for(user)):
            if task.get("status") == "success" or task.get("success_at"):
                yield {
                    **task, "project_id": task.get("event_id"), "project_name": task.get("event_name"),
                    "job_id": task.get("task_id"), "ticket_count": task.get("quantity"),
                }
        return
    yield from (row for row in xy._revenue_success_rows_for_user(user) if row.get("result_success"))


def _groups(user, business):
    from . import xianyu as xy

    groups = {}
    for row in _success_rows(user, business):
        owner = _positive_int(row.get("owner_admin_id"))
        if not owner or not xy._can_access_owner(user, owner):
            continue
        order = str(row.get("xianyu_order_id") or "").strip()
        ticket = str(row.get("order_id") or "").strip()
        job = str(row.get("job_id") or "")
        row_key = order or f"missing:{ticket or job}"
        key = (_campaign_key(row), owner, row_key)
        group = groups.setdefault(key, {"order_id": order, "tickets": {}, "tasks": set(), "titles": set()})
        group["titles"].add(str(row.get("project_name") or ""))
        secured = {str(value) for value in (row.get("buyers_secured") or []) if value}
        quantity = len(secured) or _positive_int(row.get("ticket_count"))
        ticket_key = ticket or "job:" + job
        group["tickets"][ticket_key] = max(group["tickets"].get(ticket_key, 0), quantity)
        task_id = str(row.get("application_task_id") or row.get("task_id") or job)
        if task_id:
            group["tasks"].add(task_id)
    return groups


def _checks(user, repository, business):
    groups = _groups(user, business)
    if not groups:
        return []
    with repository._lock, repository._connect() as db:
        evidence = {(row["owner_admin_id"], row["order_id"]): dict(row) for row in db.execute(
            "SELECT * FROM xianyu_revenue_order_evidence"
        )}
        reviews = {(row["campaign_key"], row["owner_admin_id"], row["row_key"]): dict(row) for row in db.execute(
            "SELECT * FROM xianyu_revenue_order_reviews WHERE business=?", (business,)
        )}
        links = defaultdict(list)
        for row in db.execute("SELECT * FROM xianyu_application_order_links WHERE business=?", (business,)):
            links[(row["owner_admin_id"], row["primary_order_id"])].append(dict(row))
    order_scopes = defaultdict(set)
    ticket_scopes = defaultdict(set)
    for key, group in groups.items():
        order_id = group["order_id"]
        if ORDER_ID.fullmatch(order_id):
            order_scopes[order_id].add(key)
        for ticket in group["tickets"]:
            ticket_scopes[ticket].add(key)
        for link in links.get((key[1], order_id), []):
            if link["task_id"] in group["tasks"]:
                order_scopes[link["order_id"]].add(key)

    checks = []
    for key, group in groups.items():
        campaign, owner, row_key = key
        order_id = group["order_id"]
        tickets = group["tickets"]
        related = {
            link["order_id"]: link for link in links.get((owner, order_id), [])
            if link["task_id"] in group["tasks"]
        }
        related.pop(order_id, None)
        paid = evidence.get((owner, order_id), {})
        quantity = paid.get("purchase_quantity")
        if quantity is not None:
            quantity += sum(_positive_int(link["quantity"]) for link in related.values())
        secured = sum(tickets.values())
        reasons = []
        if not order_id:
            reasons.append("缺少闲鱼订单号")
        elif not ORDER_ID.fullmatch(order_id):
            reasons.append("闲鱼订单号格式有误")
        else:
            if paid.get("issue"):
                reasons.append(paid["issue"])
            if any(len(order_scopes[oid]) > 1 for oid in [order_id, *related]):
                reasons.append("同一闲鱼订单关联多个活动或代理")
            campaign_numbers = {number for title in group["titles"] for number in COMICUP_NUMBER.findall(title)}
            product_numbers = set(COMICUP_NUMBER.findall(paid.get("item_title") or ""))
            if campaign_numbers and product_numbers and campaign_numbers.isdisjoint(product_numbers):
                reasons.append("闲鱼商品标注的 CP 届数与活动不符")
        if any(len(ticket_scopes[ticket]) > 1 for ticket in tickets):
            reasons.append("同一票务订单关联多份闲鱼订单记录")
        if quantity is not None and secured > quantity:
            reasons.append(f"多抢 {secured - quantity} 张")
        fingerprint = hashlib.sha256(json.dumps([
            sorted(tickets.items()), sorted((oid, link["quantity"]) for oid, link in related.items()),
        ], ensure_ascii=False).encode()).hexdigest()
        review = reviews.get(key)
        reviewed = bool(review and review["fingerprint"] == fingerprint)
        automatic_status = "abnormal" if reasons else (
            "pending" if quantity is None or any(not count for count in tickets.values()) else "normal"
        )
        checks.append({
            "campaign_key": campaign, "owner_admin_id": owner, "row_key": row_key,
            "status": "normal" if reviewed else automatic_status,
            "automatic_status": automatic_status, "reasons": reasons, "secured_quantity": secured,
            "purchase_quantity": quantity, "fingerprint": fingerprint, "reviewed": reviewed,
        })
    return checks


def _business(value):
    if value not in ("bilibili", "cpp"):
        raise HTTPException(400, "票务业务类型不正确")
    return value


@router.get("/orders/revenue-checks")
def revenue_checks(request: Request, business: str = "bilibili"):
    from . import xianyu as xy

    user = xy._request_admin(request)
    return {"checks": _checks(user, xy._repository_for(user), _business(business))}


@router.post("/orders/revenue-review")
def review_revenue_order(body: dict, request: Request):
    from . import xianyu as xy

    user = xy._request_admin(request)
    business = _business(body.get("business", "bilibili"))
    owner = _positive_int(body.get("owner_admin_id"))
    if not owner or not xy._can_manage_owner(user, owner):
        raise HTTPException(403, "只能复核本人名下的订单")
    campaign = str(body.get("campaign_key") or "")
    row_key = str(body.get("row_key") or "")
    normal = body.get("normal")
    if not isinstance(normal, bool):
        raise HTTPException(400, "请选择有效的复核结果")
    repository = xy._repository_for(user)
    check = next((item for item in _checks(user, repository, business) if (
        item["campaign_key"], item["owner_admin_id"], item["row_key"]
    ) == (campaign, owner, row_key)), None)
    if check is None:
        raise HTTPException(404, "当前范围内的成功订单不存在")
    if str(body.get("fingerprint") or "") != check["fingerprint"]:
        raise HTTPException(409, "出票记录已变化，请刷新后重新复核")
    with repository._lock, repository._connect() as db:
        if normal:
            db.execute(
                "INSERT INTO xianyu_revenue_order_reviews VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(business,campaign_key,owner_admin_id,row_key) DO UPDATE SET "
                "fingerprint=excluded.fingerprint,reviewed_by=excluded.reviewed_by,reviewed_at=excluded.reviewed_at",
                (business, campaign, owner, row_key, check["fingerprint"], int(user["id"]), int(time.time())),
            )
        else:
            db.execute(
                "DELETE FROM xianyu_revenue_order_reviews WHERE business=? AND campaign_key=? AND owner_admin_id=? AND row_key=?",
                (business, campaign, owner, row_key),
            )
    return {"status": "saved", "check": {
        **check, "reviewed": normal,
        "status": "normal" if normal else check["automatic_status"],
    }}
