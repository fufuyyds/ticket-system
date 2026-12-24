"""执行真实启动脚本中的 Python 下载片段，复现网关拒绝默认 urllib 标识。"""
from __future__ import annotations

import io
import re
import sys
import tarfile
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from src.cloud import AliyunConfig, _package_download_block, _worker_bootstrap_script, local_bootstrap_script


WORKER_AGENT = "Ticket-Dispatcher-Worker/1.0"
BOOTSTRAP_URL = "https://example.test/public/cloud/bootstrap/test-token.sh"


def _run_first_python(script, monkeypatch, *arguments):
    """只执行嵌入的 Python，避免触碰真实 systemd、安装目录和云资源。"""
    code = re.search(r"<<'PY'[^\n]*\n(.*?)\nPY", script, re.S)
    assert code is not None
    monkeypatch.setattr(sys, "argv", ["-", *map(str, arguments)])
    try:
        exec(compile(code[1], "<cloud-bootstrap>", "exec"), {})
    except SystemExit as exc:
        assert exc.code == 0


def _protected_gateway(monkeypatch, payload, *, ranges=True):
    requests = []

    class Response(io.BytesIO):
        def __init__(self, content, *, status=200, headers=None):
            super().__init__(content)
            self.status = status
            self.headers = headers or {}

    def open_request(request, timeout):
        request = request if isinstance(request, urllib.request.Request) else urllib.request.Request(request)
        if request.get_header("User-agent") != WORKER_AGENT:
            raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, io.BytesIO(b"error code: 1010"))
        requests.append(request)
        requested_range = request.get_header("Range")
        if ranges and requested_range:
            start, end = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", requested_range).groups())
            return Response(payload[start:end + 1], status=206, headers={"Content-Range": f"bytes {start}-{end}/{len(payload)}"})
        return Response(payload)

    monkeypatch.setattr(urllib.request, "urlopen", open_request)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    return requests


@pytest.mark.parametrize("program", ["biliticket", "cppticket"])
def test_preloaded_worker_can_download_source_through_protected_gateway(monkeypatch, program):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w:gz") as archive:
        entry = tarfile.TarInfo("ticket-dispatcher/main.py")
        entry.size = 4
        archive.addfile(entry, io.BytesIO(b"pass"))
    requests = _protected_gateway(monkeypatch, payload.getvalue())
    extracted = []
    monkeypatch.setattr(tarfile.TarFile, "extractall", lambda archive, path: extracted.extend(archive.getnames()))
    config = AliyunConfig("test", "test", bootstrap_url=BOOTSTRAP_URL, biliticket_image_id="image-bili", cppticket_image_id="image-cpp")

    _run_first_python(_worker_bootstrap_script(config, "test-worker", program), monkeypatch, "https://example.test/public/cloud/source/test-token.tar.gz")

    assert extracted == ["ticket-dispatcher/main.py"]
    assert len(requests) == 1


@pytest.mark.parametrize("program", ["bhyg", "biliticket", "cppticket"])
def test_worker_can_download_bootstrap_through_protected_gateway(monkeypatch, program):
    payload = b"#!/bin/sh\nexit 0\n"
    _protected_gateway(monkeypatch, payload)
    config = AliyunConfig("test", "test", bootstrap_url=BOOTSTRAP_URL)
    output = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=output))

    _run_first_python(_worker_bootstrap_script(config, "test-worker", program), monkeypatch, BOOTSTRAP_URL)

    assert output.getvalue() == payload


@pytest.mark.parametrize("parts,ranges", [(1, True), (4, True), (4, False)])
def test_worker_package_downloads_and_range_fallback_identify_the_worker(monkeypatch, tmp_path, parts, ranges):
    payload = b"worker-package-data" * 30
    requests = _protected_gateway(monkeypatch, payload, ranges=ranges)
    destination = tmp_path / "worker.tar.xz"
    url = "https://example.test/public/cloud/package/test-token.tar.xz"

    _run_first_python(_package_download_block(url, str(destination), parts), monkeypatch, url, destination, parts)

    assert destination.read_bytes() == payload
    assert len(requests) == (parts + 1 if parts > 1 and ranges else 2 if parts > 1 else 1)
    assert not list(tmp_path.glob("*.part*"))


def test_bootstrap_stage_report_reaches_protected_gateway(monkeypatch):
    requests = _protected_gateway(monkeypatch, b"{}")
    script = local_bootstrap_script("test-token", "https://example.test", "biliticket", "test-worker")

    _run_first_python(script, monkeypatch, "https://example.test/public/cloud/report/test-token?worker_id=test-worker", "package_downloaded")

    assert len(requests) == 1
    assert requests[0].full_url.endswith("&stage=package_downloaded")
