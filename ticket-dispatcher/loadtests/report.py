"""把 Locust CSV、阶段元数据和资源采样汇总成专业 Markdown 报告。"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


PHASE_ORDER = {name: index for index, name in enumerate(
    ("smoke", "baseline", "peak", "spike", "soak")
)}


def _number(row: dict, key: str) -> float:
    try:
        return float(row.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def _read_csv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _phase_summary(meta_path: Path) -> dict:
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    prefix = meta_path.with_name(meta_path.name.removesuffix(".meta.json"))
    stats = _read_csv(Path(f"{prefix}_stats.csv"))
    aggregated = next(
        (row for row in stats if row.get("Name") == "Aggregated"),
        stats[-1] if stats else {},
    )
    requests = int(_number(aggregated, "Request Count"))
    failures = int(_number(aggregated, "Failure Count"))
    fail_ratio = failures / requests if requests else 1.0
    p95 = _number(aggregated, "95%")
    p99 = _number(aggregated, "99%")
    thresholds = meta["thresholds"]
    passed = (
        requests > 0
        and fail_ratio <= thresholds["max_fail_ratio"]
        and p95 <= thresholds["max_p95_ms"]
        and p99 <= thresholds["max_p99_ms"]
        and int(meta.get("exit_code", 1)) == 0
    )
    endpoints = [
        row for row in stats
        if row.get("Name") and row.get("Name") != "Aggregated"
    ]
    endpoints.sort(key=lambda row: _number(row, "95%"), reverse=True)
    return {
        **meta,
        "requests": requests,
        "failures": failures,
        "fail_ratio": fail_ratio,
        "p50": _number(aggregated, "50%"),
        "p95": p95,
        "p99": p99,
        "rps": _number(aggregated, "Requests/s"),
        "passed": passed,
        "endpoints": endpoints,
    }


def build_report(results_dir: Path) -> Path:
    phases = [_phase_summary(path) for path in sorted(results_dir.glob("*.meta.json"))]
    phases.sort(key=lambda phase: PHASE_ORDER.get(phase["name"], len(PHASE_ORDER)))
    monitor = _read_csv(results_dir / "monitor.csv")
    health_failures = sum(1 for row in monitor if int(float(row.get("health_status") or 0)) != 200)
    max_rss = max((_number(row, "rss_mb") for row in monitor), default=0)
    max_fds = max((_number(row, "fds") for row in monitor), default=0)
    max_threads = max((_number(row, "threads") for row in monitor), default=0)
    cpu_rows = monitor[1:] if len(monitor) > 1 else monitor
    max_cpu = max((_number(row, "process_cpu_percent") for row in cpu_rows), default=0)
    health_p95 = 0.0
    recovery_path = results_dir / "recovery.json"
    recovery = (
        json.loads(recovery_path.read_text(encoding="utf-8"))
        if recovery_path.is_file()
        else {"recovered": None, "seconds": None, "attempts": 0}
    )
    capacity_path = results_dir / "runtime-capacity.json"
    runtime_capacity = (
        json.loads(capacity_path.read_text(encoding="utf-8"))
        if capacity_path.is_file()
        else None
    )
    health_values = sorted(_number(row, "health_ms") for row in monitor)
    if health_values:
        health_p95 = health_values[min(len(health_values) - 1, int(len(health_values) * 0.95))]
    overall = bool(phases) and all(phase["passed"] for phase in phases) and health_failures == 0

    lines = [
        "# ticket-dispatcher 并发压测报告",
        "",
        f"结论：**{'通过' if overall else '未通过'}**。",
        "",
        "## 阶段结果",
        "",
        "| 阶段 | 用户端 | 管理端 | 时长 | 请求 | 失败率 | P50 | P95 | P99 | RPS | 门禁 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for phase in phases:
        lines.append(
            "| {name} | {public_users} | {admin_users} | {duration_seconds}s | "
            "{requests} | {fail:.3%} | {p50:.0f}ms | {p95:.0f}ms | {p99:.0f}ms | "
            "{rps:.1f} | {gate} |".format(
                name=phase["name"], public_users=phase["public_users"],
                admin_users=phase["admin_users"], duration_seconds=phase["duration_seconds"],
                requests=phase["requests"], fail=phase["fail_ratio"],
                p50=phase["p50"], p95=phase["p95"], p99=phase["p99"],
                rps=phase["rps"], gate="通过" if phase["passed"] else "失败",
            )
        )
    lines.extend([
        "",
        "## 可用性与资源",
        "",
        f"- 独立健康探针失败：{health_failures}/{len(monitor)}；P95 {health_p95:.1f}ms。",
        f"- API 峰值 RSS：{max_rss:.1f} MB；峰值 FD：{max_fds:.0f}；峰值线程：{max_threads:.0f}。",
        f"- API 单进程采样 CPU 峰值：{max_cpu:.1f}%。",
        "- 卸载后恢复：{}。".format(
            (
                f"{recovery['seconds']:.1f} 秒内连续 3 次健康"
                if recovery.get("recovered")
                else (
                    f"{recovery.get('seconds', 0):.1f} 秒观察窗内未恢复"
                    if recovery.get("recovered") is False
                    else "本次旧结果未采集"
                )
            )
        ),
        *(
            [
                "- 本机容量计划：CPU {cpu_count} 核，API/上游/状态线程 "
                "{api_threads}/{public_upstream_workers}/{public_state_workers}，"
                "PostgreSQL 连接 {state_pool_connections}。".format(**runtime_capacity)
            ]
            if runtime_capacity
            else []
        ),
        "",
        "## 各阶段最慢接口（按 P95）",
        "",
    ])
    for phase in phases:
        lines.extend([
            f"### {phase['name']}",
            "",
            "| 请求 | 次数 | 失败 | P95 | P99 |",
            "|---|---:|---:|---:|---:|",
        ])
        for row in phase["endpoints"][:12]:
            lines.append(
                f"| {row.get('Name', '')} | {int(_number(row, 'Request Count'))} | "
                f"{int(_number(row, 'Failure Count'))} | {_number(row, '95%'):.0f}ms | "
                f"{_number(row, '99%'):.0f}ms |"
            )
        lines.append("")
    lines.extend([
        "## 判定门槛",
        "",
        "- 总请求失败率 ≤ 1%，全局 P95 ≤ 3 秒、P99 ≤ 8 秒。",
        "- 页面、授权、登录、WebSocket 等关键入口失败率 ≤ 0.1%，P95 ≤ 2 秒。",
        "- 提交、修改、手工创建/拒绝等关键写请求失败率 ≤ 1%，P95 ≤ 5 秒。",
        "- 独立 `/healthz` 探针必须全程成功；任何阶段 Locust 门禁失败即总体失败。",
        "",
        "## 测试边界",
        "",
        "隔离模式通过本地 Nginx 承担静态资源和反向代理，并执行真实 FastAPI 鉴权、权限过滤、"
        "Cookie 绑定、WebSocket 及所选状态 Adapter；B 站、极验与阿里云不会被真实调用。"
        "云实例创建、真实短信到达率、"
        "B 站风控和公网多地域链路需在独立预发布环境另行验证。",
        "",
    ])
    report_path = results_dir / "report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    (results_dir / "summary.json").write_text(
        json.dumps({
            "passed": overall,
            "health_failures": health_failures,
            "max_rss_mb": max_rss,
            "max_fds": max_fds,
            "max_threads": max_threads,
            "max_cpu_percent": max_cpu,
            "runtime_capacity": runtime_capacity,
            "recovery": recovery,
            "phases": [{key: value for key, value in phase.items() if key != "endpoints"} for phase in phases],
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return report_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results_dir", type=Path)
    args = parser.parse_args()
    print(build_report(args.results_dir.resolve()))


if __name__ == "__main__":
    main()
