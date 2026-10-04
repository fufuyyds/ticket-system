"""超级管理员维护公开票务目录的契约。"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src import api as api_mod
from src.ticket_catalog_repository import TicketCatalogRepository


def _request(role: str = "super_admin", user_id: int = 7):
    return SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": user_id,
        "username": "root",
        "role": role,
    }))


def test_repository_creates_renames_and_removes_catalog_item(tmp_path):
    repository = TicketCatalogRepository(str(tmp_path / "catalog.json"))

    created = repository.create(1004021, "上海站周末场", created_by=7, now=10)

    assert created == {
        "project_id": 1004021,
        "display_name": "上海站周末场",
        "created_at": 10.0,
        "updated_at": 10.0,
        "created_by": 7,
    }
    assert repository.create(1004021, "重复项目", created_by=7) is None

    renamed = repository.rename(1004021, "上海站加场", updated_by=8, now=20)
    assert renamed["display_name"] == "上海站加场"
    assert renamed["updated_by"] == 8
    assert renamed["updated_at"] == 20.0
    assert repository.remove(1004021) is True
    assert repository.snapshot() == []


def test_super_admin_catalog_api_and_public_projection(tmp_path, monkeypatch):
    catalog_path = str(tmp_path / "catalog.json")
    monkeypatch.setattr(api_mod, "PUBLIC_TICKET_CATALOG_PATH", catalog_path)
    monkeypatch.setattr(api_mod, "_record_admin_operation", lambda *args, **kwargs: None)
    request = _request()

    created = api_mod.create_ticket_catalog_item({
        "project_id": "1004021",
        "display_name": "  用户看到的票务名  ",
    }, request)

    assert created["display_name"] == "用户看到的票务名"
    assert api_mod.admin_ticket_catalog(request) == [created]
    assert api_mod.public_ticket_catalog() == {"tickets": [{
        "project_id": 1004021,
        "display_name": "用户看到的票务名",
    }]}

    renamed = api_mod.rename_ticket_catalog_item(
        1004021,
        {"display_name": "新名称"},
        request,
    )
    assert renamed["display_name"] == "新名称"
    assert api_mod.delete_ticket_catalog_item(1004021, request) == {
        "status": "ok",
        "project_id": 1004021,
    }
    assert api_mod.public_ticket_catalog() == {"tickets": []}


def test_catalog_is_readable_by_regular_admin_but_mutations_remain_super_admin_only(tmp_path, monkeypatch):
    monkeypatch.setattr(
        api_mod,
        "PUBLIC_TICKET_CATALOG_PATH",
        str(tmp_path / "catalog.json"),
    )

    assert api_mod.admin_ticket_catalog(_request("admin")) == []

    with pytest.raises(HTTPException) as forbidden:
        api_mod.create_ticket_catalog_item(
            {"project_id": "1004021", "display_name": "测试"},
            _request("admin"),
        )
    assert forbidden.value.status_code == 403

    with pytest.raises(HTTPException) as invalid:
        api_mod.create_ticket_catalog_item(
            {"project_id": "not-a-number", "display_name": "测试"},
            _request(),
        )
    assert invalid.value.status_code == 400


def test_duplicate_catalog_project_returns_conflict(tmp_path, monkeypatch):
    monkeypatch.setattr(
        api_mod,
        "PUBLIC_TICKET_CATALOG_PATH",
        str(tmp_path / "catalog.json"),
    )
    monkeypatch.setattr(api_mod, "_record_admin_operation", lambda *args, **kwargs: None)
    body = {"project_id": 1004021, "display_name": "测试票务"}
    api_mod.create_ticket_catalog_item(body, _request())

    with pytest.raises(HTTPException) as duplicate:
        api_mod.create_ticket_catalog_item(body, _request())
    assert duplicate.value.status_code == 409
