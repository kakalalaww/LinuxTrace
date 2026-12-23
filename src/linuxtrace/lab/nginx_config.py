"""Renderer for the controlled single-file lab Nginx config."""
from __future__ import annotations

TEMPLATE = """# LinuxTrace lab configuration (baseline v1; managed by scenario harness)
user @USER@;
worker_processes 1;
pid @PID@;
error_log @ERROR_LOG@ notice;
events {
    worker_connections 256;
}
http {
    access_log @ACCESS_LOG@;
    client_body_temp_path @PREFIX@client_body;
    proxy_temp_path @PREFIX@proxy;
    fastcgi_temp_path @PREFIX@fastcgi;
    uwsgi_temp_path @PREFIX@uwsgi;
    scgi_temp_path @PREFIX@scgi;
    default_type application/octet-stream;
    sendfile on;
    keepalive_timeout 2;
    server_tokens off;
    server {
        listen 127.0.0.1:@LISTEN_PORT@;
        server_name _;
        location = /health {
            proxy_pass http://127.0.0.1:@BACKEND_PORT@;
            proxy_connect_timeout 1s;
            proxy_read_timeout 2s;
            proxy_next_upstream off;
        }
        location = /static/check.txt {
            alias @STATIC_FILE@;
            default_type text/plain;
        }
        location / {
            return 404;
        }
    }
}
"""


def render_nginx_config(cfg: dict, listen_port: int | None = None, backend_port: int | None = None,
                        extra_before_end: str = "") -> str:
    s = cfg["service"]; p = cfg["paths"]
    text = TEMPLATE
    replacements = {
        "@USER@": s.get("nginx_user", "lt-nginx"),
        "@PID@": p["nginx_pid"],
        "@ERROR_LOG@": p["error_log"],
        "@ACCESS_LOG@": p["access_log"],
        "@PREFIX@": p["nginx_prefix"],
        "@LISTEN_PORT@": str(s["expected_port"] if listen_port is None else listen_port),
        "@BACKEND_PORT@": str(s["backend_port"] if backend_port is None else backend_port),
        "@STATIC_FILE@": p["static_file"],
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    if extra_before_end:
        marker = "        location / {"
        text = text.replace(marker, "        # " + extra_before_end.replace("\n", "\n        # ") + "\n" + marker)
    return text
