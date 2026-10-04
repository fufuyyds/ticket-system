"""Small JSON file helpers for runtime state.

These helpers intentionally keep the same forgiving behavior the API used
before: missing or invalid JSON files return the caller-provided default.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from collections.abc import Callable
from copy import deepcopy
from typing import TypeVar

T = TypeVar("T")
_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[str, threading.RLock] = {}
_CACHE: dict[str, tuple[tuple[int, int] | None, object]] = {}


def _path_lock(path: str) -> threading.RLock:
    normalized = os.path.abspath(path)
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(normalized, threading.RLock())


def _file_signature(path: str) -> tuple[int, int] | None:
    try:
        stat = os.stat(path)
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _cached_value_unlocked(path: str, default: T):
    normalized = os.path.abspath(path)
    signature = _file_signature(normalized)
    cached = _CACHE.get(normalized)
    if cached and cached[0] == signature:
        return cached[1]

    loaded = deepcopy(default)
    if signature is not None:
        try:
            with open(normalized, "r", encoding="utf-8") as f:
                loaded = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            loaded = deepcopy(default)
            signature = _file_signature(normalized)
    _CACHE[normalized] = (signature, deepcopy(loaded))
    return _CACHE[normalized][1]


def _load_unlocked(path: str, default: T) -> T:
    return deepcopy(_cached_value_unlocked(path, default))


def _save_unlocked(path: str, data) -> None:
    normalized = os.path.abspath(path)
    directory = os.path.dirname(normalized)
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=f".{os.path.basename(normalized)}.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            compact = os.path.basename(normalized) in {
                "public_tasks.json",
                "public_sessions.json",
            }
            json.dump(
                data,
                stream,
                ensure_ascii=False,
                indent=None if compact else 2,
                separators=(",", ":") if compact else None,
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, normalized)
        _CACHE[normalized] = (_file_signature(normalized), deepcopy(data))
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def load_json_file(path: str, default: T) -> T:
    with _path_lock(path):
        return _load_unlocked(path, default)


def save_json_file(path: str, data) -> None:
    with _path_lock(path):
        _save_unlocked(path, data)


def select_json_file(path: str, default: T, selector: Callable[[T], object]):
    """在缓存快照上只读筛选，仅复制筛选结果。"""
    with _path_lock(path):
        selected = selector(_cached_value_unlocked(path, default))
        return deepcopy(selected)


def update_json_file(path: str, default: T, updater: Callable[[T], T]) -> T:
    """在同一把路径锁内完成读取、修改和原子替换。"""
    with _path_lock(path):
        updated = updater(_load_unlocked(path, default))
        _save_unlocked(path, updated)
        return updated


def update_json_file_if_changed(
    path: str,
    default: T,
    updater: Callable[[T], tuple[T, bool]],
) -> T:
    """在同一把路径锁内更新，仅在内容确实变化时执行磁盘替换。"""
    with _path_lock(path):
        updated, changed = updater(_load_unlocked(path, default))
        if changed:
            _save_unlocked(path, updated)
        return updated
