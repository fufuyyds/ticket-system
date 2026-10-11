"""网页向 Edge 扩展传递加密登录资料，扩展无需访问后台。"""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path
import re
import secrets
import time
import zipfile

from Crypto.Cipher import AES, PKCS1_OAEP
from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA


CAPSULE_AAD = b"ticket-bilibili-edge/v1"
ARCHIVE_FILES = (
    "manifest.json", "background.js", "bridge-config.js", "capsule.js",
    "browser-session.js", "README.md",
    "icons/16.png", "icons/32.png", "icons/48.png", "icons/128.png",
)


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def encrypt_extension_launch(
    payload: dict, *, public_key: str, challenge: str, now: float | None = None,
) -> dict:
    """仅向该次握手的扩展公钥加密；不向网页返回 Cookie 明文。"""
    if not isinstance(challenge, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", challenge):
        raise ValueError("扩展握手已失效，请重新点击打开图标")
    if not isinstance(public_key, str) or len(public_key) > 2048:
        raise ValueError("扩展公钥无效，请重新加载扩展")
    try:
        key = RSA.import_key(base64.b64decode(public_key, validate=True))
    except (ValueError, TypeError):
        raise ValueError("扩展公钥无效，请重新加载扩展") from None
    if key.has_private() or not 2048 <= key.size_in_bits() <= 4096:
        raise ValueError("扩展公钥规格无效，请重新加载扩展")
    issued_at = time.time() if now is None else float(now)
    content = {
        **payload, "version": 1, "challenge": challenge,
        "issued_at": int(issued_at * 1000), "expires_at": int((issued_at + 60) * 1000),
    }
    raw = json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > 128 * 1024:
        raise ValueError("账号登录资料过大，请重新登录后重试")
    secret = secrets.token_bytes(32)
    nonce = secrets.token_bytes(12)
    cipher = AES.new(secret, AES.MODE_GCM, nonce=nonce, mac_len=16)
    cipher.update(CAPSULE_AAD)
    encrypted, tag = cipher.encrypt_and_digest(raw)
    wrapped = PKCS1_OAEP.new(key, hashAlgo=SHA256).encrypt(secret)
    return {
        "version": 1, "algorithm": "RSA-OAEP-256+A256GCM",
        "wrapped_key": _encode(wrapped), "iv": _encode(nonce),
        "ciphertext": _encode(encrypted + tag),
    }


def extension_archive(root: str | Path) -> bytes:
    """只打包明确列出的发布文件，排除测试、缓存及所有本机资料。"""
    directory = Path(root) / "browser-extension" / "edge"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in ARCHIVE_FILES:
            path = directory / name
            if not path.is_file():
                raise FileNotFoundError("Edge 扩展发布文件不完整")
            archive.writestr("ticket-bilibili-edge/" + name, path.read_bytes())
    return output.getvalue()
