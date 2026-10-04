#!/usr/bin/env python3
"""Migrate lock-prone SQLite runtime tables to PostgreSQL.

Run while the API service is stopped so no write can land between the final
SQLite read and the PostgreSQL cutover. The operation is idempotent.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


AUDIT_TABLES = (
    "attempts",
    "results",
    "worker_events",
    "operation_events",
    "audit_applications",
    "worker_logs",
    "audit_meta",
    "order_status_history",
)


def _sqlite_rows(path: Path, table: str) -> tuple[list[str], list[tuple]]:
    if not path.exists():
        return [], []
    connection = sqlite3.connect(str(path))
    try:
        columns = [
            str(row[1])
            for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
        ]
        if not columns:
            return [], []
        quoted = ",".join(f'"{column}"' for column in columns)
        rows = connection.execute(f'SELECT {quoted} FROM "{table}"').fetchall()
        return columns, rows
    finally:
        connection.close()


def _postgres_columns(connection, table: str) -> list[str]:
    rows = connection.execute(
        """
        SELECT column_name FROM information_schema.columns
        WHERE table_schema=current_schema() AND table_name=%s
        ORDER BY ordinal_position
        """,
        (table,),
    ).fetchall()
    return [str(row["column_name"]) for row in rows]


def _primary_key_columns(connection, table: str) -> list[str]:
    rows = connection.execute(
        """
        SELECT a.attname AS column_name
        FROM pg_index i
        JOIN pg_attribute a
          ON a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey)
        WHERE i.indrelid=%s::regclass AND i.indisprimary
        ORDER BY array_position(i.indkey,a.attnum)
        """,
        (table,),
    ).fetchall()
    return [str(row["column_name"]) for row in rows]


def migrate_audit_database(sqlite_path: Path) -> dict[str, int]:
    from psycopg import sql
    from src.postgres_state_repository import _pool
    from src.postgres_store import PostgresStore

    PostgresStore()
    counts: dict[str, int] = {}
    with _pool().connection() as connection, connection.transaction():
        for table in AUDIT_TABLES:
            sqlite_columns, rows = _sqlite_rows(sqlite_path, table)
            pg_columns = set(_postgres_columns(connection, table))
            columns = [column for column in sqlite_columns if column in pg_columns]
            if not columns:
                counts[table] = 0
                continue
            indexes = [sqlite_columns.index(column) for column in columns]
            values = [tuple(row[index] for index in indexes) for row in rows]
            primary_key = _primary_key_columns(connection, table)
            updates = [column for column in columns if column not in primary_key]
            query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                sql.Identifier(table),
                sql.SQL(",").join(map(sql.Identifier, columns)),
                sql.SQL(",").join(sql.Placeholder() for _ in columns),
            )
            if primary_key:
                if updates:
                    query += sql.SQL(" ON CONFLICT ({}) DO UPDATE SET {}").format(
                        sql.SQL(",").join(map(sql.Identifier, primary_key)),
                        sql.SQL(",").join(
                            sql.SQL("{}=EXCLUDED.{}").format(
                                sql.Identifier(column), sql.Identifier(column)
                            )
                            for column in updates
                        ),
                    )
                else:
                    query += sql.SQL(" ON CONFLICT ({}) DO NOTHING").format(
                        sql.SQL(",").join(map(sql.Identifier, primary_key))
                    )
            if values:
                with connection.cursor() as cursor:
                    cursor.executemany(query, values)
            if "id" in columns:
                connection.execute(
                    sql.SQL(
                        "SELECT setval(pg_get_serial_sequence({},'id'),"
                        "GREATEST(COALESCE(MAX(id),1),1),MAX(id) IS NOT NULL) FROM {}"
                    ).format(sql.Literal(table), sql.Identifier(table))
                )
            counts[table] = len(values)
    return counts


def migrate_admin_runtime(sqlite_path: Path) -> dict[str, int]:
    from src.postgres_admin_runtime import PostgresAdminRuntimeState
    from src.postgres_state_repository import _pool

    PostgresAdminRuntimeState()
    presence_columns, presence_rows = _sqlite_rows(sqlite_path, "admin_web_presence")
    failure_columns, failure_rows = _sqlite_rows(
        sqlite_path, "public_authorization_failures"
    )
    with _pool().connection() as connection, connection.transaction():
        if presence_rows:
            index = {name: presence_columns.index(name) for name in presence_columns}
            with connection.cursor() as cursor:
                cursor.executemany("""
                INSERT INTO runtime_admin_web_presence
                    (user_id,client_id,last_seen_at,active_until)
                VALUES (%s,%s,%s,%s)
                ON CONFLICT (user_id,client_id) DO UPDATE SET
                    last_seen_at=EXCLUDED.last_seen_at,
                    active_until=EXCLUDED.active_until
                """,
                [tuple(row[index[name]] for name in (
                    "user_id", "client_id", "last_seen_at", "active_until"
                )) for row in presence_rows],
                )
        if failure_rows:
            index = {name: failure_columns.index(name) for name in failure_columns}
            with connection.cursor() as cursor:
                cursor.executemany("""
                INSERT INTO runtime_public_authorization_failures
                    (client_hash,failed_count,window_started,locked_until,updated_at)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT (client_hash) DO UPDATE SET
                    failed_count=EXCLUDED.failed_count,
                    window_started=EXCLUDED.window_started,
                    locked_until=EXCLUDED.locked_until,
                    updated_at=EXCLUDED.updated_at
                """,
                [tuple(row[index[name]] for name in (
                    "client_hash", "failed_count", "window_started",
                    "locked_until", "updated_at"
                )) for row in failure_rows],
                )
    return {
        "admin_web_presence": len(presence_rows),
        "public_authorization_failures": len(failure_rows),
    }


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", default=os.environ.get("TICKET_STATE_DATABASE_URL", ""))
    parser.add_argument(
        "--scheduler-db", type=Path, default=ROOT / "config" / "scheduler.db"
    )
    parser.add_argument(
        "--admin-auth-db", type=Path, default=ROOT / "config" / "admin_auth.db"
    )
    return parser.parse_args()


def main() -> int:
    args = _args()
    if not args.database_url:
        raise SystemExit("缺少 --database-url 或 TICKET_STATE_DATABASE_URL")
    os.environ["TICKET_STATE_BACKEND"] = "postgres"
    os.environ["TICKET_STATE_DATABASE_URL"] = args.database_url
    audit = migrate_audit_database(args.scheduler_db)
    admin = migrate_admin_runtime(args.admin_auth_db)
    print("audit=" + ",".join(f"{key}:{value}" for key, value in audit.items()))
    print("admin_runtime=" + ",".join(f"{key}:{value}" for key, value in admin.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
