"""Configuration loading and validation for LinuxTrace.

The production config is JSON (stdlib only); YAML files are accepted only if
PyYAML happens to be installed. Unknown keys, bad ranges and unauthorised
paths are rejected in lab mode.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = "/etc/linuxtrace/config.json"
ENV_CONFIG = "LINUXTRACE_CONFIG"

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": 1,
    "mode": "lab",
    "paths": {
        "config_dir": "/etc/linuxtrace-lab",
        "config_file": "/etc/linuxtrace-lab/nginx.conf",
        "static_file": "/var/lib/linuxtrace-lab/www/static/check.txt",
        "error_log": "/var/log/linuxtrace-lab/error.log",
        "access_log": "/var/log/linuxtrace-lab/access.log",
        "runtime_dir": "/run/linuxtrace-lab",
        "nginx_prefix": "/run/linuxtrace-lab/nginx/",
        "nginx_pid": "/run/linuxtrace-lab/nginx.pid",
        "state_dir": "/var/lib/linuxtrace",
        "db_path": "/var/lib/linuxtrace/linuxtrace.sqlite3",
        "objects_dir": "/var/lib/linuxtrace/objects",
        "exports_dir": "/var/lib/linuxtrace/exports",
        "audit_log": "/var/log/audit/audit.log",
        "bpf_events": "/run/linuxtrace-lab/bpf-events.jsonl",
    },
    "service": {
        "id": "lt-nginx",
        "unit": "lt-nginx.service",
        "backend_id": "lt-backend",
        "backend_unit": "lt-backend.service",
        "collector_unit": "linuxtrace-collector.service",
        "web_unit": "linuxtrace-web.service",
        "bpf_unit": "linuxtrace-bpf.service",
        "nginx_binary": "/usr/sbin/nginx",
        "nginx_user": "lt-nginx",
        "backend_port": 19090,
        "expected_port": 18080,
        "candidate_port": 18081,
        "expected_entry": {
            "name": "entry",
            "url": "http://127.0.0.1:18080/health",
            "expected_body": "linuxtrace-ok",
        },
        "candidate_entry": {
            "name": "candidate",
            "url": "http://127.0.0.1:18081/health",
            "expected_body": "linuxtrace-ok",
        },
        "backend_probe": {
            "name": "backend",
            "url": "http://127.0.0.1:19090/health",
            "expected_body": "linuxtrace-ok",
        },
        "static_probe": {
            "name": "static",
            "url": "http://127.0.0.1:18080/static/check.txt",
            "expected_body": "linuxtrace-static-ok",
        },
    },
    "collection": {
        "sample_ms": 1000,
        "timeout_ms": 700,
        "debounce_ms": 300,
        "reconcile_seconds": 30,
        "max_snapshot_bytes": 1048576,
        "audit_key": "linuxtrace_lab",
        "enable_inotify": True,
        "enable_audit": True,
        "enable_journal": True,
        "enable_bpf": False,
        "heartbeat_gap_ms": 3000,
    },
    "analysis": {
        "window_seconds": 120,
        "recent_seconds": 30,
        "fail_count": 2,
        "recover_count": 3,
        "late_event_seconds": 10,
        "publish_observe_seconds": 8,
        "rule_version": "v2",
        "live_lookback_seconds": 900,
    },
    "web": {
        "host": "127.0.0.1",
        "port": 18765,
        "page_size": 50,
        "max_page_size": 200,
    },
    "display": {"timezone": "Asia/Shanghai"},
}

_ALLOWED: dict[str, Any] = {
    "": set(DEFAULT_CONFIG),
    "paths": set(DEFAULT_CONFIG["paths"]),
    "service": set(DEFAULT_CONFIG["service"]),
    "service.expected_entry": {"name", "url", "expected_body"},
    "service.candidate_entry": {"name", "url", "expected_body"},
    "service.backend_probe": {"name", "url", "expected_body"},
    "service.static_probe": {"name", "url", "expected_body"},
    "collection": set(DEFAULT_CONFIG["collection"]),
    "analysis": set(DEFAULT_CONFIG["analysis"]),
    "web": set(DEFAULT_CONFIG["web"]),
    "display": set(DEFAULT_CONFIG["display"]),
}

_LAB_PATH_PREFIXES = (
    "/etc/linuxtrace-lab/",
    "/var/lib/linuxtrace-lab/",
    "/var/lib/linuxtrace/",
    "/run/linuxtrace-lab/",
    "/var/log/linuxtrace-lab/",
    "/etc/linuxtrace/",
)
_LAB_SINGLE_PATHS = {"/var/log/audit/audit.log", "/proc/sys/kernel/random/boot_id"}


class ConfigError(ValueError):
    """Raised for invalid configuration."""


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _check_unknown_keys(obj: Any, prefix: str = "") -> None:
    if not isinstance(obj, dict):
        raise ConfigError(f"配置节 {prefix or 'root'} 必须是对象")
    allowed = _ALLOWED.get(prefix)
    if allowed is not None:
        unknown = sorted(set(obj) - allowed)
        if unknown:
            raise ConfigError(f"未知配置字段 {prefix or 'root'}: {unknown}")
    for key, val in obj.items():
        child = f"{prefix}.{key}" if prefix else key
        if child in _ALLOWED and isinstance(val, dict):
            _check_unknown_keys(val, child)


def _norm(p: str) -> str:
    return os.path.normpath(os.path.expanduser(p))


def validate_config(cfg: dict) -> dict:
    """Validate and return cfg. Raises ConfigError on any violation."""
    if not isinstance(cfg, dict):
        raise ConfigError("配置必须是 JSON 对象")
    # Detect unknown top-level / nested keys before defaults are applied.
    for k in cfg:
        if k not in DEFAULT_CONFIG:
            raise ConfigError(f"未知配置字段: {k}")
    merged = _deep_merge(DEFAULT_CONFIG, cfg)
    _check_unknown_keys(merged)
    if merged["schema_version"] != 1:
        raise ConfigError("schema_version 必须为 1")
    if merged["mode"] not in ("lab", "test", "replay"):
        raise ConfigError("mode 仅支持 lab/test/replay")
    paths = merged["paths"]
    for k, v in paths.items():
        if not isinstance(v, str) or not os.path.isabs(v):
            raise ConfigError(f"paths.{k} 必须是绝对路径")
    if merged["mode"] == "lab":
        for k, v in paths.items():
            nv = _norm(v)
            if not any(nv.startswith(p) or nv + "/" == p for p in _LAB_PATH_PREFIXES) and nv not in _LAB_SINGLE_PATHS:
                raise ConfigError(f"未授权路径 paths.{k}={v!r}（不在实验室允许目录内）")
        if _norm(paths["db_path"]) == _norm(paths["config_file"]):
            raise ConfigError("db_path 不能与 config_file 相同")
        for key in ("config_file", "static_file", "error_log", "db_path", "objects_dir", "exports_dir"):
            if _norm(paths[key]) in ("/", "/etc", "/var", "/usr", "/bin"):
                raise ConfigError(f"受保护路径不可作为 paths.{key}")
        if _norm(paths["config_file"]) != _norm(os.path.join(paths["config_dir"], "nginx.conf")):
            raise ConfigError("config_file 必须位于 config_dir 内且名为 nginx.conf")
        if _norm(paths["static_file"]).find(_norm("/var/lib/linuxtrace-lab/")) != 0:
            raise ConfigError("static_file 必须在 /var/lib/linuxtrace-lab/ 下")
    service = merged["service"]
    ports = {
        "expected_port": service["expected_port"],
        "candidate_port": service["candidate_port"],
        "backend_port": service["backend_port"],
        "web.port": merged["web"]["port"],
    }
    for name, p in ports.items():
        if not isinstance(p, int) or not (1024 <= p <= 65535):
            raise ConfigError(f"{name} 端口必须为 1024–65535 的整数")
    if len(set(ports.values())) != len(ports):
        raise ConfigError(f"端口不可重复: {ports}")
    # URL ports must agree with declared ports, and only loopback targets.
    from urllib.parse import urlsplit
    for name, port in (("expected_entry", service["expected_port"]), ("candidate_entry", service["candidate_port"]),
                       ("backend_probe", service["backend_port"]), ("static_probe", service["expected_port"])):
        u = urlsplit(service[name]["url"])
        if u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ConfigError(f"service.{name}.url 仅允许 http 环形回环地址")
        if u.port != port:
            raise ConfigError(f"service.{name}.url 端口与声明的 {port} 不一致")
    coll = merged["collection"]
    for k in ("sample_ms", "timeout_ms", "debounce_ms", "reconcile_seconds", "max_snapshot_bytes", "heartbeat_gap_ms"):
        if not isinstance(coll[k], int) or coll[k] <= 0:
            raise ConfigError(f"collection.{k} 必须为正整数")
    if coll["timeout_ms"] > coll["sample_ms"] * 2:
        raise ConfigError("collection.timeout_ms 不应大于 sample_ms*2")
    if coll["debounce_ms"] > coll["sample_ms"]:
        raise ConfigError("collection.debounce_ms 不应大于 sample_ms")
    if not isinstance(coll["audit_key"], str) or not coll["audit_key"]:
        raise ConfigError("collection.audit_key 不可为空")
    an = merged["analysis"]
    for k in ("window_seconds", "recent_seconds", "fail_count", "recover_count", "late_event_seconds", "publish_observe_seconds", "live_lookback_seconds"):
        if not isinstance(an[k], int) or an[k] <= 0:
            raise ConfigError(f"analysis.{k} 必须为正整数")
    if an["recent_seconds"] > an["window_seconds"]:
        raise ConfigError("analysis.recent_seconds 不得大于 window_seconds")
    if an["live_lookback_seconds"] < an["window_seconds"]:
        raise ConfigError("analysis.live_lookback_seconds 不得小于 window_seconds")
    if an["fail_count"] < 2 or an["recover_count"] < 1:
        raise ConfigError("fail_count 须 >=2，recover_count 须 >=1")
    if merged["web"]["host"] not in ("127.0.0.1", "localhost", "::1"):
        raise ConfigError("web.host 必须是回环地址（仅本地访问）")
    if not isinstance(merged["web"]["page_size"], int) or merged["web"]["page_size"] < 1:
        raise ConfigError("web.page_size 无效")
    if not isinstance(merged["web"]["max_page_size"], int) or merged["web"]["max_page_size"] < merged["web"]["page_size"]:
        raise ConfigError("web.max_page_size 无效")
    if merged["web"]["max_page_size"] > 1000:
        raise ConfigError("web.max_page_size 不得超过 1000")
    for name in ("expected_entry", "candidate_entry", "backend_probe", "static_probe"):
        if not isinstance(service[name].get("expected_body"), str) or service[name]["expected_body"] == "":
            raise ConfigError(f"service.{name}.expected_body 不可为空")
    return merged


def load_config(path: str | None = None, validate: bool = True) -> dict:
    """Load JSON (or optional YAML) config and merge defaults.

    A missing config in lab mode raises ConfigError with a hint; tests pass
    explicit paths. YAML is only attempted when PyYAML is importable.
    """
    p = path or os.environ.get(ENV_CONFIG) or DEFAULT_CONFIG_PATH
    raw_text = Path(p).read_text(encoding="utf-8")
    suffix = Path(p).suffix.lower()
    if suffix in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore
            raw = yaml.safe_load(raw_text)
        except ImportError as exc:  # pragma: no cover
            raise ConfigError("读取 YAML 配置需要 PyYAML；本项目默认使用 JSON 配置") from exc
    else:
        try:
            raw = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"配置不是合法 JSON: {exc}") from exc
    if validate:
        return validate_config(raw)
    return _deep_merge(DEFAULT_CONFIG, raw)


def config_summary(cfg: dict) -> dict:
    """Non-secret summary safe for health API."""
    return {
        "mode": cfg["mode"],
        "schema_version": cfg["schema_version"],
        "service": cfg["service"]["id"],
        "expected_port": cfg["service"]["expected_port"],
        "candidate_port": cfg["service"]["candidate_port"],
        "backend_port": cfg["service"]["backend_port"],
        "rule_version": cfg["analysis"]["rule_version"],
        "sample_ms": cfg["collection"]["sample_ms"],
        "enable_bpf": bool(cfg["collection"].get("enable_bpf")),
    }


def make_test_config(root: str, **overrides: Any) -> dict:
    """Build an isolated config rooted at *root* for tests and offline replay."""
    root = _norm(root)
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["mode"] = "test"
    cfg["paths"].update({
        "config_dir": os.path.join(root, "etc"),
        "config_file": os.path.join(root, "etc", "nginx.conf"),
        "static_file": os.path.join(root, "www", "static", "check.txt"),
        "error_log": os.path.join(root, "log", "error.log"),
        "access_log": os.path.join(root, "log", "access.log"),
        "runtime_dir": os.path.join(root, "run"),
        "nginx_prefix": os.path.join(root, "run", "nginx") + "/",
        "nginx_pid": os.path.join(root, "run", "nginx.pid"),
        "state_dir": os.path.join(root, "state"),
        "db_path": os.path.join(root, "state", "linuxtrace.sqlite3"),
        "objects_dir": os.path.join(root, "state", "objects"),
        "exports_dir": os.path.join(root, "state", "exports"),
        "audit_log": os.path.join(root, "log", "audit.log"),
        "bpf_events": os.path.join(root, "run", "bpf-events.jsonl"),
    })
    cfg = _deep_merge(cfg, overrides)
    return validate_config(cfg)
