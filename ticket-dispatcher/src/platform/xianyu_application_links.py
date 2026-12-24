"""一份抢票申请的多个闲鱼订单关联，以申请及原订单号共同定位。"""
from collections import defaultdict
import time

from fastapi import HTTPException


def read_links(repository, business=None):
    with repository._connect() as db:
        query = "SELECT * FROM xianyu_application_order_links"
        rows = db.execute(query + " WHERE business=?", (business,)) if business else db.execute(query)
        return [dict(row) for row in rows]


def group_links(links):
    groups = defaultdict(list)
    for row in links:
        key = (row["business"], row["task_id"], row["owner_admin_id"], row["primary_order_id"])
        groups[key].append(row)
    return groups


def suggest_links(candidates, orders, missing_orders):
    """同代理内按闲鱼买家和可用张数找候选，买家标识只用于服务端比对。"""
    by_buyer = defaultdict(list)
    available_by_task = {}
    for candidate in candidates:
        owner = candidate["owner_admin_id"]
        primary = orders.get((owner, candidate["order_id"]))
        candidate["order_verified"] = bool(primary)
        if primary:
            buyer, quantity = primary
            available = candidate["quantity"] - candidate["linked_quantity"] - quantity
            task_key = f'{candidate["business"]}:{candidate["task_id"]}'
            available_by_task[(owner, task_key)] = available
            by_buyer[(owner, buyer)].append((task_key, available))

    suggestions = {}
    unique = defaultdict(list)
    for missing in missing_orders:
        owner, order_id = missing["owner_admin_id"], missing["order_id"]
        current = orders.get((owner, order_id))
        if current:
            buyer, quantity = current
            order_key = f"{owner}:{order_id}"
            matches = [task_key for task_key, available in by_buyer.get((owner, buyer), ()) if available >= quantity]
            suggestions[order_key] = matches
            if len(matches) == 1:
                unique[(owner, matches[0])].append((order_key, quantity))

    # 多笔缺失单各自满足条件时，还要检查它们是否会争用同一份申请的剩余张数。
    recommended = {
        order_key: task_key
        for (owner, task_key), rows in unique.items()
        if sum(quantity for _, quantity in rows) <= available_by_task[(owner, task_key)]
        for order_key, _ in rows
    }
    return suggestions, recommended


def save_link(repository, *, business, task_id, owner, primary, order, capacity, actor):
    primary_id, order_id = primary["order_id"], order["order_id"]
    primary_quantity, quantity = primary["purchase_quantity"], order["purchase_quantity"]
    with repository._connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT * FROM xianyu_application_order_links WHERE order_id=?", (order_id,)).fetchone()
        if existing:
            if (existing["business"], existing["task_id"], existing["owner_admin_id"], existing["primary_order_id"]) == (
                business, task_id, owner, primary_id
            ):
                return False
            raise HTTPException(409, "该订单已补关联到另一份申请")
        if db.execute(
            "SELECT 1 FROM xianyu_application_order_links WHERE order_id=? OR primary_order_id=? LIMIT 1",
            (primary_id, order_id),
        ).fetchone():
            raise HTTPException(409, "不能把已有合单再关联到另一份申请")
        rows = db.execute(
            "SELECT primary_order_id, owner_admin_id, primary_quantity, quantity FROM xianyu_application_order_links "
            "WHERE business=? AND task_id=?",
            (business, task_id),
        ).fetchall()
        if any(row["primary_order_id"] != primary_id or row["owner_admin_id"] != owner for row in rows):
            raise HTTPException(409, "原订单号或申请归属已变更，请核对原有补关联记录")
        if any(row["primary_quantity"] != primary_quantity for row in rows):
            raise HTTPException(409, "原订单的购买张数已变化，请重新核对")
        if primary_quantity + quantity + sum(row["quantity"] for row in rows) > capacity:
            raise HTTPException(409, "关联订单的购买张数超过该申请的抢票张数")
        db.execute(
            "INSERT INTO xianyu_application_order_links "
            "(order_id,primary_order_id,owner_admin_id,business,task_id,quantity,primary_quantity,created_at,created_by) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (order_id, primary_id, owner, business, task_id, quantity, primary_quantity, int(time.time()), actor),
        )
    return True
