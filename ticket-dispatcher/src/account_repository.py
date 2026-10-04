"""账号存储 seam：文件 Adapter 与 PostgreSQL Adapter 使用相同 interface。"""
from __future__ import annotations

from copy import deepcopy
from collections.abc import Callable

from .public_state_repository import canonical_account_id
from .state_backend import postgres_enabled
from .yaml_store import select_yaml_file, update_yaml_file


class JsonAccountRepository:
    """封装账号文件的原子修改，并按账号标识或 UID 合并重复项。"""

    def __init__(self, path: str):
        self.path = path

    def all_records(self) -> list[dict]:
        return select_yaml_file(
            self.path,
            {},
            lambda data: list(data.get("accounts") or []),
        )

    def get(self, account_id: str) -> dict | None:
        canonical_id = canonical_account_id(str(account_id or ""))
        return select_yaml_file(
            self.path,
            {},
            lambda data: next(
                (
                    account
                    for account in data.get("accounts") or []
                    if isinstance(account, dict)
                    and canonical_account_id(
                        str(account.get("account_id") or ""),
                        self._safe_uid(account.get("uid")),
                    ) == canonical_id
                ),
                None,
            ),
        )

    def _update(self, updater: Callable[[dict], None]) -> None:
        def update(data: dict) -> dict:
            updater(data)
            return data

        update_yaml_file(self.path, {}, update)

    def upsert(self, record: dict) -> dict:
        return self.upsert_many([record])[0]

    def upsert_many(self, records: list[dict]) -> list[dict]:
        saved_records = [deepcopy(record) for record in records]
        merged_records: list[dict] = []

        def update(data: dict) -> None:
            nonlocal merged_records
            merged_records = [
                self._merge_into(data, saved)
                for saved in saved_records
            ]

        if saved_records:
            self._update(update)
        return deepcopy(merged_records)

    def _merge_into(self, data: dict, saved: dict) -> dict:
        uid = self._safe_uid(saved.get("uid"))
        account_id = canonical_account_id(
            str(saved.get("account_id") or ""),
            uid,
        )
        saved["account_id"] = account_id
        previous: dict = {}
        kept: list[dict] = []
        for account in data.get("accounts") or []:
            if not isinstance(account, dict):
                kept.append(account)
                continue
            existing_uid = self._safe_uid(account.get("uid"))
            existing_id = canonical_account_id(
                str(account.get("account_id") or ""),
                existing_uid,
            )
            same_id = bool(account_id and existing_id == account_id)
            same_uid = bool(uid > 0 and existing_uid == uid)
            if same_id or same_uid:
                previous.update(account)
                continue
            kept.append(account)

        merged = {**previous, **saved}
        merged["account_id"] = account_id
        if not saved.get("buyers") and previous.get("buyers"):
            merged["buyers"] = previous["buyers"]
        kept.append(merged)
        data["accounts"] = kept
        return merged

    def update_fields(self, account_id: str, fields: dict) -> bool:
        canonical_id = canonical_account_id(str(account_id or ""))
        found = False

        def update(data: dict) -> None:
            nonlocal found
            accounts = data.get("accounts") or []
            for index, account in enumerate(accounts):
                if not isinstance(account, dict):
                    continue
                existing_id = canonical_account_id(
                    str(account.get("account_id") or ""),
                    self._safe_uid(account.get("uid")),
                )
                if existing_id != canonical_id:
                    continue
                accounts[index] = {**account, **deepcopy(fields)}
                found = True
                break
            data["accounts"] = accounts

        self._update(update)
        return found

    def update_many_fields(self, updates: dict[str, dict]) -> set[str]:
        """在一次原子 YAML 更新中合并多个账号字段。"""
        canonical_updates = {
            canonical_account_id(str(account_id or "")): deepcopy(fields)
            for account_id, fields in updates.items()
        }
        found: set[str] = set()

        def update(data: dict) -> None:
            accounts = data.get("accounts") or []
            for index, account in enumerate(accounts):
                if not isinstance(account, dict):
                    continue
                existing_id = canonical_account_id(
                    str(account.get("account_id") or ""),
                    self._safe_uid(account.get("uid")),
                )
                fields = canonical_updates.get(existing_id)
                if fields is None:
                    continue
                accounts[index] = {**account, **fields}
                found.add(existing_id)
            data["accounts"] = accounts

        if canonical_updates:
            self._update(update)
        return found

    def remove(self, account_id: str) -> bool:
        canonical_id = canonical_account_id(str(account_id or ""))
        removed = False

        def update(data: dict) -> None:
            nonlocal removed
            accounts = data.get("accounts") or []
            kept = []
            for account in accounts:
                if not isinstance(account, dict):
                    kept.append(account)
                    continue
                existing_id = canonical_account_id(
                    str(account.get("account_id") or ""),
                    self._safe_uid(account.get("uid")),
                )
                if existing_id == canonical_id:
                    removed = True
                else:
                    kept.append(account)
            data["accounts"] = kept

        self._update(update)
        return removed

    @staticmethod
    def _safe_uid(value) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0


class AccountRepository:
    """按配置返回当前账号 Adapter；调用方只依赖领域操作。"""

    def __new__(cls, path: str):
        if postgres_enabled():
            from .postgres_state_repository import PostgresAccountRepository

            return PostgresAccountRepository(path)
        return JsonAccountRepository(path)
