"""按主机资源统一计算 API 的线程、队列和数据库连接预算。

这个 module 的 interface 只暴露一份不可变计划。调用方无需分别猜测 AnyIO、
公开上游、状态持久化和 PostgreSQL 应该开多少并发，也不会在多个位置形成彼此
矛盾的默认值。生产仍可通过已有环境变量显式覆盖，但所有覆盖都有硬上限。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from collections.abc import Mapping


GIB = 1024 ** 3


def _positive_override(
    environ: Mapping[str, str],
    name: str,
    default: int,
    *,
    hard_limit: int,
) -> int:
    raw = environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    if value <= 0:
        return default
    return min(value, hard_limit)


def _host_cpu_count() -> int:
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, int(os.cpu_count() or 1))


def _host_memory_bytes() -> int:
    physical = int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
    try:
        raw_limit = open("/sys/fs/cgroup/memory.max", encoding="ascii").read().strip()
        cgroup_limit = int(raw_limit) if raw_limit != "max" else 0
    except (OSError, ValueError):
        cgroup_limit = 0
    return min(physical, cgroup_limit) if cgroup_limit > 0 else physical


@dataclass(frozen=True)
class RuntimeCapacityPlan:
    """单 API 进程的并发预算；4 vCPU / 8 GiB 是支持基线。"""

    cpu_count: int
    memory_bytes: int
    resource_units: int
    api_threads: int
    public_upstream_workers: int
    public_state_workers: int
    public_inflight_per_lane: int
    bilibili_upstream_concurrency: int
    state_pool_connections: int
    cloud_provision_workers: int

    @classmethod
    def for_current_host(
        cls,
        environ: Mapping[str, str] | None = None,
    ) -> "RuntimeCapacityPlan":
        return cls.for_host(
            cpu_count=_host_cpu_count(),
            memory_bytes=_host_memory_bytes(),
            environ=os.environ if environ is None else environ,
        )

    @classmethod
    def for_host(
        cls,
        *,
        cpu_count: int,
        memory_bytes: int,
        environ: Mapping[str, str],
    ) -> "RuntimeCapacityPlan":
        cpu_count = max(1, int(cpu_count))
        memory_bytes = max(GIB, int(memory_bytes))
        # 云主机标称 4 GiB 通常只向系统呈现约 3.6 GiB；按每 1.5 GiB
        # 最多承载一个资源单元，既识别 2C4G，也避免小内存高核机器过量开线程。
        memory_units = max(1, memory_bytes // (3 * GIB // 2))
        units = max(1, min(cpu_count, int(memory_units)))

        api_threads = _positive_override(
            environ,
            "API_THREAD_POOL_SIZE",
            units * 8,
            hard_limit=256,
        )
        public_upstream_workers = _positive_override(
            environ,
            "PUBLIC_UPSTREAM_WORKERS",
            max(20, units * 8),
            hard_limit=64,
        )
        public_state_workers = _positive_override(
            environ,
            "PUBLIC_STATE_WORKERS",
            max(16, units * 8),
            hard_limit=64,
        )
        state_pool_connections = _positive_override(
            environ,
            "TICKET_STATE_POOL_SIZE",
            max(12, units * 4),
            hard_limit=64,
        )
        requested_bilibili = _positive_override(
            environ,
            "PUBLIC_BILIBILI_REQUEST_CONCURRENCY",
            max(20, units * 6),
            hard_limit=32,
        )
        bilibili_upstream_concurrency = min(
            requested_bilibili,
            public_upstream_workers,
        )
        cloud_provision_workers = _positive_override(
            environ,
            "CLOUD_PROVISION_CONCURRENCY",
            30,
            hard_limit=64,
        )

        return cls(
            cpu_count=cpu_count,
            memory_bytes=memory_bytes,
            resource_units=units,
            api_threads=api_threads,
            public_upstream_workers=public_upstream_workers,
            public_state_workers=public_state_workers,
            public_inflight_per_lane=max(
                public_upstream_workers,
                public_state_workers,
            ) * 2,
            bilibili_upstream_concurrency=bilibili_upstream_concurrency,
            state_pool_connections=state_pool_connections,
            cloud_provision_workers=cloud_provision_workers,
        )

    def as_dict(self) -> dict[str, int]:
        return asdict(self)
