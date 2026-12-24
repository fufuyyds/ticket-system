"""三个卖家订单页复用完整列表，但每次单独检查本站记录。"""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from src.platform import xianyu as xy
from src.platform import xianyu_broadcast as broadcast
from src.platform import xianyu_order_preview as preview
from src.platform import xianyu_refund as refund
from src.platform import xianyu_reviews as reviews
from src.platform import xianyu_shipping as shipping
from src.platform.xianyu_order_preview import (
    _FULL_PREVIEW_TTL, _PREVIEW_TTL, mark_order_preview_dirty, preview_orders,
)

ORDER = "1234567890123456"


def test_shared_preview_keeps_current_permissions_and_receipts(tmp_path, monkeypatch):
    repo = xy.XianyuRepository(str(tmp_path / "orders.db"), secret=b"x" * 32)
    cookies = [{"name": "unb", "value": "10"}]
    repo.save_session("模拟卖家", "10", cookies, 1)
    request = SimpleNamespace(state=SimpleNamespace(admin_user={"id": 1, "role": "super_admin"}))
    calls = []
    tickets = {ORDER: [{"id": "单号", "event": "测试活动", "quantity": 1, "demand": ""}]}

    async def listing(client, query):
        calls.append(query["rowsPerPage"])
        item = {
            "commonData": {"orderId": ORDER, "itemId": "123", "orderStatus": "交易成功", "sellerRateStatus": 5},
            "buyerInfoVO": {"buyerId": "456", "address": "不应保留"},
            "priceVO": {"buyNum": "2"},
        }
        await asyncio.sleep(0)
        return {"data": {"module": {"items": [item], "totalCount": 1}}}

    monkeypatch.setattr(xy, "_repository_for", lambda _: repo)
    monkeypatch.setattr(xy, "_merchant_mtop_request", listing)
    monkeypatch.setattr(shipping, "_matches", lambda *_: tickets)
    monkeypatch.setattr(refund, "_refund_candidates", lambda *_: {})
    monkeypatch.setattr(reviews, "_receipt", lambda *_: pytest.fail("预览不应逐单查回执"))

    async def run():
        rated, shipped, refunded = await asyncio.gather(
            reviews.review_orders(request, force=False),
            shipping.preview(request, force=False),
            refund.preview(request, force=False),
        )
        assert calls == [100]
        assert shipped["rows"][0]["partial"]
        assert refunded["rows"] == []
        assert rated["rows"][0]["can_review"] and "buyer" not in rated["rows"][0]
        cache = broadcast._caches[repo, 1]
        assert "不应保留" not in str(cache.preview) and "token" not in cache.preview[0]["review"]
        reviews._set_receipt(repo, "10", ORDER, "reviewed")
        tickets.clear()
        assert not (await reviews.review_orders(request, force=False))["rows"][0]["can_review"]
        assert not (await shipping.preview(request, force=False))["rows"]
        assert calls == [100]
        await reviews.review_orders(request, force=True)
        cache.preview_at -= _PREVIEW_TTL + 1
        await shipping.preview(request, force=False)
        assert calls == [100] * 3
        repo.save_session("重新扫码", "10", cookies, 1)
        await refund.preview(request, force=False)
        repo.save_session("另一管理员", "10", cookies, 2)
        request.state.admin_user["id"] = 2
        await reviews.review_orders(request, force=False)
        assert calls == [100] * 5

    asyncio.run(run())


def test_incomplete_or_failed_refresh_never_reuses_snapshot(monkeypatch):
    cache = broadcast._SellerCache(("10", "revision"))
    calls = []
    responses = iter([(1, False), (2, False), (2, False), (2, True), (1, False)])

    async def listing(*args, **kwargs):
        calls.append(kwargs.get("page_size"))
        total, truncated = next(responses)
        return {"orders": [{"order_id": ORDER}], "total_count": total, "truncated": truncated}

    monkeypatch.setattr(xy, "_fetch_merchant_orders", listing)

    async def run():
        await preview_orders(None, cache)
        cache.preview_full_at -= _FULL_PREVIEW_TTL + 1
        with pytest.raises(HTTPException) as error:
            await preview_orders(None, cache, force=True)
        assert error.value.status_code == 409 and cache.preview is None
        _, partial = await preview_orders(None, cache, allow_partial=True)
        assert partial and cache.preview is None
        _, partial = await preview_orders(None, cache)
        assert not partial and calls == [100, 100, None, 100, 100]

    asyncio.run(run())


@pytest.fixture
def orders_feed(monkeypatch):
    rows = {}
    calls = []
    for index in range(1200, 0, -1):
        order_id = str(int(ORDER) + index)
        rows[order_id] = {
            "commonData": {"orderId": order_id, "itemId": "123", "orderStatus": "交易成功", "sellerRateStatus": 4},
            "buyerInfoVO": {"buyerId": "456"},
        }

    async def listing(client, query):
        page = query["pageNumber"]
        size = query["rowsPerPage"]
        order_id = query["orderIds"]
        calls.append((page, order_id))
        items = [rows[order_id]] if order_id in rows else [] if order_id else list(rows.values())
        return {"data": {"module": {
            "items": items[(page - 1) * size:page * size],
            "totalCount": len(items),
            "nextPage": page * size < len(items),
        }}}

    monkeypatch.setattr(xy, "_merchant_mtop_request", listing)
    return rows, calls


def test_incremental_sync_reads_new_orders_and_rechecks_old_states(orders_feed):
    rows, calls = orders_feed
    cache = broadcast._SellerCache(("10", "revision"))
    ids = list(rows)
    refund_id, review_id, dirty_id = ids[299], ids[499], ids[799]
    rows[refund_id]["commonData"]["orderStatus"] = "退款中"
    rows[review_id]["commonData"]["sellerRateStatus"] = 5

    async def run():
        previous, _ = await preview_orders(None, cache)
        assert len(previous) == 1200 and len(calls) == 12
        latest_id = str(int(ORDER) + 1201)
        fresh = {**rows[ids[0]], "commonData": {**rows[ids[0]]["commonData"], "orderId": latest_id}}
        old = rows.copy()
        rows.clear()
        rows.update({latest_id: fresh, **old})
        rows[refund_id]["commonData"]["orderStatus"] = "已退款"
        rows[review_id]["commonData"]["sellerRateStatus"] = 4
        rows[dirty_id]["commonData"]["orderStatus"] = "交易关闭"
        mark_order_preview_dirty(cache, dirty_id)
        calls.clear()

        current, partial = await preview_orders(None, cache)
        assert not partial
        assert calls == [(1, ""), (1, refund_id), (1, review_id), (1, dirty_id)]
        assert [row["order_id"] for row in current] == [latest_id, *ids]
        by_id = {row["order_id"]: row for row in current}
        assert by_id[refund_id]["status"] == "refunded"
        assert by_id[review_id]["review"]["review_status"] == "已评价"
        assert by_id[dirty_id]["status"] == "cancelled"
        assert not cache.preview_dirty

    asyncio.run(run())


@pytest.mark.parametrize("change", ["same_count_reorder", "missing_old_order", "age", "many_active"])
def test_incremental_sync_falls_back_to_complete_sync(orders_feed, change):
    rows, calls = orders_feed
    cache = broadcast._SellerCache(("10", "revision"))
    ids = list(rows)
    if change == "many_active":
        for order_id in ids[200:215]:
            rows[order_id]["commonData"]["orderStatus"] = "待发货"
    if change == "missing_old_order":
        rows[ids[900]]["commonData"]["orderStatus"] = "待发货"

    async def run():
        await preview_orders(None, cache)
        calls.clear()
        if change == "same_count_reorder":
            rows[ids[0]], rows[ids[1]] = rows[ids[1]], rows[ids[0]]
        elif change == "missing_old_order":
            del rows[ids[900]]
            inserted_id = str(int(ORDER) + 1201)
            rows[inserted_id] = {
                **rows[ids[0]], "commonData": {**rows[ids[0]]["commonData"], "orderId": inserted_id},
            }
        elif change == "age":
            cache.preview_full_at -= _FULL_PREVIEW_TTL + 1
        current, partial = await preview_orders(None, cache, force=change != "age")
        assert not partial
        assert [row["order_id"] for row in current] == [r["commonData"]["orderId"] for r in rows.values()]
        expected_full = [(page, "") for page in range(1, 13)]
        extra_reads = {
            "same_count_reorder": [(1, "")],
            "missing_old_order": [(1, ""), (1, ids[900])],
        }
        assert calls == extra_reads.get(change, []) + expected_full

    asyncio.run(run())


def test_incremental_sync_finds_boundary_after_multiple_pages(orders_feed):
    rows, calls = orders_feed
    cache = broadcast._SellerCache(("10", "revision"))

    async def run():
        await preview_orders(None, cache)
        old = rows.copy()
        template = next(iter(old.values()))
        rows.clear()
        for offset in range(1302, 1200, -1):
            order_id = str(int(ORDER) + offset)
            rows[order_id] = {**template, "commonData": {**template["commonData"], "orderId": order_id}}
        rows.update(old)
        calls.clear()
        current, partial = await preview_orders(None, cache, force=True)
        assert not partial and calls == [(1, ""), (2, "")]
        assert [row["order_id"] for row in current] == list(rows)

    asyncio.run(run())


@pytest.fixture
def delays(monkeypatch):
    waits = []

    async def wait(seconds):
        waits.append(seconds)

    monkeypatch.setattr(preview, "sleep", wait)
    return waits


@pytest.mark.parametrize("failures", [1, 2, 3])
def test_retry_only_failed_page_then_restart_with_small_pages(orders_feed, delays, monkeypatch, failures):
    rows, _ = orders_feed
    cache = broadcast._SellerCache(("10", "revision"))
    listing = xy._merchant_mtop_request
    requests = []

    async def flaky(client, query):
        page = query["pageNumber"], query["rowsPerPage"]
        requests.append(page)
        if page == (2, 100) and requests.count(page) <= failures:
            raise xy.XianyuMerchantSystemError()
        return await listing(client, query)

    monkeypatch.setattr(xy, "_merchant_mtop_request", flaky)
    orders, partial = asyncio.run(preview_orders(None, cache))
    assert delays == [2, 5][:failures]
    assert not partial and [row["order_id"] for row in orders] == list(rows)
    assert cache.preview is orders
    if failures < 3:
        assert requests == [(1, 100)] + [(2, 100)] * failures + [(p, 100) for p in range(2, 13)]
        assert cache.preview_page_size == 100
    else:
        assert requests == [(1, 100)] + [(2, 100)] * 3 + [(p, 30) for p in range(1, 41)]
        assert cache.preview_page_size == 30


def test_old_order_recheck_failure_falls_back_to_fresh_list(orders_feed, delays, monkeypatch):
    rows, _ = orders_feed
    cache = broadcast._SellerCache(("10", "revision"))
    asyncio.run(preview_orders(None, cache))
    order_id = list(rows)[299]
    mark_order_preview_dirty(cache, order_id)
    rows[order_id]["commonData"]["orderStatus"] = "已退款"
    listing = xy._merchant_mtop_request
    rechecks = []

    async def flaky(client, query):
        if query["orderIds"]:
            rechecks.append(query["orderIds"])
            raise xy.XianyuMerchantSystemError()
        return await listing(client, query)

    monkeypatch.setattr(xy, "_merchant_mtop_request", flaky)
    orders, partial = asyncio.run(preview_orders(None, cache))
    assert delays == [2, 5] and rechecks == [order_id] * 3
    assert not partial and orders[299]["status"] == "refunded"
    assert cache.preview_page_size == 30 and not cache.preview_dirty


@pytest.mark.parametrize("code, error, expected", [
    ("COMMON_SYSTEM_ERROR", xy.XianyuMerchantSystemError, [2, 5]),
    ("FAIL_SYS_SESSION_EXPIRED", xy.XianyuSessionExpired, []),
    ("OTHER_ERROR", xy.XianyuUpstreamError, []),
])
def test_order_error_classification_and_bounded_retries(code, error, expected, delays):
    cache = broadcast._SellerCache(("10", "revision"))
    cache.preview = [{"order_id": ORDER}]
    mark_order_preview_dirty(cache, ORDER)
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"ret": [code + "::模拟请求错误"]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(error):
                await preview_orders(client, cache, allow_partial=True)

    asyncio.run(run())
    assert delays == expected
    assert len(requests) == (4 if expected else 1)
    assert cache.preview is None and cache.preview_dirty == {ORDER}


def test_normal_merchant_reads_do_not_inherit_preview_retries(monkeypatch, delays):
    listing = AsyncMock(side_effect=xy.XianyuMerchantSystemError())
    monkeypatch.setattr(xy, "_merchant_mtop_request", listing)
    with pytest.raises(xy.XianyuMerchantSystemError):
        asyncio.run(xy._fetch_merchant_orders(None, "all"))
    listing.assert_awaited_once()
    assert delays == []
