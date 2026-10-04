"""公网入口高容量限流契约。"""

from src.rate_limit import PublicRateLimiter


def test_public_query_limit_allows_normal_burst_and_blocks_excess():
    limiter = PublicRateLimiter(
        window_seconds=60,
        default_limit=20,
        route_limits={"/public/tasks/query": 5},
    )

    decisions = [
        limiter.check("/public/tasks/query", "203.0.113.1", now=100.0)
        for _ in range(6)
    ]

    assert [decision.allowed for decision in decisions] == [
        True,
        True,
        True,
        True,
        True,
        False,
    ]
    assert decisions[-1].retry_after == 60


def test_rate_limit_isolated_by_client_and_route():
    limiter = PublicRateLimiter(
        window_seconds=60,
        default_limit=1,
        route_limits={"/public/tasks/query": 1},
    )

    assert limiter.check(
        "/public/tasks/query",
        "203.0.113.1",
        now=100.0,
    ).allowed
    assert limiter.check(
        "/public/tasks/query",
        "203.0.113.2",
        now=100.0,
    ).allowed
    assert limiter.check(
        "/public/bilibili/qr/poll",
        "203.0.113.1",
        now=100.0,
    ).allowed


def test_rate_limit_recovers_after_window():
    limiter = PublicRateLimiter(
        window_seconds=10,
        default_limit=1,
    )

    assert limiter.check("/public/tasks/query", "client", now=100.0).allowed
    assert not limiter.check(
        "/public/tasks/query",
        "client",
        now=109.9,
    ).allowed
    assert limiter.check(
        "/public/tasks/query",
        "client",
        now=110.0,
    ).allowed
