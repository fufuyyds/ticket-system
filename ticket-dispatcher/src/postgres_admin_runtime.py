"""High-frequency administrator runtime state stored in PostgreSQL."""
from __future__ import annotations

import threading

from .postgres_state_repository import _pool
from .state_backend import state_database_url


_SCHEMA_LOCK = threading.Lock()
_SCHEMA_READY: set[str] = set()


class PostgresAdminRuntimeState:
    """Presence leases and public authorization throttling without SQLite locks."""

    def __init__(self):
        self._ensure_schema()

    @staticmethod
    def _ensure_schema() -> None:
        url = state_database_url()
        if url in _SCHEMA_READY:
            return
        with _SCHEMA_LOCK:
            if url in _SCHEMA_READY:
                return
            with _pool().connection() as connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS runtime_admin_web_presence (
                        user_id BIGINT NOT NULL,
                        client_id TEXT NOT NULL,
                        last_seen_at BIGINT NOT NULL,
                        active_until BIGINT NOT NULL DEFAULT 0,
                        PRIMARY KEY (user_id, client_id)
                    );
                    CREATE INDEX IF NOT EXISTS idx_runtime_admin_presence_active
                        ON runtime_admin_web_presence(user_id, active_until);
                    CREATE TABLE IF NOT EXISTS runtime_public_authorization_failures (
                        client_hash TEXT PRIMARY KEY,
                        failed_count BIGINT NOT NULL DEFAULT 0,
                        window_started BIGINT NOT NULL,
                        locked_until BIGINT,
                        updated_at BIGINT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_runtime_public_auth_updated
                        ON runtime_public_authorization_failures(updated_at);
                """)
            _SCHEMA_READY.add(url)

    def update_presence(
        self,
        user_id: int,
        client_id: str,
        last_seen_at: int,
        active_until: int,
        *,
        retention_seconds: int | None = None,
    ) -> None:
        with _pool().connection() as connection, connection.transaction():
            connection.execute(
                """
                INSERT INTO runtime_admin_web_presence
                    (user_id,client_id,last_seen_at,active_until)
                VALUES (%s,%s,%s,%s)
                ON CONFLICT (user_id,client_id) DO UPDATE SET
                    last_seen_at=EXCLUDED.last_seen_at,
                    active_until=EXCLUDED.active_until
                """,
                (int(user_id), str(client_id), int(last_seen_at), int(active_until)),
            )
            if retention_seconds is not None:
                connection.execute(
                    """
                    DELETE FROM runtime_admin_web_presence
                    WHERE active_until < %s AND last_seen_at < %s
                    """,
                    (int(last_seen_at), int(last_seen_at) - int(retention_seconds)),
                )

    def list_presence(self) -> dict[int, dict[str, int]]:
        with _pool().connection() as connection:
            rows = connection.execute("""
                SELECT user_id,MAX(last_seen_at) AS last_seen_at,
                       MAX(active_until) AS active_until
                FROM runtime_admin_web_presence
                GROUP BY user_id
            """).fetchall()
        return {
            int(row["user_id"]): {
                "last_seen_at": int(row["last_seen_at"] or 0),
                "active_until": int(row["active_until"] or 0),
            }
            for row in rows
        }

    def cleanup_failures(self, before: int) -> None:
        with _pool().connection() as connection:
            connection.execute(
                "DELETE FROM runtime_public_authorization_failures WHERE updated_at < %s",
                (int(before),),
            )

    def get_failure(self, client_hash: str) -> dict | None:
        with _pool().connection() as connection:
            row = connection.execute(
                """
                SELECT client_hash,failed_count,window_started,locked_until,updated_at
                FROM runtime_public_authorization_failures WHERE client_hash=%s
                """,
                (str(client_hash),),
            ).fetchone()
        return dict(row) if row else None

    def delete_failure(self, client_hash: str) -> None:
        with _pool().connection() as connection:
            connection.execute(
                "DELETE FROM runtime_public_authorization_failures WHERE client_hash=%s",
                (str(client_hash),),
            )

    def record_failure(
        self,
        client_hash: str,
        *,
        now: int,
        window_seconds: int,
        failure_limit: int,
        lock_seconds: int,
    ) -> dict:
        # One UPSERT statement makes the missing-row race atomic too: concurrent
        # first failures cannot all overwrite the counter with one.
        with _pool().connection() as connection:
            saved = connection.execute(
                """
                INSERT INTO runtime_public_authorization_failures AS failures
                    (client_hash,failed_count,window_started,locked_until,updated_at)
                VALUES (%s,1,%s,NULL,%s)
                ON CONFLICT (client_hash) DO UPDATE SET
                    failed_count=CASE
                        WHEN failures.window_started + %s <= EXCLUDED.updated_at THEN 1
                        ELSE failures.failed_count + 1
                    END,
                    window_started=CASE
                        WHEN failures.window_started + %s <= EXCLUDED.updated_at
                        THEN EXCLUDED.updated_at ELSE failures.window_started
                    END,
                    locked_until=CASE
                        WHEN (CASE
                            WHEN failures.window_started + %s <= EXCLUDED.updated_at THEN 1
                            ELSE failures.failed_count + 1
                        END) >= %s
                        THEN EXCLUDED.updated_at + %s ELSE NULL
                    END,
                    updated_at=EXCLUDED.updated_at
                RETURNING client_hash,failed_count,window_started,locked_until,updated_at
                """,
                (
                    str(client_hash), int(now), int(now),
                    int(window_seconds), int(window_seconds), int(window_seconds),
                    int(failure_limit), int(lock_seconds),
                ),
            ).fetchone()
        return dict(saved)

    def truncate_for_test(self) -> None:
        with _pool().connection() as connection:
            connection.execute(
                "TRUNCATE runtime_public_authorization_failures,"
                "runtime_admin_web_presence"
            )
