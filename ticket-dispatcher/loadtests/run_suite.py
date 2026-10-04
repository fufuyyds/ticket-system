"""安全编排隔离/外部压测阶段、监控和报告。"""
from __future__ import annotations

import argparse
import json
import os
import signal
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from .report import build_report
from .safety import MARKER_NAME, TARGET_ACK, assert_external_target_authorized
from .gateway import local_gateway_config
from src.runtime_capacity import RuntimeCapacityPlan


ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Phase:
    name: str
    public_users: int
    admin_users: int
    spawn_rate: float
    duration_seconds: int


PHASES = {
    "smoke": Phase("smoke", 5, 1, 3, 30),
    "baseline": Phase("baseline", 100, 5, 20, 180),
    "peak": Phase("peak", 500, 20, 35, 600),
    "spike": Phase("spike", 500, 20, 520, 180),
    "soak": Phase("soak", 300, 15, 20, 3600),
}
PROFILE_PHASES = {
    "smoke": ["smoke"],
    "baseline": ["baseline"],
    "peak": ["peak"],
    "spike": ["spike"],
    "soak": ["soak"],
    "full": ["smoke", "baseline", "peak", "spike", "soak"],
}


def phases_for_profile(
    profile: str,
    *,
    soak_seconds: int | None = None,
) -> list[Phase]:
    phases = [PHASES[name] for name in PROFILE_PHASES[profile]]
    if soak_seconds is None:
        return phases
    return [
        replace(phase, duration_seconds=max(60, int(soak_seconds)))
        if phase.name == "soak"
        else phase
        for phase in phases
    ]
THRESHOLDS = {
    "max_fail_ratio": 0.01,
    "max_p95_ms": 3000,
    "max_p99_ms": 8000,
    "critical_fail_ratio": 0.001,
    "critical_p95_ms": 2000,
    "write_p95_ms": 5000,
}


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_health(url: str, timeout: float = 45) -> None:
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:  # noqa: S310
                if response.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001
            last_error = exc
        time.sleep(0.25)
    raise RuntimeError(f"服务健康检查超时: {last_error}")


def _start_isolated_postgres() -> tuple[str, str]:
    """启动一次性 PostgreSQL 容器，避免压测数据接触生产数据库。"""
    port = _free_port()
    name = f"ticket-loadtest-pg-{os.getpid()}-{port}"
    password = "load-test-postgres-only"
    completed = subprocess.run([
        "docker", "run", "--rm", "-d",
        "--name", name,
        "--shm-size", "256m",
        "--tmpfs", "/var/lib/postgresql/data:rw,size=1g",
        "-e", "POSTGRES_USER=ticket_loadtest",
        "-e", f"POSTGRES_PASSWORD={password}",
        "-e", "POSTGRES_DB=ticket_loadtest",
        "-p", f"127.0.0.1:{port}:5432",
        "postgres:16-alpine",
    ], cwd=ROOT, check=False, capture_output=True, text=True)
    if completed.returncode != 0:
        raise RuntimeError(
            "无法启动隔离 PostgreSQL 容器: " + completed.stderr.strip()
        )
    url = (
        f"postgresql://ticket_loadtest:{password}@127.0.0.1:{port}/ticket_loadtest"
    )
    deadline = time.monotonic() + 60
    last_error = None
    while time.monotonic() < deadline:
        try:
            import psycopg

            with psycopg.connect(url, connect_timeout=2) as connection:
                connection.execute("SELECT 1").fetchone()
            return name, url
        except Exception as exc:  # noqa: BLE001
            last_error = exc
        time.sleep(0.5)
    subprocess.run(["docker", "stop", name], cwd=ROOT, check=False)
    raise RuntimeError(f"隔离 PostgreSQL 启动超时: {last_error}")


def _stop_isolated_postgres(name: str) -> None:
    if not name:
        return
    subprocess.run(
        ["docker", "stop", "--time", "5", name],
        cwd=ROOT,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _measure_recovery(url: str, timeout: float = 60) -> dict:
    started = time.monotonic()
    deadline = started + timeout
    consecutive = 0
    attempts = 0
    while time.monotonic() < deadline:
        attempts += 1
        try:
            with urllib.request.urlopen(url, timeout=3) as response:  # noqa: S310
                healthy = response.status == 200
                response.read()
        except Exception:  # noqa: BLE001
            healthy = False
        consecutive = consecutive + 1 if healthy else 0
        if consecutive >= 3:
            return {
                "recovered": True,
                "seconds": round(time.monotonic() - started, 3),
                "attempts": attempts,
            }
        time.sleep(1)
    return {
        "recovered": False,
        "seconds": round(time.monotonic() - started, 3),
        "attempts": attempts,
    }


def _terminate(proc: subprocess.Popen | None) -> None:
    if not proc or proc.poll() is not None:
        return
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3)


def cleanup_runtime_dir(runtime_dir: Path | None) -> None:
    """只清理本编排器创建且仍带安全标记的临时目录。"""
    if runtime_dir is None:
        return
    runtime_dir = runtime_dir.resolve()
    marker = runtime_dir / "config" / MARKER_NAME
    if not runtime_dir.name.startswith("ticket-loadtest-") or not marker.is_file():
        return
    shutil.rmtree(runtime_dir)


def _run_phase(
    phase: Phase,
    host: str,
    manifest: Path,
    results_dir: Path,
    upstream_mode: str,
    state_backend: str,
) -> int:
    prefix = results_dir / phase.name
    env = os.environ.copy()
    env.update({
        "LOADTEST_MANIFEST": str(manifest),
        "LOADTEST_PUBLIC_USERS": str(phase.public_users),
        "LOADTEST_ADMIN_USERS": str(phase.admin_users),
        "LOADTEST_UPSTREAM_MODE": upstream_mode,
        "LOADTEST_DIRECT_STATIC_MAP": "0",
        "LOADTEST_MAX_FAIL_RATIO": str(THRESHOLDS["max_fail_ratio"]),
        "LOADTEST_MAX_P95_MS": str(THRESHOLDS["max_p95_ms"]),
        "LOADTEST_MAX_P99_MS": str(THRESHOLDS["max_p99_ms"]),
        "LOADTEST_CRITICAL_FAIL_RATIO": str(THRESHOLDS["critical_fail_ratio"]),
        "LOADTEST_CRITICAL_P95_MS": str(THRESHOLDS["critical_p95_ms"]),
        "LOADTEST_WRITE_P95_MS": str(THRESHOLDS["write_p95_ms"]),
        "NO_PROXY": "*",
        "no_proxy": "*",
    })
    command = [
        sys.executable,
        "-m",
        "locust",
        "-f",
        str(ROOT / "loadtests" / "locustfile.py"),
        "--headless",
        "--host",
        host,
        "--users",
        str(phase.public_users + phase.admin_users),
        "--spawn-rate",
        str(phase.spawn_rate),
        "--run-time",
        f"{phase.duration_seconds}s",
        "--stop-timeout",
        "10",
        "--csv",
        str(prefix),
        "--csv-full-history",
        "--only-summary",
    ]
    print(
        f"\n=== {phase.name}: {phase.public_users} 用户端 + "
        f"{phase.admin_users} 管理端，{phase.duration_seconds}s ===",
        flush=True,
    )
    completed = subprocess.run(command, cwd=ROOT, env=env, check=False)
    meta = {
        "name": phase.name,
        "host": host,
        "public_users": phase.public_users,
        "admin_users": phase.admin_users,
        "spawn_rate": phase.spawn_rate,
        "duration_seconds": phase.duration_seconds,
        "exit_code": completed.returncode,
        "state_backend": state_backend,
        "thresholds": THRESHOLDS,
    }
    Path(f"{prefix}.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return completed.returncode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILE_PHASES, default="smoke")
    parser.add_argument("--host", help="外部压测环境地址；省略时自动启动本机隔离服务")
    parser.add_argument("--manifest", type=Path, help="外部环境对应的压测数据清单")
    parser.add_argument("--target-ack", default="")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--upstream-mode", choices=("mock", "session"))
    parser.add_argument(
        "--state-backend",
        choices=("file", "postgres"),
        default="file",
        help="隔离模式高频状态后端；postgres 自动使用一次性容器",
    )
    parser.add_argument(
        "--soak-seconds",
        type=int,
        help="覆盖 soak 时长；完整快速回归使用 600，正式稳定性验收保持 3600",
    )
    args = parser.parse_args()

    if args.soak_seconds is not None and args.soak_seconds < 60:
        parser.error("--soak-seconds 不能少于 60")
    phases = phases_for_profile(args.profile, soak_seconds=args.soak_seconds)
    max_public = max(phase.public_users for phase in phases)
    max_admin = max(phase.admin_users for phase in phases)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    results_dir = (args.output_dir or ROOT / "loadtests" / "results" / timestamp).resolve()
    results_dir.mkdir(parents=True, exist_ok=True)

    server = None
    gateway = None
    monitor = None
    server_log_handle = None
    gateway_log_handle = None
    runtime_dir = None
    postgres_container = ""
    state_backend = args.state_backend if not args.host else "external"
    if args.host:
        assert_external_target_authorized(args.host, args.target_ack)
        if not args.manifest or not args.manifest.is_file():
            parser.error("外部环境必须提供 --manifest")
        host = args.host.rstrip("/")
        manifest = args.manifest.resolve()
        upstream_mode = args.upstream_mode or "session"
        server_pid = 0
    else:
        runtime_dir = Path(tempfile.mkdtemp(prefix="ticket-loadtest-"))
        config_dir = runtime_dir / "config"
        subprocess.run([
            sys.executable,
            "-m",
            "loadtests.prepare_env",
            "--config-dir",
            str(config_dir),
            "--public-users",
            str(max_public),
            "--admin-users",
            str(max_admin),
        ], cwd=ROOT, check=True)
        manifest = config_dir / "loadtest-manifest.json"
        api_port = _free_port()
        gateway_port = _free_port()
        api_host = f"http://127.0.0.1:{api_port}"
        host = f"http://127.0.0.1:{gateway_port}"
        upstream_mode = args.upstream_mode or "mock"
        state_database_url = ""
        if state_backend == "postgres":
            postgres_container, state_database_url = _start_isolated_postgres()
            migration_env = os.environ.copy()
            migration_env["TICKET_STATE_DATABASE_URL"] = state_database_url
            try:
                subprocess.run([
                    sys.executable,
                    str(ROOT / "scripts" / "migrate_runtime_state.py"),
                    "import",
                    "--config-dir",
                    str(config_dir),
                    "--backup-root",
                    str(runtime_dir / "backups"),
                ], cwd=ROOT, env=migration_env, check=True)
            except Exception:
                _stop_isolated_postgres(postgres_container)
                raise
        # 本机隔离压测按实际 CPU/内存生成预算，不能继承生产环境文件中的旧调参；
        # 否则 2 核诊断机会被硬塞入 128/64/64 个线程而失去参考价值。
        capacity_plan = RuntimeCapacityPlan.for_current_host(environ={})
        (results_dir / "runtime-capacity.json").write_text(
            json.dumps(capacity_plan.as_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        env = os.environ.copy()
        env.update({
            "TICKET_DISPATCHER_CONFIG_DIR": str(config_dir),
            "TICKET_STATE_BACKEND": state_backend,
            "LOAD_TEST_ALLOW_MOCKS": "1",
            "LOAD_TEST_UPSTREAM_DELAY": "0.08",
            "ADMIN_AUTH_COOKIE_SECURE": "0",
            "ADMIN_AUTH_SECRET": "load-test-secret-not-for-production-0123456789",
            "DRYRUN": "1",
            "API_THREAD_POOL_SIZE": str(capacity_plan.api_threads),
            "PUBLIC_UPSTREAM_WORKERS": str(capacity_plan.public_upstream_workers),
            "PUBLIC_STATE_WORKERS": str(capacity_plan.public_state_workers),
            "PUBLIC_BILIBILI_REQUEST_CONCURRENCY": str(
                capacity_plan.bilibili_upstream_concurrency
            ),
            "NO_PROXY": "*",
            "no_proxy": "*",
        })
        if state_database_url:
            env["TICKET_STATE_DATABASE_URL"] = state_database_url
            env["TICKET_STATE_POOL_SIZE"] = str(
                capacity_plan.state_pool_connections
            )
        env.pop("REDIS_HOST", None)
        server_log_handle = (results_dir / "server.log").open("w", encoding="utf-8")
        server = subprocess.Popen([
            sys.executable,
            "-m",
            "uvicorn",
            "loadtests.mock_server:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(api_port),
            "--backlog",
            "4096",
            "--timeout-keep-alive",
            "30",
        ], cwd=ROOT, env=env, stdout=server_log_handle, stderr=subprocess.STDOUT)
        server_pid = server.pid
        try:
            _wait_health(f"{api_host}/healthz")
            gateway_config = runtime_dir / "nginx-loadtest.conf"
            gateway_config.write_text(
                local_gateway_config(
                    api_port=api_port,
                    gateway_port=gateway_port,
                    runtime_dir=runtime_dir,
                    results_dir=results_dir,
                ),
                encoding="utf-8",
            )
            subprocess.run([
                "nginx", "-t", "-p", str(runtime_dir), "-c", str(gateway_config),
            ], cwd=ROOT, check=True, capture_output=True, text=True)
            gateway_log_handle = (results_dir / "gateway-process.log").open(
                "w", encoding="utf-8"
            )
            gateway = subprocess.Popen([
                "nginx",
                "-p", str(runtime_dir),
                "-c", str(gateway_config),
                "-g", "daemon off;",
            ], cwd=ROOT, stdout=gateway_log_handle, stderr=subprocess.STDOUT)
            _wait_health(f"{host}/healthz")
        except Exception:
            _terminate(gateway)
            _terminate(server)
            server_log_handle.close()
            if gateway_log_handle:
                gateway_log_handle.close()
            _stop_isolated_postgres(postgres_container)
            cleanup_runtime_dir(runtime_dir)
            raise

    monitor = subprocess.Popen([
        sys.executable,
        "-m",
        "loadtests.monitor",
        "--pid",
        str(server_pid),
        "--url",
        f"{host}/healthz",
        "--output",
        str(results_dir / "monitor.csv"),
    ], cwd=ROOT)

    exit_codes = []
    try:
        for phase in phases:
            exit_codes.append(
                _run_phase(
                    phase,
                    host,
                    manifest,
                    results_dir,
                    upstream_mode,
                    state_backend,
                )
            )
        recovery = _measure_recovery(f"{host}/healthz")
        (results_dir / "recovery.json").write_text(
            json.dumps(recovery, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    finally:
        _terminate(monitor)
        _terminate(gateway)
        _terminate(server)
        if server_log_handle:
            server_log_handle.close()
        if gateway_log_handle:
            gateway_log_handle.close()
        _stop_isolated_postgres(postgres_container)
        cleanup_runtime_dir(runtime_dir)

    report = build_report(results_dir)
    print(f"\n报告：{report}")
    summary = json.loads((results_dir / "summary.json").read_text(encoding="utf-8"))
    if any(exit_codes) or not summary.get("passed"):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
