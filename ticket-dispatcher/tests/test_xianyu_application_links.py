import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src import api
from src.cpp_business import router as cpp
from src.platform import xianyu
from src.platform import xianyu_refund as refund
from src.platform import xianyu_shipping as shipping
from src.platform.xianyu_application_links import suggest_links


PRIMARY = "1234567890123456"
SECONDARY = "1234567890123457"
ITEM = "1234567890"


def test_unique_suggestions_must_fit_the_application_together():
    third = "1234567890123458"
    candidates = [{"owner_admin_id": 1, "order_id": PRIMARY, "quantity": 2,
                   "linked_quantity": 0, "business": "bilibili", "task_id": "申请1"}]
    facts = {(1, order_id): ("42", 1) for order_id in (PRIMARY, SECONDARY, third)}
    missing = [{"owner_admin_id": 1, "order_id": order_id} for order_id in (SECONDARY, third)]

    suggestions, recommendations = suggest_links(candidates, facts, missing)
    assert suggestions == {f"1:{order_id}": ["bilibili:申请1"] for order_id in (SECONDARY, third)}
    assert recommendations == {}

    candidates[0]["quantity"] = 3
    _, recommendations = suggest_links(candidates, facts, missing)
    assert recommendations == {f"1:{order_id}": "bilibili:申请1" for order_id in (SECONDARY, third)}


@pytest.mark.parametrize("business", ["bilibili", "cpp"])
def test_link_applies_existing_task_result_to_both_orders(tmp_path, monkeypatch, business):
    repo = xianyu.XianyuRepository(str(tmp_path / "xianyu.db"), secret=b"x" * 32)
    repo.save_session("测试卖家", "10", [{"name": "unb", "value": "10"}], 1)
    monkeypatch.setattr(xianyu, "_repository_for", lambda _: repo)
    user = {"id": 1, "role": "admin"}
    request = SimpleNamespace(state=SimpleNamespace(admin_user=user))
    task = {
        "task_id": "申请1", "owner_admin_id": 1, "xianyu_order_id": PRIMARY,
        "count": 2, "quantity": 2, "ticket_count": 2, "status": "pending_review",
        "_reconciliation_business": business, "job_id": "job-1",
    }
    result = {"job_id": "job-1", "owner_admin_id": 1, "ticket_count": 2}
    orders = {
        order_id: {
            "commonData": {"orderId": order_id, "itemId": ITEM, "orderStatus": "待发货"},
            "buyerInfoVO": {"buyerId": "42" if order_id == PRIMARY else "43"},
            "priceVO": {"buyNum": "1"},
        }
        for order_id in (PRIMARY, SECONDARY)
    }

    async def read_orders(_client, query):
        if query["orderIds"]:
            items = [orders[query["orderIds"]]]
        else:
            items = list(orders.values())
        return {"data": {"module": {"items": items, "totalCount": len(items)}}}

    async def fetch_spec(*_args):
        return {"spec_name": "票档", "spec_value": "普票"}

    def records(ids):
        return [{**task, **result}] if PRIMARY in ids else []

    monkeypatch.setattr(xianyu, "_merchant_mtop_request", read_orders)
    monkeypatch.setattr(xianyu, "_fetch_order_spec", fetch_spec)
    monkeypatch.setattr(xianyu, "_reconciliation_application_tasks", lambda *_: ([task], {}))
    monkeypatch.setattr(xianyu, "_audit_snapshot_for_user", lambda _: {"applications": [task], "results": [result]})
    monkeypatch.setattr(api, "_public_task_snapshot", lambda: [task] if business == "bilibili" else [])
    monkeypatch.setattr(api, "_find_public_task", lambda _: task)
    monkeypatch.setattr(api, "_store", SimpleNamespace(get_refund_applications=records if business == "bilibili" else lambda _: []))
    monkeypatch.setattr(cpp.repository, "task", lambda _: task)
    monkeypatch.setattr(cpp.repository, "refund_tasks", records if business == "cpp" else lambda _: [])
    monkeypatch.setattr(cpp.repository, "audit_tasks", lambda _: [task])

    async def run():
        criteria = {"item_id": ITEM, "owner_admin_id": 1}
        before = await xianyu.xianyu_missing_application_orders(criteria, request)
        assert before["missing_count"] == 1
        assert before["link_candidates"][0]["task_id"] == task["task_id"]
        assert before["link_suggestions"] == {f"1:{SECONDARY}": []}
        assert "buyer" not in before["missing_orders"][0]
        body = {"business": business, "task_id": task["task_id"], "item_id": ITEM,
                "order_id": SECONDARY, "primary_order_id": PRIMARY}
        with pytest.raises(HTTPException, match="同一闲鱼买家"):
            await xianyu.xianyu_link_application_order(body, request)
        orders[SECONDARY]["buyerInfoVO"]["buyerId"] = "42"
        matched = await xianyu.xianyu_missing_application_orders(criteria, request)
        assert matched["link_suggestions"] == {f"1:{SECONDARY}": [f"{business}:申请1"]}
        assert matched["link_recommendations"] == {f"1:{SECONDARY}": f"{business}:申请1"}
        second_task = {**task, "task_id": "申请2"}
        monkeypatch.setattr(xianyu, "_reconciliation_application_tasks", lambda *_: ([task, second_task], {}))
        ambiguous = await xianyu.xianyu_missing_application_orders(criteria, request)
        assert ambiguous["link_suggestions"] == {f"1:{SECONDARY}": [f"{business}:申请1", f"{business}:申请2"]}
        assert ambiguous["link_recommendations"] == {}
        monkeypatch.setattr(xianyu, "_reconciliation_application_tasks", lambda *_: ([task], {}))
        orders[SECONDARY]["priceVO"]["buyNum"] = "2"
        oversized = await xianyu.xianyu_missing_application_orders(criteria, request)
        assert oversized["link_suggestions"] == {f"1:{SECONDARY}": []}
        with pytest.raises(HTTPException, match="超过该申请的抢票张数"):
            await xianyu.xianyu_link_application_order(body, request)
        orders[SECONDARY]["priceVO"]["buyNum"] = "1"
        with pytest.raises(HTTPException) as forbidden:
            await xianyu.xianyu_link_application_order(
                body, SimpleNamespace(state=SimpleNamespace(admin_user={"id": 2, "role": "admin"})),
            )
        assert forbidden.value.status_code == 404
        assert (await xianyu.xianyu_link_application_order(body, request))["status"] == "saved"
        assert (await xianyu.xianyu_link_application_order(body, request))["status"] == "unchanged"
        after = await xianyu.xianyu_missing_application_orders(criteria, request)
        assert after["existing_count"] == 2 and after["missing_count"] == 0
        assert task["xianyu_order_id"] == PRIMARY and task["status"] == "pending_review"
        assert shipping._matches(user, business) == {}
        assert refund._refund_candidates(user, business, [PRIMARY, SECONDARY]) == {}

        task["status"] = "terminated"
        assert set(refund._refund_candidates(user, business, [PRIMARY, SECONDARY])) == {PRIMARY, SECONDARY}
        monkeypatch.setattr(xianyu, "_reconciliation_application_tasks", lambda *_: ([], {}))
        archived = await xianyu.xianyu_missing_application_orders(criteria, request)
        assert archived["existing_count"] == 2 and archived["missing_count"] == 0
        task.update(status="success", order_id="票务1")
        result.update(result_success=True, order_id="票务1", buyers_secured=["甲", "乙"])
        assert refund._refund_candidates(user, business, [PRIMARY, SECONDARY]) == {}
        matches = shipping._matches(user, business)
        assert {key: [(ticket["id"], ticket["quantity"]) for ticket in rows] for key, rows in matches.items()} == {
            PRIMARY: [("票务1", 1)], SECONDARY: [("票务1", 1)],
        }
        if business == "bilibili":
            result["buyers_secured"] = ["甲"]
            assert shipping._matches(user, business) == {}

    asyncio.run(run())
