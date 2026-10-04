import threading
import time

from src.request_gate import RequestGate


def test_request_gate_coalesces_same_key_concurrent_loads():
    gate = RequestGate(max_concurrency=4, acquire_timeout=1.0)
    barrier = threading.Barrier(12)
    calls = 0
    calls_lock = threading.Lock()
    results = []

    def loader():
        nonlocal calls
        with calls_lock:
            calls += 1
        time.sleep(0.03)
        return {"name": "event"}

    def run():
        barrier.wait()
        results.append(gate.get("project-1", loader, ttl=3.0))

    threads = [threading.Thread(target=run) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert calls == 1
    assert results == [{"name": "event"}] * 12


def test_request_gate_returns_copy_instead_of_mutable_cache_value():
    gate = RequestGate(max_concurrency=1)
    first = gate.get("project-1", lambda: {"screens": []}, ttl=3.0)
    first["screens"].append("changed")

    assert gate.get("project-1", lambda: None, ttl=3.0) == {"screens": []}
