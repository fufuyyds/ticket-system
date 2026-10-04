"""采集 API 进程资源与独立健康探针，输出 CSV。"""
from __future__ import annotations

import argparse
import csv
import os
import time
import urllib.error
import urllib.request
from pathlib import Path


def _proc_metrics(pid: int) -> tuple[int, int, int, int]:
    if pid <= 0:
        return 0, 0, 0, 0
    status = Path(f"/proc/{pid}/status")
    stat = Path(f"/proc/{pid}/stat")
    if not status.is_file() or not stat.is_file():
        return 0, 0, 0, 0
    values = {}
    for line in status.read_text(encoding="utf-8").splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            values[key] = value.strip()
    rss_kb = int((values.get("VmRSS", "0 kB").split() or [0])[0])
    threads = int(values.get("Threads", "0"))
    fields = stat.read_text(encoding="utf-8").split()
    cpu_ticks = int(fields[13]) + int(fields[14])
    try:
        fds = len(list(Path(f"/proc/{pid}/fd").iterdir()))
    except OSError:
        fds = 0
    return rss_kb, threads, fds, cpu_ticks


def _health(url: str) -> tuple[int, float]:
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=3) as response:  # noqa: S310
            status = int(response.status)
            response.read()
    except (OSError, urllib.error.URLError):
        status = 0
    return status, (time.perf_counter() - started) * 1000


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, default=0)
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--interval", type=float, default=1.0)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    clock_ticks = int(os.sysconf(os.sysconf_names["SC_CLK_TCK"]))
    previous_at = time.monotonic()
    previous_ticks = _proc_metrics(args.pid)[3]
    first_sample = True
    with args.output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "timestamp", "health_status", "health_ms", "rss_mb",
            "threads", "fds", "process_cpu_percent",
        ])
        while True:
            started = time.monotonic()
            status, health_ms = _health(args.url)
            rss_kb, threads, fds, cpu_ticks = _proc_metrics(args.pid)
            elapsed = max(0.001, started - previous_at)
            cpu_percent = (
                0.0
                if first_sample
                else max(0.0, (cpu_ticks - previous_ticks) / clock_ticks / elapsed * 100)
            )
            writer.writerow([
                f"{time.time():.3f}", status, f"{health_ms:.3f}",
                f"{rss_kb / 1024:.3f}", threads, fds, f"{cpu_percent:.3f}",
            ])
            handle.flush()
            previous_at = started
            previous_ticks = cpu_ticks
            first_sample = False
            time.sleep(max(0.05, args.interval - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
