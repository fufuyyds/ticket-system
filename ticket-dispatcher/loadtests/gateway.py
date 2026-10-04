"""隔离压测使用的本地 Nginx 网关配置。"""
from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _nginx_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "\\\\").replace('"', '\\"')


def local_gateway_config(
    *,
    api_port: int,
    gateway_port: int,
    runtime_dir: Path,
    results_dir: Path,
) -> str:
    """生成与生产静态/反代职责一致的单进程本地网关。"""
    runtime_dir = runtime_dir.resolve()
    results_dir = results_dir.resolve()
    public_dist = ROOT / "dashboard" / "dist" / "public"
    admin_dist = ROOT / "dashboard" / "dist" / "admin"
    return f"""
worker_processes 1;
user root;
pid "{_nginx_path(runtime_dir / 'nginx.pid')}";
error_log "{_nginx_path(results_dir / 'gateway-error.log')}" warn;

events {{
    worker_connections 4096;
}}

http {{
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    access_log off;
    sendfile on;
    tcp_nopush on;
    keepalive_timeout 30;

    server {{
        listen 127.0.0.1:{int(gateway_port)};
        client_max_body_size 2m;

        location = /bilibili/login.html {{
            alias "{_nginx_path(public_dist / 'public.html')}";
            add_header Cache-Control "no-store";
        }}

        location ^~ /bilibili/assets/ {{
            alias "{_nginx_path(public_dist / 'assets')}/";
            expires 1h;
        }}

        location = /ticket-fufu {{
            return 301 /ticket-fufu/;
        }}

        location = /ticket-fufu/ {{
            root "{_nginx_path(admin_dist)}";
            try_files /index.html =404;
            add_header Cache-Control "no-store";
        }}

        location ^~ /ticket-fufu/assets/ {{
            alias "{_nginx_path(admin_dist / 'assets')}/";
            expires 1h;
        }}

        location / {{
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            # 仅本机隔离压测：Locust 使用 RFC 2544 地址模拟不同浏览器。
            # 生产网关绝不能照搬这一信任规则。
            proxy_set_header X-Real-IP $http_x_real_ip;
            proxy_set_header X-Forwarded-For $http_x_real_ip;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_pass http://127.0.0.1:{int(api_port)};
        }}
    }}
}}
""".lstrip()
