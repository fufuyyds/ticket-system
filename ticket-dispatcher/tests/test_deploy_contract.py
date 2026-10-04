"""远程 Worker 部署契约。

这些检查不启动 systemd、不连接云服务，只验证发布到 Git 后的
脚本和文档能在 Linux Worker 上按照说明执行。
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
WORKER_SCRIPTS = (
    ROOT / "deploy/setup-worker.sh",
    ROOT / "deploy/install-worker.sh",
    ROOT / "deploy/redeploy-worker.sh",
    ROOT / "deploy/set-identity.sh",
)


def test_worker_scripts_are_linux_executables_with_valid_bash_syntax():
    for script in WORKER_SCRIPTS:
        payload = script.read_bytes()
        assert b"\r\n" not in payload, f"{script.name} 仍是 Windows CRLF 换行"
        assert script.stat().st_mode & 0o111, f"{script.name} 没有可执行权限"
        result = subprocess.run(
            ["bash", "-n", str(script)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr


def test_remote_setup_url_matches_the_real_repository_default_branch():
    setup = (ROOT / "deploy/setup-worker.sh").read_text(encoding="utf-8")
    readme = (ROOT / "deploy/README.md").read_text(encoding="utf-8")
    expected = (
        "https://raw.githubusercontent.com/Amicaly98/"
        "ticket-dispatcher/master/deploy/setup-worker.sh"
    )
    assert expected in setup
    assert expected in readme
    assert "/ticket-dispatcher/main/deploy/setup-worker.sh" not in setup
    assert "/ticket-dispatcher/main/deploy/setup-worker.sh" not in readme


def test_manual_worker_setup_reuses_the_canonical_installer():
    setup = (ROOT / "deploy/setup-worker.sh").read_text(encoding="utf-8")
    assert '"$INSTALL_DIR/deploy/install-worker.sh"' in setup
    assert "cat > /etc/systemd/system/ticket-worker.service" not in setup


def test_worker_paths_and_control_plane_role_are_documented_consistently():
    paths = (
        ROOT / "deploy/README.md",
        ROOT / "deploy/redeploy-worker.sh",
        ROOT / "docs/deploy_from_scratch.md",
        ROOT / "docs/worker_snapshot_init.md",
    )
    combined = "\n".join(path.read_text(encoding="utf-8") for path in paths)
    assert "/etc/ticket-scheduler" not in combined
    assert "/opt/ticket-scheduler" not in combined
    assert "API 控制机不需要安装 `ticket-worker.service`" in combined


def test_gateway_template_matches_the_two_site_https_boundary():
    nginx = (ROOT / "deploy/nginx-ticket-dispatcher.conf").read_text(encoding="utf-8")
    installer = (ROOT / "deploy/install-public-gateway.sh").read_text(encoding="utf-8")
    assert "listen 443 ssl http2 default_server;" in nginx
    assert "proxy_http_version 1.1;" in nginx
    assert "__TLS_CERTIFICATE__" in nginx
    assert "__TLS_CERTIFICATE_KEY__" in nginx
    assert "Strict-Transport-Security" in nginx
    assert "location ^~ /public/cloud/" in nginx
    assert "access_log off;" in nginx
    assert "/fnmdp" not in nginx
    assert "TLS_CERTIFICATE=" in installer
    assert "TLS_CERTIFICATE_KEY=" in installer
    assert "PUBLIC_CACHE_DIR=" in installer
    assert 'chown -R "$NGINX_USER:$NGINX_GROUP" "$PUBLIC_CACHE_DIR"' in installer
    assert "alias __STATIC_ROOT__/public/public.html;" in nginx
    assert "alias __STATIC_ROOT__/public/assets/;" in nginx
    assert "alias __STATIC_ROOT__/cpp/cpp.html;" in nginx
    assert "alias __STATIC_ROOT__/cpp/assets/;" in nginx
    assert "location ^~ /cpp/public/" in nginx
    assert "alias __STATIC_ROOT__/admin/assets/;" in nginx
    assert "alias __STATIC_ROOT__/admin/index.html;" in nginx
    assert "alias __STATIC_ROOT__/admin/console-redesign.html;" in nginx
    assert "gzip_static on;" in nginx
    assert "proxy_cache td_public_assets" not in nginx
    assert 'STATIC_SOURCE="${STATIC_SOURCE:-$REPO_DIR/dashboard/dist}"' in installer
    assert 'STATIC_ROOT="$STATIC_BASE/current"' in installer
    assert 'cp -a "$STATIC_SOURCE/cpp" "$STATIC_STAGE/cpp"' in installer
    assert 's|__STATIC_ROOT__|$STATIC_ROOT|g' in installer
    assert "include /etc/nginx/ticket-dispatcher-global.d/*.conf;" in nginx
    assert "include /etc/nginx/ticket-dispatcher-local.d/*.conf;" in nginx


def test_admin_websocket_routes_upgrade_without_logging_query_tickets():
    nginx = (ROOT / "deploy/nginx-ticket-dispatcher.conf").read_text(encoding="utf-8")

    main_ws = re.search(
        r"location \^~ __ADMIN_PREFIX__/api/ws \{(?P<body>.*?)\n    \}",
        nginx,
        re.DOTALL,
    )
    cpp_ws = re.search(
        r"location = __ADMIN_PREFIX__/api/cpp/admin/logs/ws \{(?P<body>.*?)\n    \}",
        nginx,
        re.DOTALL,
    )

    assert main_ws, "管理端事件 WebSocket 路由不存在"
    assert cpp_ws, "CPP 日志 WebSocket 没有独立 Upgrade 路由"
    for route in (main_ws, cpp_ws):
        body = route.group("body")
        assert "proxy_set_header Upgrade $http_upgrade;" in body
        assert 'proxy_set_header Connection "upgrade";' in body
        assert "access_log off;" in body


def test_cloud_archives_are_offloaded_to_internal_nginx_location():
    nginx = (ROOT / "deploy/nginx-ticket-dispatcher.conf").read_text(encoding="utf-8")
    installer = (ROOT / "deploy/install-public-gateway.sh").read_text(encoding="utf-8")

    assert "location ^~ /_ticket_cloud_packages/" in nginx
    assert "internal;" in nginx
    assert "alias __PUBLIC_CACHE_DIR__/cloud/;" in nginx
    assert "__PUBLIC_CACHE_DIR__" in installer


def test_health_watchdog_uses_liveness_with_debounce_and_cooldown():
    watchdog = (ROOT / "scripts/api-health-watchdog.sh").read_text(encoding="utf-8")
    timer = (ROOT / "deploy/ticket-dispatcher-healthcheck.timer").read_text(encoding="utf-8")

    assert "/livez" in watchdog
    assert 'failure_limit="${TICKET_DISPATCHER_HEALTH_FAILURE_LIMIT:-5}"' in watchdog
    assert 'restart_cooldown="${TICKET_DISPATCHER_HEALTH_RESTART_COOLDOWN:-600}"' in watchdog
    assert "flock" in watchdog
    assert "OnUnitActiveSec=10s" in timer


def test_health_watchdog_restarts_once_after_five_failures(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    calls = tmp_path / "systemctl-calls"
    (fake_bin / "curl").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    (fake_bin / "logger").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "systemctl").write_text(
        "#!/bin/sh\n"
        "if [ \"$1\" = is-active ]; then exit 0; fi\n"
        f"printf '%s\\n' \"$*\" >> {calls}\n",
        encoding="utf-8",
    )
    for command in ("curl", "logger", "systemctl"):
        (fake_bin / command).chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "TICKET_DISPATCHER_HEALTH_FAILURE_FILE": str(tmp_path / "failures"),
        "TICKET_DISPATCHER_HEALTH_RESTART_FILE": str(tmp_path / "last-restart"),
        "TICKET_DISPATCHER_HEALTH_LOCK_FILE": str(tmp_path / "lock"),
    }
    watchdog = ROOT / "scripts/api-health-watchdog.sh"

    for _ in range(10):
        result = subprocess.run(
            [str(watchdog)], env=env, capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stderr

    assert calls.read_text(encoding="utf-8").splitlines() == [
        "restart ticket-dispatcher.service"
    ]


def test_fail2ban_covers_admin_and_public_authorization_without_ws_ticket():
    admin_filter = (
        ROOT / "deploy/fail2ban/filter.d/ticket-dispatcher-auth-abuse.conf"
    ).read_text(encoding="utf-8")
    public_filter = (
        ROOT / "deploy/fail2ban/filter.d/ticket-dispatcher-public-auth-abuse.conf"
    ).read_text(encoding="utf-8")
    jail = (ROOT / "deploy/fail2ban/jail.d/ticket-dispatcher.conf").read_text(
        encoding="utf-8"
    )
    assert "/api/auth/" in admin_filter
    assert "(?:login|" in admin_filter
    assert "ws-ticket" not in admin_filter
    assert "/public/authorization/verify" in public_filter
    assert "[ticket-dispatcher-public-auth-abuse]" in jail


def _template_keys(path: Path) -> set[str]:
    keys = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"\s*#?\s*([A-Z][A-Z0-9_]*)=", line)
        if match:
            keys.add(match.group(1))
    return keys


def _runtime_environment_keys() -> set[str]:
    keys = set()
    helpers = {"_env", "_positive_env_int", "_bounded_env_int"}
    sources = [ROOT / "main.py", *sorted((ROOT / "src").rglob("*.py"))]
    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            first = node.args[0]
            if not isinstance(first, ast.Constant) or not isinstance(first.value, str):
                continue
            key = first.value
            if not re.fullmatch(r"[A-Z][A-Z0-9_]+", key):
                continue
            is_environment_read = isinstance(node.func, ast.Name) and node.func.id in helpers
            if isinstance(node.func, ast.Attribute):
                target = node.func.value
                is_environment_read |= (
                    isinstance(target, ast.Name)
                    and target.id == "os"
                    and node.func.attr == "getenv"
                )
                is_environment_read |= (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "os"
                    and target.attr == "environ"
                    and node.func.attr == "get"
                )
            if is_environment_read:
                keys.add(key)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Subscript) or not isinstance(node.slice, ast.Constant):
                continue
            target = node.value
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "os"
                and target.attr == "environ"
                and isinstance(node.slice.value, str)
            ):
                keys.add(node.slice.value)
    # Worker 离线依赖使用 Python 自带的 PYTHONPATH，不通过 os.environ.get 读取。
    keys.add("PYTHONPATH")
    return keys


def test_environment_templates_cover_every_runtime_parameter():
    documented = _template_keys(ROOT / "deploy/api.env.example") | _template_keys(
        ROOT / "deploy/worker.env.example"
    )
    assert _runtime_environment_keys() - documented == set()
    api_installer = (ROOT / "deploy/install-api-service.sh").read_text(encoding="utf-8")
    assert '"$REPO_DIR/deploy/api.env.example"' in api_installer


def test_api_installer_restarts_already_running_services():
    installer = (ROOT / "deploy/install-api-service.sh").read_text(encoding="utf-8")

    assert 'systemctl restart "$SERVICE_NAME"' in installer
    assert 'systemctl restart "${SERVICE_NAME}-provisioner.service"' in installer
    assert 'systemctl restart "${SERVICE_NAME}-cpp-provisioner.service"' in installer
    assert "ticket-dispatcher-cpp-provisioner.service" in installer
