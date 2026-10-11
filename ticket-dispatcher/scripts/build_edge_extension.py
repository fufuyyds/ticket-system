#!/usr/bin/env python3
"""构建仅含扩展发布代码的 ZIP 和校验文件，原子替换下载产物。"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.browser_extension import extension_archive


def main() -> None:
    output = ROOT / "browser-extension" / "dist"
    output.mkdir(parents=True, exist_ok=True)
    payload = extension_archive(ROOT)
    digest = hashlib.sha256(payload).hexdigest()
    with tempfile.TemporaryDirectory(prefix="edge-build-", dir=output) as temporary:
        archive = Path(temporary) / "ticket-bilibili-edge.zip"
        archive.write_bytes(payload)
        checksum = Path(temporary) / "ticket-bilibili-edge.zip.sha256"
        checksum.write_text(digest + "  " + archive.name + "\n", encoding="ascii")
        os.replace(archive, output / archive.name)
        os.replace(checksum, output / checksum.name)
    print("Edge 扩展：" + str(output / "ticket-bilibili-edge.zip"))
    print("SHA-256：" + digest)


if __name__ == "__main__":
    main()
