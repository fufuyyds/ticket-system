"""公开票务目录的原子文件仓库。"""
from __future__ import annotations

from copy import deepcopy
import time

from .json_store import load_json_file, update_json_file


class TicketCatalogRepository:
    """维护由超级管理员发布到用户端的票务项目。"""

    def __init__(self, path: str):
        self.path = path

    def snapshot(self) -> list[dict]:
        records = load_json_file(self.path, [])
        if not isinstance(records, list):
            return []
        return [deepcopy(item) for item in records if isinstance(item, dict)]

    def create(
        self,
        project_id: int,
        display_name: str,
        *,
        created_by: int = 0,
        now: float | None = None,
    ) -> dict | None:
        created = None
        timestamp = float(now or time.time())

        def update(records: list[dict]) -> list[dict]:
            nonlocal created
            if not isinstance(records, list):
                records = []
            if any(
                isinstance(item, dict)
                and int(item.get("project_id") or 0) == project_id
                for item in records
            ):
                return records
            created = {
                "project_id": project_id,
                "display_name": display_name,
                "created_at": timestamp,
                "updated_at": timestamp,
                "created_by": int(created_by or 0),
            }
            records.append(created)
            return records

        update_json_file(self.path, [], update)
        return deepcopy(created)

    def rename(
        self,
        project_id: int,
        display_name: str,
        *,
        updated_by: int = 0,
        now: float | None = None,
    ) -> dict | None:
        renamed = None
        timestamp = float(now or time.time())

        def update(records: list[dict]) -> list[dict]:
            nonlocal renamed
            if not isinstance(records, list):
                return []
            for item in records:
                if not isinstance(item, dict):
                    continue
                if int(item.get("project_id") or 0) != project_id:
                    continue
                item["display_name"] = display_name
                item["updated_at"] = timestamp
                item["updated_by"] = int(updated_by or 0)
                renamed = deepcopy(item)
                break
            return records

        update_json_file(self.path, [], update)
        return renamed

    def remove(self, project_id: int) -> bool:
        removed = False

        def update(records: list[dict]) -> list[dict]:
            nonlocal removed
            if not isinstance(records, list):
                return []
            kept = [
                item for item in records
                if not isinstance(item, dict)
                or int(item.get("project_id") or 0) != project_id
            ]
            removed = len(kept) != len(records)
            return kept

        update_json_file(self.path, [], update)
        return removed
