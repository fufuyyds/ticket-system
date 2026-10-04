"""Bilibili 活动目录的纯规则契约。"""

import asyncio

import pytest

from src.platform.ticket_catalog import build_event_view, ticket_selectable


@pytest.mark.parametrize("sale_flag", [4, 8])
def test_sold_out_ticket_is_selectable_for_return_stock(sale_flag):
    assert ticket_selectable({"sale_flag": {"number": sale_flag}}) is True


@pytest.mark.parametrize("sale_flag", [3, 5, 9])
def test_truly_unavailable_ticket_stays_unselectable(sale_flag):
    assert ticket_selectable({"sale_flag": {"number": sale_flag}}) is False


def test_sold_out_ticket_with_qualification_limit_stays_unselectable():
    assert ticket_selectable({
        "sale_flag": {"number": 4},
        "limit_buy_toast": "当前票种无法购买，仅限等级在lv5及以上的用户购买",
    }) is False


def test_build_event_view_normalizes_screens_and_ticket_limits():
    info = {
        "name": "测试活动",
        "venue_name": "测试场馆",
        "city_name": "上海",
        "hotProject": True,
        "id_bind": 2,
        "project_type": 2,
        "sales_dates": [{"date": "2026-08-01"}],
        "screen_list": [
            {
                "id": 10,
                "name": "晚场",
                "sale_flag": {"number": 1},
                "sale_start": "2026-07-28 10:00:00",
                "ticket_list": [
                    {
                        "id": 101,
                        "desc": "看台票",
                        "price": 12800,
                        "sale_flag_number": 1,
                        "static_limit": {"num": 2},
                        "clickable": True,
                    },
                    {
                        "id": 102,
                        "desc": "资格票",
                        "price": 19800,
                        "sale_flag": {"number": 1},
                        "limit_buy_toast": "当前票种无法购买，仅限等级在lv5及以上的用户购买",
                    },
                ],
            },
        ],
    }

    assert build_event_view(1004021, info, "2026-08-01") == {
        "project_id": 1004021,
        "name": "测试活动",
        "venue_name": "测试场馆",
        "city_name": "上海",
        "hot_project": True,
        "id_bind": 2,
        "project_type": 2,
        "sales_dates": [{"date": "2026-08-01"}],
        "sale_date": "2026-08-01",
        "screens": [
            {
                "screen_id": 10,
                "name": "晚场",
                "sale_status": "未开售",
                "sale_flag_number": 1,
                "selectable": True,
                "reason": "",
                "sale_start": "2026-07-28 10:00:00",
                "sale_end": "",
                "sale_date": "2026-08-01",
                "skus": [
                    {
                        "sku_id": 101,
                        "desc": "看台票",
                        "price": 12800,
                        "stock": "未开售",
                        "sale_status": "未开售",
                        "sale_flag_number": 1,
                        "clickable": True,
                        "selectable": True,
                        "reason": "",
                        "max_per_order": 2,
                        "limit_buy_toast": "",
                        "sale_start": "2026-07-28 10:00:00",
                        "sale_end": "",
                        "sale_date": "2026-08-01",
                    },
                    {
                        "sku_id": 102,
                        "desc": "资格票",
                        "price": 19800,
                        "stock": "未开售",
                        "sale_status": "未开售",
                        "sale_flag_number": 1,
                        "clickable": False,
                        "selectable": False,
                        "reason": "当前票种无法购买，仅限等级在lv5及以上的用户购买",
                        "max_per_order": 1,
                        "limit_buy_toast": "当前票种无法购买，仅限等级在lv5及以上的用户购买",
                        "sale_start": "2026-07-28 10:00:00",
                        "sale_end": "",
                        "sale_date": "2026-08-01",
                    },
                ],
            },
        ],
    }


def test_public_and_admin_event_routes_share_the_same_projection(monkeypatch):
    from src import api as api_mod
    from src.platform import bilibili as platform_mod

    sale_date = "2026-08-01"
    base_info = {
        "name": "双入口活动",
        "project_type": 2,
        "sales_dates": [{"date": sale_date}],
        "screen_list": [],
    }
    dated_info = {
        "screen_list": [{
            "id": 20,
            "name": "日期场次",
            "sale_flag": {"number": 2},
            "ticket_list": [{
                "id": 201,
                "desc": "日期票档",
                "price": 8800,
                "sale_flag": {"number": 2},
                "static_limit": {"num": 3},
            }],
        }],
    }
    merged_info = {
        **base_info,
        **dated_info,
        "_selected_sale_date": sale_date,
    }

    monkeypatch.setattr(
        api_mod,
        "_public_cookie_header",
        lambda body: "",
    )
    monkeypatch.setattr(
        api_mod,
        "_public_project_raw",
        lambda *args, **kwargs: {"code": 0, "data": merged_info},
    )

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, *args, **kwargs):
            if url.endswith("/infoByDate"):
                return FakeResponse({"code": 0, "data": dated_info})
            return FakeResponse({"code": 0, "data": base_info})

    monkeypatch.setattr(
        platform_mod.httpx,
        "AsyncClient",
        lambda *args, **kwargs: FakeClient(),
    )

    public_view = api_mod.public_event_info({
        "project_id": 1004022,
        "sale_date": sale_date,
    })
    admin_view = asyncio.run(platform_mod.event_info({
        "project_id": 1004022,
        "sale_date": sale_date,
    }))

    assert admin_view == public_view
