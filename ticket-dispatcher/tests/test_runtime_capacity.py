from __future__ import annotations

from src.runtime_capacity import RuntimeCapacityPlan


GIB = 1024 ** 3


def test_four_core_eight_gib_capacity_plan_is_the_supported_baseline():
    plan = RuntimeCapacityPlan.for_host(
        cpu_count=4,
        memory_bytes=8 * GIB,
        environ={},
    )

    assert plan.api_threads == 32
    assert plan.public_upstream_workers == 32
    assert plan.public_state_workers == 32
    assert plan.state_pool_connections == 16
    assert plan.bilibili_upstream_concurrency == 24
    assert plan.public_inflight_per_lane == 64


def test_capacity_plan_scales_down_on_the_current_two_core_class():
    plan = RuntimeCapacityPlan.for_host(
        cpu_count=2,
        memory_bytes=4 * GIB,
        environ={},
    )

    assert plan.api_threads == 16
    assert plan.public_upstream_workers == 20
    assert plan.public_state_workers == 16
    assert plan.state_pool_connections == 12
    assert plan.bilibili_upstream_concurrency == 20
    assert plan.public_inflight_per_lane == 40


def test_capacity_plan_honors_bounded_operator_overrides():
    plan = RuntimeCapacityPlan.for_host(
        cpu_count=4,
        memory_bytes=8 * GIB,
        environ={
            "API_THREAD_POOL_SIZE": "48",
            "PUBLIC_UPSTREAM_WORKERS": "20",
            "PUBLIC_STATE_WORKERS": "24",
            "PUBLIC_BILIBILI_REQUEST_CONCURRENCY": "40",
            "TICKET_STATE_POOL_SIZE": "20",
        },
    )

    assert plan.api_threads == 48
    assert plan.public_upstream_workers == 20
    assert plan.public_state_workers == 24
    assert plan.state_pool_connections == 20
    # 外呼并发不能超过承载它的执行 lane，避免用阻塞线程等待另一层信号量。
    assert plan.bilibili_upstream_concurrency == 20
    assert plan.public_inflight_per_lane == 48


def test_invalid_or_excessive_overrides_fall_back_to_safe_hard_limits():
    plan = RuntimeCapacityPlan.for_host(
        cpu_count=4,
        memory_bytes=8 * GIB,
        environ={
            "API_THREAD_POOL_SIZE": "invalid",
            "PUBLIC_UPSTREAM_WORKERS": "9999",
            "PUBLIC_STATE_WORKERS": "0",
            "TICKET_STATE_POOL_SIZE": "9999",
        },
    )

    assert plan.api_threads == 32
    assert plan.public_upstream_workers == 64
    assert plan.public_state_workers == 32
    assert plan.state_pool_connections == 64
