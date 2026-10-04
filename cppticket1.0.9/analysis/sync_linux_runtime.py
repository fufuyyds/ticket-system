#!/usr/bin/env python3
"""从 cppticket 1.0.9 Linux 单文件包同步正式运行核心。"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "cppticket-1.0.9-local-linux-amd64"
OUTPUT_DIR = Path(__file__).resolve().parent / "reverse-current" / "linux"

WRAPPER_SHA256 = "7c9322430afc7a4cdff82fe590e22535d68c3a0606d73131a55ed5c500d12286"
BLOCKER_WINDOW_SIZE = 27_574_256
BLOCKER_SIZE = 16_432
CORE_SIZE = 27_557_824
BLOCKER_SHA256 = "1da13dfd19f2b5105715a5e9f56e9b5b07a367e6407002343c810cde99f17f99"
CORE_SHA256 = "8ff7ec3068dce50a4e5ae2eec7c3e6e60214fdbb1fb129e16d3593b165f371c3"


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def atomic_write(path: Path, payload: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary_name, mode)
        os.replace(temporary_name, path)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def main() -> None:
    wrapper = SOURCE.read_bytes()
    if sha256(wrapper) != WRAPPER_SHA256:
        raise RuntimeError("cppticket Linux 单文件包哈希不匹配")

    blocker = wrapper[-BLOCKER_WINDOW_SIZE:][:BLOCKER_SIZE]
    core = wrapper[-CORE_SIZE:]
    if not blocker.startswith(b"\x7fELF") or sha256(blocker) != BLOCKER_SHA256:
        raise RuntimeError("作者域名拦截库提取或哈希校验失败")
    if not core.startswith(b"\x7fELF") or sha256(core) != CORE_SHA256:
        raise RuntimeError("cppticket 运行核心提取或哈希校验失败")

    outputs = (
        (OUTPUT_DIR / "author_domain_block.so", blocker, 0o555),
        (OUTPUT_DIR / "cpp.bin", core, 0o755),
    )
    for path, payload, mode in outputs:
        atomic_write(path, payload, mode)
        print(f"synced: {path}")
        print(f"sha256: {sha256(payload)}")


if __name__ == "__main__":
    main()
