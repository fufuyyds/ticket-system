"""测试 fixtures。"""
import pytest

from src.bus import InMemoryBus
from src.clock import FakeClock
from src.driver import register_driver
from src.driver.dryrun import DryRunDriver


register_driver("other", DryRunDriver)
register_driver("test_driver", DryRunDriver)


@pytest.fixture
def fake_clock():
    return FakeClock(1_000_000.0)


@pytest.fixture
def mem_bus():
    return InMemoryBus()
