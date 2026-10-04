"""PostgreSQL contracts for high-frequency administrator runtime writes."""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from src.postgres_admin_runtime import PostgresAdminRuntimeState
from src.postgres_state_repository import close_state_pool


pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL"),
    reason="requires TEST_POSTGRES_URL",
)


@pytest.fixture(autouse=True)
def clean_runtime(monkeypatch):
    monkeypatch.setenv("TICKET_STATE_BACKEND", "postgres")
    monkeypatch.setenv("TICKET_STATE_DATABASE_URL", os.environ.get("TEST_POSTGRES_URL", ""))
    close_state_pool()
    state = PostgresAdminRuntimeState()
    state.truncate_for_test()
    yield
    close_state_pool()


def test_presence_heartbeats_for_twenty_admins_write_concurrently():
    state = PostgresAdminRuntimeState()
    with ThreadPoolExecutor(max_workers=20) as executor:
        list(executor.map(
            lambda index: state.update_presence(
                index + 1, f"client-{index:08d}", 1_800_000_000, 1_800_000_045
            ),
            range(20),
        ))
    presence = state.list_presence()
    assert len(presence) == 20
    assert all(value["active_until"] == 1_800_000_045 for value in presence.values())


def test_authorization_failure_increment_is_atomic():
    state = PostgresAdminRuntimeState()
    with ThreadPoolExecutor(max_workers=20) as executor:
        rows = list(executor.map(
            lambda _index: state.record_failure(
                "client-hash", now=1_800_000_000, window_seconds=900,
                failure_limit=5, lock_seconds=900,
            ),
            range(20),
        ))
    assert max(row["failed_count"] for row in rows) == 20
    assert state.get_failure("client-hash")["failed_count"] == 20

