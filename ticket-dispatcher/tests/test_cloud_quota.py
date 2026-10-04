from src.cloud_quota import SharedRunInstancesRateLimiter


def test_shared_limiter_coordinates_two_process_adapters(tmp_path):
    now = [0.0]
    waits = []
    path = str(tmp_path / "quota.json")

    def wait(seconds):
        waits.append(seconds)
        now[0] += seconds

    first = SharedRunInstancesRateLimiter(
        3, state_path=path, clock=lambda: now[0], wait=wait,
    )
    second = SharedRunInstancesRateLimiter(
        3, state_path=path, clock=lambda: now[0], wait=wait,
    )

    first.acquire()
    second.acquire()
    first.acquire()
    second.acquire()

    assert waits == [60.0]
    assert now[0] == 60.0


def test_throttling_state_is_shared_and_recovers_after_two_minutes(tmp_path):
    now = [10.0]
    path = str(tmp_path / "quota.json")
    first = SharedRunInstancesRateLimiter(
        95, throttled_limit=80, recovery_seconds=120,
        state_path=path, clock=lambda: now[0],
    )
    second = SharedRunInstancesRateLimiter(
        95, throttled_limit=80, recovery_seconds=120,
        state_path=path, clock=lambda: now[0],
    )

    first.notify_throttled()
    assert second.current_limit() == 80
    now[0] = 130.0
    assert second.current_limit() == 95
