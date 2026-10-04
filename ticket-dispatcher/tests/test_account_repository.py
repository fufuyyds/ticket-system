"""账号 YAML 仓库的并发与合并契约。"""

import threading

import yaml

from src.account_repository import AccountRepository
from src.config import load_accounts


def _accounts(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))["accounts"]


def test_concurrent_different_accounts_are_both_preserved(tmp_path):
    path = tmp_path / "accounts.yaml"
    repository = AccountRepository(str(path))
    ready = threading.Barrier(2)

    def save(uid):
        ready.wait()
        repository.upsert({
            "account_id": f"bili_{uid}",
            "uid": uid,
            "username": f"user-{uid}",
        })

    threads = [
        threading.Thread(target=save, args=(101,)),
        threading.Thread(target=save, args=(202,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert {item["account_id"] for item in _accounts(path)} == {
        "bili_101",
        "bili_202",
    }


def test_concurrent_same_account_updates_merge_into_one_record(tmp_path):
    path = tmp_path / "accounts.yaml"
    repository = AccountRepository(str(path))
    ready = threading.Barrier(2)

    def save(account_id, field):
        ready.wait()
        repository.upsert({
            "account_id": account_id,
            "uid": 303,
            field: True,
        })

    threads = [
        threading.Thread(
            target=save,
            args=("public_bili_303", "from_public"),
        ),
        threading.Thread(target=save, args=("bili_303", "from_admin")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    accounts = _accounts(path)
    assert len(accounts) == 1
    assert accounts[0]["account_id"] == "bili_303"
    assert accounts[0]["from_public"] is True
    assert accounts[0]["from_admin"] is True


def test_empty_incoming_buyers_do_not_erase_existing_buyers(tmp_path):
    path = tmp_path / "accounts.yaml"
    repository = AccountRepository(str(path))
    repository.upsert({
        "account_id": "bili_404",
        "uid": 404,
        "buyers": [{"id": 1, "name": "购票人"}],
    })

    repository.upsert({
        "account_id": "public_bili_404",
        "uid": 404,
        "username": "新名称",
        "buyers": [],
    })

    account = _accounts(path)[0]
    assert account["account_id"] == "bili_404"
    assert account["username"] == "新名称"
    assert account["buyers"] == [{"id": 1, "name": "购票人"}]


def test_update_and_remove_are_atomic_repository_operations(tmp_path):
    path = tmp_path / "accounts.yaml"
    repository = AccountRepository(str(path))
    repository.upsert({"account_id": "bili_505", "uid": 505})

    assert repository.update_fields(
        "bili_505",
        {"cookie_status": "valid"},
    ) is True
    assert _accounts(path)[0]["cookie_status"] == "valid"
    assert repository.remove("bili_505") is True
    assert _accounts(path) == []
    assert repository.remove("bili_505") is False


def test_activity_project_override_roundtrips_through_account_config(tmp_path):
    path = tmp_path / "accounts.yaml"
    repository = AccountRepository(str(path))
    repository.upsert({
        "account_id": "bili_506",
        "program": "biliticket",
        "uid": 506,
        "username": "活动迁移账号",
        "activity_project_id": 1004536,
    })

    account = load_accounts(str(path))["bili_506"]

    assert account.activity_project_id == 1004536


def test_bilibili_profile_fields_roundtrip_through_account_config(tmp_path):
    path = tmp_path / "accounts.yaml"
    repository = AccountRepository(str(path))
    repository.upsert({
        "account_id": "bili_507",
        "program": "bhyg",
        "uid": 507,
        "username": "资料恢复账号",
        "vip_status": 1,
        "level": 6,
        "profile_known": True,
    })

    account = load_accounts(str(path))["bili_507"]

    assert account.vip_status == 1
    assert account.level == 6
    assert account.profile_known is True


def test_update_many_fields_persists_all_accounts_in_one_repository_update(tmp_path):
    path = tmp_path / "accounts.yaml"
    repository = AccountRepository(str(path))
    repository.upsert({"account_id": "bili_601", "uid": 601})
    repository.upsert({"account_id": "bili_602", "uid": 602})

    updated = repository.update_many_fields({
        "bili_601": {"cookie_status": "valid"},
        "bili_602": {"cookie_status": "invalid"},
    })

    assert updated == {"bili_601", "bili_602"}
    statuses = {item["account_id"]: item["cookie_status"] for item in _accounts(path)}
    assert statuses == {"bili_601": "valid", "bili_602": "invalid"}
def test_batch_upsert_persists_multiple_accounts_in_one_update(tmp_path):
    repository = AccountRepository(str(tmp_path / "accounts.yaml"))

    saved = repository.upsert_many([
        {"account_id": "bili_1", "uid": 1, "program": "bhyg"},
        {"account_id": "bili_2", "uid": 2, "program": "bhyg"},
    ])

    assert [item["account_id"] for item in saved] == ["bili_1", "bili_2"]
    data = yaml.safe_load((tmp_path / "accounts.yaml").read_text(encoding="utf-8"))
    assert [item["account_id"] for item in data["accounts"]] == ["bili_1", "bili_2"]
