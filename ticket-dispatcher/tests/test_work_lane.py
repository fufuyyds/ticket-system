from __future__ import annotations

import asyncio
import threading

import pytest

from src.work_lane import BlockingWorkLane, WorkLaneBusy


def test_work_lane_caps_inflight_work_and_reports_rejection():
    async def scenario():
        lane = BlockingWorkLane(
            "public-state",
            max_workers=2,
            max_inflight=2,
            acquire_timeout=0.03,
        )
        started = threading.Barrier(3)
        release = threading.Event()

        def blocked(value):
            started.wait(timeout=1)
            release.wait(timeout=1)
            return value

        first = asyncio.create_task(lane.run(blocked, 1))
        second = asyncio.create_task(lane.run(blocked, 2))
        await asyncio.to_thread(started.wait, 1)

        with pytest.raises(WorkLaneBusy, match="public-state"):
            await lane.run(blocked, 3)

        release.set()
        assert await asyncio.gather(first, second) == [1, 2]
        snapshot = lane.snapshot()
        assert snapshot == {
            "name": "public-state",
            "max_workers": 2,
            "max_inflight": 2,
            "inflight": 0,
            "active": 0,
            "accepted": 2,
            "completed": 2,
            "failed": 0,
            "rejected": 1,
            "peak_inflight": 2,
            "closed": False,
        }
        lane.close()
        assert lane.snapshot()["closed"] is True

    asyncio.run(scenario())


def test_work_lane_records_callable_failures_without_leaking_capacity():
    async def scenario():
        lane = BlockingWorkLane("upstream", max_workers=1, max_inflight=1)

        def fail():
            raise ValueError("boom")

        with pytest.raises(ValueError, match="boom"):
            await lane.run(fail)
        assert await lane.run(lambda: "recovered") == "recovered"
        snapshot = lane.snapshot()
        assert snapshot["failed"] == 1
        assert snapshot["completed"] == 1
        assert snapshot["inflight"] == 0
        lane.close()

    asyncio.run(scenario())
