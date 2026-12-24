"""公开任务/会话存储 seam，支持文件与 PostgreSQL Adapter。"""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
import time

from .json_store import (
    load_json_file,
    select_json_file,
    update_json_file,
    update_json_file_if_changed,
)
from .state_backend import postgres_enabled


TaskMutator = Callable[[dict], bool | None]
MAX_PUBLIC_TASKS = 2000


def canonical_account_id(account_id: str, uid: int | str = 0) -> str:
    try:
        uid_number = int(uid or 0)
    except (TypeError, ValueError):
        uid_number = 0
    if uid_number > 0:
        return f"bili_{uid_number}"
    if account_id.startswith("public_bili_"):
        suffix = account_id.removeprefix("public_bili_")
        if suffix.isdigit():
            return f"bili_{suffix}"
    return account_id


class JsonPublicTaskRepository:
    """把公开任务的查找、合并与原子修改收进一个 module。"""

    def __init__(self, path: str):
        self.path = path

    def snapshot(self) -> list[dict]:
        return load_json_file(self.path, [])

    def task_ids(self) -> set[str]:
        return {str(task["task_id"]) for task in self.snapshot() if task.get("task_id")}

    def account_tasks(self, account_id: str) -> list[dict]:
        return select_json_file(
            self.path,
            [],
            lambda tasks: [
                task
                for task in tasks
                if task.get("account_id") == account_id
            ],
        )

    def active_signature(self, signature: str, statuses: set[str]) -> list[dict]:
        return select_json_file(
            self.path,
            [],
            lambda tasks: [
                task
                for task in reversed(tasks)
                if task.get("signature") == signature
                and str(task.get("status") or "queued") in statuses
            ],
        )

    def query_phone(
        self,
        phone: str,
        excluded_statuses: set[str],
        limit: int = 10,
    ) -> list[dict]:
        def matches(task: dict) -> bool:
            stored = str(
                task.get("query_phone")
                or task.get("account_phone")
                or task.get("contact_tel")
                or task.get("prefill_phone")
                or ""
            ).strip()
            return stored == str(phone or "").strip()

        selected = select_json_file(
            self.path,
            [],
            lambda tasks: [
                task
                for task in tasks
                if str(task.get("status") or "queued") not in excluded_statuses
                and matches(task)
            ],
        )
        selected.sort(
            key=lambda item: item.get("updated_at") or item.get("created_at") or 0,
            reverse=True,
        )
        return selected[:max(1, int(limit))]

    def update_account_owner(self, account_id: str, owner_admin_id: int) -> int:
        needs_update = select_json_file(
            self.path,
            [],
            lambda tasks: any(
                task.get("account_id") == account_id
                and int(task.get("owner_admin_id") or 0) != int(owner_admin_id)
                for task in tasks
            ),
        )
        if not needs_update:
            return 0
        changed = 0

        def update(tasks: list[dict]) -> tuple[list[dict], bool]:
            nonlocal changed
            updated_at = time.time()
            for task in tasks:
                if task.get("account_id") != account_id:
                    continue
                if int(task.get("owner_admin_id") or 0) == int(owner_admin_id):
                    continue
                task["owner_admin_id"] = int(owner_admin_id)
                task["owner_changed_at"] = updated_at
                changed += 1
            return tasks, bool(changed)

        update_json_file_if_changed(self.path, [], update)
        return changed

    def find_task(self, task_id: str) -> dict | None:
        for task in self.snapshot():
            if task.get("task_id") == task_id:
                return task
        return None

    def find_job(self, job_id: str) -> dict | None:
        for task in self.snapshot():
            if task.get("job_id") == job_id:
                return task
        return None

    def upsert(self, record: dict) -> dict:
        return self.upsert_many([record])[0]

    def upsert_many(self, records: list[dict]) -> list[dict]:
        saved_records = [deepcopy(record) for record in records]
        results: list[dict] = []

        def update(tasks: list[dict]) -> list[dict]:
            for saved in saved_records:
                for index, task in enumerate(tasks):
                    if task.get("task_id") == saved.get("task_id"):
                        tasks[index] = {**task, **saved}
                        results.append(deepcopy(tasks[index]))
                        break
                else:
                    tasks.append(saved)
                    results.append(deepcopy(saved))
            return tasks[-MAX_PUBLIC_TASKS:]

        if saved_records:
            update_json_file(self.path, [], update)
        return results

    def mutate_task(self, task_id: str, mutator: TaskMutator) -> bool:
        return bool(self._mutate("task_id", task_id, mutator, first_only=True))

    def mutate_tasks(self, task_ids: set[str], mutator: TaskMutator) -> None:
        if not task_ids:
            return

        def update(tasks):
            for index, task in enumerate(tasks):
                if task.get("task_id") not in task_ids:
                    continue
                record = deepcopy(task)
                if mutator(record):
                    tasks[index] = record
            return tasks

        update_json_file(self.path, [], update)

    def pending_cloud_releases(self, limit: int, exclude: set[str]) -> list[dict]:
        def select(tasks):
            pending = []
            for task in tasks:
                cloud = task.get("cloud") or {}
                instance = str(cloud.get("instance_id") or "")
                if (instance and instance not in exclude and cloud.get("release_requested_at")
                        and not cloud.get("released_at") and cloud.get("release_state") != "failed"):
                    pending.append(task)
                    if len(pending) >= limit:
                        break
            return pending

        return select_json_file(self.path, [], select)

    def mutate_job(self, job_id: str, mutator: TaskMutator) -> bool:
        return bool(self._mutate("job_id", job_id, mutator, first_only=True))

    def mutate_worker(self, worker_id: str, mutator: TaskMutator) -> int:
        return self._mutate("worker_id", worker_id, mutator)

    def transition(
        self,
        task_id: str,
        *,
        expected_statuses: set[str],
        status: str,
        fields: dict | None = None,
        remove_fields: set[str] | None = None,
    ) -> dict | None:
        """仅当当前状态符合预期时认领迁移；并发调用最多一个成功。"""
        transitioned = None
        changes = deepcopy(fields or {})
        removals = set(remove_fields or ())

        def update(tasks: list[dict]) -> list[dict]:
            nonlocal transitioned
            for task in tasks:
                if task.get("task_id") != task_id:
                    continue
                if str(task.get("status") or "") not in expected_statuses:
                    break
                task.update(changes)
                for field in removals:
                    task.pop(field, None)
                task["status"] = status
                transitioned = deepcopy(task)
                break
            return tasks

        update_json_file(self.path, [], update)
        return transitioned

    def _mutate(
        self,
        field: str,
        value: str,
        mutator: TaskMutator,
        *,
        first_only: bool = False,
    ) -> int:
        changed = 0

        def update(tasks: list[dict]) -> list[dict]:
            nonlocal changed
            for task in tasks:
                if task.get(field) != value:
                    continue
                if mutator(task) is not False:
                    changed += 1
                if first_only:
                    break
            return tasks

        update_json_file(self.path, [], update)
        return changed

    def remove(self, task_id: str) -> bool:
        removed = False

        def update(tasks: list[dict]) -> list[dict]:
            nonlocal removed
            kept = [
                task for task in tasks
                if task.get("task_id") != task_id
            ]
            removed = len(kept) != len(tasks)
            return kept

        update_json_file(self.path, [], update)
        return removed


class JsonPublicSessionRepository:
    """原子保存登录、活跃时间与账号标识规范化。"""

    def __init__(self, path: str, *, touch_write_interval: float = 60.0):
        self.path = path
        self.touch_write_interval = max(0.0, float(touch_write_interval))

    def put(self, session: dict) -> dict:
        return self.put_many([session])[0]

    def put_many(self, sessions_to_save: list[dict]) -> list[dict]:
        saved_sessions = [deepcopy(session) for session in sessions_to_save]
        merged_sessions: list[dict] = []

        def update(sessions: dict[str, dict]) -> dict[str, dict]:
            for saved in saved_sessions:
                merged_sessions.append(self._merge_session(sessions, saved))
            return sessions

        if saved_sessions:
            update_json_file(self.path, {}, update)
        return deepcopy(merged_sessions)

    @staticmethod
    def _merge_session(sessions: dict[str, dict], saved: dict) -> dict:
        token = str(saved.get("token") or "")
        account_id = canonical_account_id(
            str(saved.get("account_id") or ""),
            saved.get("uid") or 0,
        )
        saved["account_id"] = account_id
        previous: dict = {}
        obsolete_tokens: list[str] = []
        if account_id:
            for existing_token, existing in sessions.items():
                if not isinstance(existing, dict):
                    continue
                existing_account_id = canonical_account_id(
                    str(existing.get("account_id") or ""),
                    existing.get("uid") or 0,
                )
                if existing_account_id != account_id:
                    continue
                previous.update(existing)
                obsolete_tokens.append(existing_token)

        merged = {**previous, **saved}
        merged["token"] = token
        merged["account_id"] = account_id
        for obsolete_token in obsolete_tokens:
            sessions.pop(obsolete_token, None)
        sessions[token] = merged
        return deepcopy(merged)

    def touch(self, token: str, now: float | None = None) -> dict | None:
        current = select_json_file(
            self.path,
            {},
            lambda sessions: sessions.get(token),
        )
        if not isinstance(current, dict):
            return None
        canonical_id = canonical_account_id(
            str(current.get("account_id") or ""),
            current.get("uid") or 0,
        )
        touched_at = float(now if now is not None else time.time())
        touched = {**current, "account_id": canonical_id, "last_seen": touched_at}
        try:
            persisted_at = float(current.get("last_seen") or 0)
        except (TypeError, ValueError):
            persisted_at = 0.0
        should_write = (
            canonical_id != current.get("account_id")
            or touched_at - persisted_at >= self.touch_write_interval
        )
        if not should_write:
            return touched

        persisted = None

        def update(sessions: dict[str, dict]) -> tuple[dict[str, dict], bool]:
            nonlocal persisted
            session = sessions.get(token)
            if not isinstance(session, dict):
                return sessions, False
            latest = dict(session)
            latest_canonical_id = canonical_account_id(
                str(session.get("account_id") or ""),
                session.get("uid") or 0,
            )
            persisted = {
                **latest,
                "account_id": latest_canonical_id,
                "last_seen": touched_at,
            }
            sessions[token] = deepcopy(persisted)
            return sessions, True

        update_json_file_if_changed(self.path, {}, update)
        return persisted

    def revoke(self, token: str) -> bool:
        revoked = False

        def update(sessions: dict[str, dict]) -> dict[str, dict]:
            nonlocal revoked
            revoked = bool(token and sessions.pop(token, None))
            return sessions

        update_json_file(self.path, {}, update)
        return revoked


class PublicTaskRepository:
    """公开申请的稳定 interface；后端选择对调用方透明。"""

    def __new__(cls, path: str):
        if postgres_enabled():
            from .postgres_state_repository import PostgresPublicTaskRepository

            return PostgresPublicTaskRepository(path)
        return JsonPublicTaskRepository(path)


class PublicSessionRepository:
    """公开会话的稳定 interface；PostgreSQL 中以 token 哈希作为主键。"""

    def __new__(
        cls,
        path: str,
        *,
        touch_write_interval: float = 60.0,
    ):
        if postgres_enabled():
            from .postgres_state_repository import PostgresPublicSessionRepository

            return PostgresPublicSessionRepository(
                path,
                touch_write_interval=touch_write_interval,
            )
        return JsonPublicSessionRepository(
            path,
            touch_write_interval=touch_write_interval,
        )
