"""压测安全边界：隔离目录标记与外部目标确认。"""
from __future__ import annotations

import os
from pathlib import Path


MARKER_NAME = ".ticket-dispatcher-loadtest"
TARGET_ACK = "I_HAVE_AUTHORIZATION"


def production_config_dir() -> Path:
    return (Path(__file__).resolve().parents[1] / "config").resolve()


def assert_isolated_config(config_dir: str | os.PathLike[str]) -> Path:
    path = Path(config_dir).expanduser().resolve()
    if path == production_config_dir():
        raise RuntimeError("拒绝把压测替身或压测数据指向生产 config 目录")
    marker = path / MARKER_NAME
    if not marker.is_file():
        raise RuntimeError(f"压测配置目录缺少安全标记: {marker}")
    return path


def assert_external_target_authorized(host: str, acknowledgement: str) -> None:
    lowered = str(host or "").lower()
    local = lowered.startswith("http://127.0.0.1") or lowered.startswith(
        "http://localhost"
    )
    if not local and acknowledgement != TARGET_ACK:
        raise RuntimeError(
            "外部目标必须显式传入 --target-ack I_HAVE_AUTHORIZATION；"
            "请只对已获授权的压测环境发压"
        )
