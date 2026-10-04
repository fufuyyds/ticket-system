import csv
import json
from pathlib import Path

import pytest

from loadtests.prepare_env import prepare
from loadtests.gateway import local_gateway_config
from loadtests.report import build_report
from loadtests.run_suite import (
    PHASES,
    THRESHOLDS,
    cleanup_runtime_dir,
    phases_for_profile,
)
from loadtests.safety import MARKER_NAME, assert_isolated_config, production_config_dir


def test_prepare_env_builds_role_scoped_accounts_and_session_mapping(tmp_path):
    config_dir = tmp_path / "load-config"
    manifest_path = prepare(config_dir, public_users=8, admin_users=3, reset=False)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sessions = json.loads((config_dir / "public_sessions.json").read_text(encoding="utf-8"))
    accounts = json.loads((config_dir / "accounts.yaml").read_text(encoding="utf-8"))["accounts"]

    assert (config_dir / MARKER_NAME).is_file()
    assert len(manifest["public_users"]) == 8
    assert len(manifest["admins"]) == 3
    assert len(sessions) == 8
    assert all(token == session["token"] for token, session in sessions.items())
    assert len(accounts) == 8 + 3
    assert {item["owner_admin_id"] for item in accounts} == {
        item["id"] for item in manifest["admins"]
    }
    assert not {
        item["seed_account_id"] for item in manifest["admins"]
    } & {
        item["account_id"] for item in manifest["public_users"]
    }
    assert manifest["admins"][0]["role"] == "super_admin"
    assert all(len(item["authorization_code"]) >= 6 for item in manifest["admins"])


def test_loadtest_safety_refuses_production_and_unmarked_directories(tmp_path):
    with pytest.raises(RuntimeError, match="生产 config"):
        assert_isolated_config(production_config_dir())
    unmarked = tmp_path / "unmarked"
    unmarked.mkdir()
    with pytest.raises(RuntimeError, match="安全标记"):
        assert_isolated_config(unmarked)


def test_runtime_cleanup_only_removes_marked_loadtest_directories(tmp_path):
    marked = tmp_path / "ticket-loadtest-marked"
    (marked / "config").mkdir(parents=True)
    (marked / "config" / MARKER_NAME).write_text("isolated\n", encoding="utf-8")
    cleanup_runtime_dir(marked)
    assert not marked.exists()

    unmarked = tmp_path / "ticket-loadtest-unmarked"
    unmarked.mkdir()
    cleanup_runtime_dir(unmarked)
    assert unmarked.is_dir()


def test_peak_profile_is_exactly_500_public_and_20_admin_users():
    peak = PHASES["peak"]
    assert (peak.public_users, peak.admin_users) == (500, 20)
    assert peak.spawn_rate >= 520 / 15
    assert peak.duration_seconds >= 10 * 60
    assert THRESHOLDS == {
        "max_fail_ratio": 0.01,
        "max_p95_ms": 3000,
        "max_p99_ms": 8000,
        "critical_fail_ratio": 0.001,
        "critical_p95_ms": 2000,
        "write_p95_ms": 5000,
    }


def test_full_profile_can_keep_the_requested_ten_minute_soak():
    phases = phases_for_profile("full", soak_seconds=600)

    assert [phase.name for phase in phases] == [
        "smoke", "baseline", "peak", "spike", "soak"
    ]
    assert phases[-1].duration_seconds == 600


def test_local_gateway_offloads_static_files_and_preserves_websocket_upgrade(tmp_path):
    config = local_gateway_config(
        api_port=18000,
        gateway_port=18080,
        runtime_dir=tmp_path / "runtime",
        results_dir=tmp_path / "results",
    )

    assert "listen 127.0.0.1:18080" in config
    assert "proxy_pass http://127.0.0.1:18000" in config
    assert "location ^~ /bilibili/assets/" in config
    assert "dashboard/dist/public/assets/" in config
    assert "location ^~ /ticket-fufu/assets/" in config
    assert "dashboard/dist/admin/assets/" in config
    assert "proxy_set_header Upgrade $http_upgrade;" in config
    assert 'proxy_set_header Connection "upgrade";' in config
    assert "proxy_set_header X-Real-IP $http_x_real_ip;" in config


def test_report_fails_when_health_probe_fails(tmp_path):
    prefix = tmp_path / "smoke"
    Path(f"{prefix}.meta.json").write_text(json.dumps({
        "name": "smoke",
        "host": "http://127.0.0.1",
        "public_users": 5,
        "admin_users": 1,
        "spawn_rate": 3,
        "duration_seconds": 30,
        "exit_code": 0,
        "thresholds": THRESHOLDS,
    }), encoding="utf-8")
    with Path(f"{prefix}_stats.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "Name", "Request Count", "Failure Count", "50%", "95%", "99%", "Requests/s",
        ])
        writer.writeheader()
        writer.writerow({
            "Name": "Aggregated", "Request Count": 100, "Failure Count": 0,
            "50%": 20, "95%": 100, "99%": 200, "Requests/s": 10,
        })
    with (tmp_path / "monitor.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "health_status", "health_ms", "rss_mb", "threads", "fds", "process_cpu_percent",
        ])
        writer.writeheader()
        writer.writerow({
            "health_status": 503, "health_ms": 10, "rss_mb": 100,
            "threads": 10, "fds": 20, "process_cpu_percent": 30,
        })
    (tmp_path / "runtime-capacity.json").write_text(json.dumps({
        "cpu_count": 4,
        "memory_bytes": 8 * 1024 ** 3,
        "api_threads": 32,
        "public_upstream_workers": 20,
        "public_state_workers": 16,
        "state_pool_connections": 16,
    }), encoding="utf-8")

    build_report(tmp_path)

    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["passed"] is False
    assert summary["health_failures"] == 1
    assert summary["max_threads"] == 10
    assert summary["max_cpu_percent"] == 30
    assert summary["runtime_capacity"]["cpu_count"] == 4


def test_report_keeps_the_user_journey_phase_order(tmp_path):
    for name in ("spike", "smoke", "soak", "peak", "baseline"):
        prefix = tmp_path / name
        Path(f"{prefix}.meta.json").write_text(json.dumps({
            "name": name,
            "host": "http://127.0.0.1",
            "public_users": 1,
            "admin_users": 0,
            "spawn_rate": 1,
            "duration_seconds": 1,
            "exit_code": 0,
            "thresholds": THRESHOLDS,
        }), encoding="utf-8")
        with Path(f"{prefix}_stats.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=[
                "Name", "Request Count", "Failure Count", "50%", "95%", "99%", "Requests/s",
            ])
            writer.writeheader()
            writer.writerow({
                "Name": "Aggregated", "Request Count": 1, "Failure Count": 0,
                "50%": 1, "95%": 1, "99%": 1, "Requests/s": 1,
            })

    build_report(tmp_path)

    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert [phase["name"] for phase in summary["phases"]] == [
        "smoke", "baseline", "peak", "spike", "soak",
    ]
