"""Shared test helpers: temp configs, event constructors, fake lab timeline."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from linuxtrace.config import make_test_config  # noqa: E402
from linuxtrace.timeutil import stable_event_id  # noqa: E402

BOOT = "test-boot-0001"
T0 = 1_800_000_000_000_000  # arbitrary fixed epoch microseconds


def cfg_for(tmp_path, **overrides):
    return make_test_config(str(tmp_path / "root"), **overrides)


def make_event(ts_us, source, source_id, service, kind, payload, boot=BOOT, event_id=None, ingest_mono_ns=0):
    return {
        "event_id": event_id or stable_event_id(boot, source, str(source_id)),
        "boot_id": boot, "ts_us": int(ts_us), "ingest_mono_ns": ingest_mono_ns,
        "source": source, "source_id": str(source_id), "service": service, "kind": kind,
        "payload": payload, "raw_ref": None,
    }


def probe(ts_us, target, result, status_code=None, body_match=False, error_kind=None, boot=BOOT, svc=None, elapsed_ms=2.0):
    if svc is None:
        svc = "lt-backend" if target == "backend" else "lt-nginx"
    return make_event(ts_us, "probe", f"probe:{target}:{ts_us}", svc, "probe.result", {
        "target": target, "result": result, "status_code": status_code, "body_match": body_match,
        "error_kind": error_kind, "elapsed_ms": elapsed_ms, "business": target in ("entry", "static"),
    }, boot=boot)


def config_changed(ts_us, *, listen_before=(18080,), listen_after=(18081,), up_before=("127.0.0.1:19090",), up_after=("127.0.0.1:19090",),
                   changed_fields=None, metadata_changes=None, boot=BOOT, event_id=None, path="/etc/linuxtrace-lab/nginx.conf"):
    if changed_fields is None:
        changed_fields = []
        if tuple(listen_before) != tuple(listen_after): changed_fields.append("listen")
        if tuple(up_before) != tuple(up_after): changed_fields.append("upstream")
    sem = {"listen_changed": tuple(listen_before) != tuple(listen_after), "upstream_changed": tuple(up_before) != tuple(up_after),
           "listen_before": list(listen_before), "listen_after": list(listen_after),
           "upstream_before": list(up_before), "upstream_after": list(up_after),
           "semantic_changed": bool(changed_fields and any(x in ("listen", "upstream") for x in changed_fields))}
    p = {"role": "config", "path": path, "snapshot_id": f"config-{ts_us}", "previous_id": "config-prev",
         "semantic_diff": sem, "semantics": {"listen_ports": list(listen_after), "upstreams": list(up_after)},
         "metadata_changes": metadata_changes or [], "changed_fields": changed_fields,
         "gap": False, "state": "present", "sha256": "a" * 64}
    return make_event(ts_us, "inotify", f"snapshot:config:config-{ts_us}", "lt-nginx", "config.changed", p, boot=boot, event_id=event_id)


def static_changed(ts_us, *, prev_mode=0o644, mode=0o600, prev_uid=0, uid=0, prev_gid=0, gid=0, metadata_changes=None, boot=BOOT, path="/var/lib/linuxtrace-lab/www/static/check.txt"):
    p = {"role": "static", "path": path, "snapshot_id": f"static-{ts_us}",
         "previous_id": "static-prev", "metadata_changes": metadata_changes or ["mode"], "previous_mode": prev_mode, "mode": mode,
         "previous_uid": prev_uid, "uid": uid, "previous_gid": prev_gid, "gid": gid, "sha256": "b" * 64, "previous_sha256": "b" * 64,
         "changed_fields": metadata_changes or ["mode"], "gap": False, "state": "present"}
    return make_event(ts_us, "inotify", f"snapshot:static:static-{ts_us}", "lt-nginx", "static.changed", p, boot=boot)


def state_nginx_reload(ts_us, boot=BOOT, worker_pid=2200, old_pid=2100, add=True, gen_changed=True):
    p = {"service": "lt-nginx", "unit": "lt-nginx.service", "active_state": "active", "sub_state": "running", "main_pid": 2100,
         "workers": [{"pid": worker_pid, "start_ticks": 99999}] if add else [], "worker_count": 1 if add else 0,
         "generation_changed": gen_changed, "workers_added": [{"pid": worker_pid, "start_ticks": 99999}] if add else [],
         "workers_removed": [{"pid": old_pid, "start_ticks": 88888}], "previous_active_state": "active", "previous_main_pid": 2100,
         "changed_fields": ["workers"], "initial": False, "generation_id": f"workers:{worker_pid}:99999"}
    return make_event(ts_us, "state", f"state:lt-nginx:{ts_us}", "lt-nginx", "service.state", p, boot=boot)


def state_backend_stopped(ts_us, boot=BOOT):
    p = {"service": "lt-backend", "unit": "lt-backend.service", "active_state": "inactive", "sub_state": "dead", "main_pid": 0,
         "workers": [], "worker_count": 0, "generation_changed": True, "workers_added": [], "workers_removed": [],
         "previous_active_state": "active", "previous_main_pid": 3100, "changed_fields": ["active_state", "main_pid"],
         "initial": False, "generation_id": "down:inactive"}
    return make_event(ts_us, "state", f"state:lt-backend:{ts_us}", "lt-backend", "service.state", p, boot=boot)


def port_opened(ts_us, port=18081, comm="nginx", pid=2200, boot=BOOT):
    p = {"ports": {str(port): [{"pid": pid, "comm": comm}]}, "opened": [{"port": port, "pid": pid, "comm": comm}],
         "closed": [], "changed": True, "initial": False}
    return make_event(ts_us, "port", f"port:{ts_us}:{port}", "lt-nginx", "port.state", p, boot=boot)


def action_check(ts_us, ok=False, rc=1, stderr="nginx: [emerg] unknown directive", boot=BOOT, service="lt-nginx"):
    p = {"action_id": f"act-check-{ts_us}", "kind": "check", "service": service, "command": ["nginx", "-t"], "rc": rc, "ok": ok,
         "duration_ms": 3.0, "stdout_tail": "nginx: configuration file /etc/linuxtrace-lab/nginx.conf test failed\n" if not ok else "ok",
         "stderr_tail": stderr if not ok else "", "start_us": ts_us - 3000, "end_us": ts_us}
    return make_event(ts_us, "action", f"act-check-{ts_us}", service, "action.check", p, boot=boot)


def action_reload(ts_us, ok=True, rc=0, config_sha="c" * 64, boot=BOOT, service="lt-nginx"):
    p = {"action_id": f"act-reload-{ts_us}", "kind": "reload", "service": service, "command": ["systemctl", "reload", "lt-nginx.service"],
         "rc": rc, "ok": ok, "duration_ms": 8.0, "stdout_tail": "", "stderr_tail": "", "start_us": ts_us - 8000, "end_us": ts_us,
         "config_sha256": config_sha}
    return make_event(ts_us, "action", f"act-reload-{ts_us}", service, "action.reload", p, boot=boot)


def log_error(ts_us, tags, message="bind() to 127.0.0.1:18081 failed (98: Address already in use)", level="emerg", boot=BOOT):
    p = {"level": level, "message": message, "tags": list(tags), "pid": 2100, "raw": message, "ts_us": ts_us}
    return make_event(ts_us, "nginx_error", f"nginx_error:{ts_us}:{message[:16]}", "lt-nginx", "nginx.error", p, boot=boot, event_id=f"log-{ts_us}-{tags[0] if tags else 'x'}")


def audit_write(ts_us, auid=1000, euid=0, path="/etc/linuxtrace-lab/nginx.conf", boot=BOOT, exe="/usr/bin/python3", pid=5555):
    p = {"audit_serial": int(ts_us % 100000), "audit_ts_us": ts_us, "syscall": 257, "syscall_name": "openat", "success": "yes", "exit": 3,
         "auid": auid, "auid_unset": False, "uid": 0, "euid": euid, "suid": 0, "gid": 0, "egid": 0, "pid": pid, "ppid": 5000,
         "comm": "python3", "exe": exe, "tty": "pts0", "ses": 1, "key": "linuxtrace_lab",
         "paths": [{"item": 0, "name": path, "nametype": "NORMAL", "mode": "0100644"}], "cwd": "/workspace", "proctitle": "python3", "records": ["SYSCALL", "CWD", "PATH", "PROCTITLE"]}
    return make_event(ts_us, "audit", f"audit:{int(ts_us % 100000)}", "lt-nginx", "audit.file_write", p, boot=boot)


def all_ok(ts_us, boot=BOOT, candidate="ok", backend="ok", static="ok"):
    return [probe(ts_us, "entry", "ok", 200, True, None, boot),
            probe(ts_us, "candidate", candidate, 200 if candidate == "ok" else None, candidate == "ok", None if candidate == "ok" else "connection_refused", boot),
            probe(ts_us, "backend", backend, 200 if backend == "ok" else None, backend == "ok", None if backend == "ok" else "connection_refused", boot),
            probe(ts_us, "static", static, 200 if static == "ok" else 403, static == "ok", None if static == "ok" else "http_403", boot)]


def state_nginx_stopped(ts_us, boot=BOOT):
    p = {"service": "lt-nginx", "unit": "lt-nginx.service", "active_state": "inactive", "sub_state": "dead", "main_pid": 0,
         "main_start_ticks": 0, "workers": [], "worker_count": 0, "generation_changed": True,
         "workers_added": [], "workers_removed": [{"pid": 2100, "start_ticks": 88888}], "previous_active_state": "active",
         "previous_main_pid": 2100, "changed_fields": ["active_state", "sub_state", "main_pid", "workers"], "initial": False,
         "generation_id": "down:inactive"}
    return make_event(ts_us, "state", f"state:lt-nginx:{ts_us}", "lt-nginx", "service.state", p, boot=boot)


def port_closed(ts_us, port=18080, comm="nginx", pid=2100, boot=BOOT):
    p = {"ports": {str(port): []}, "opened": [], "closed": [{"port": int(port), "pid": pid, "comm": comm}], "changed": True, "initial": False}
    return make_event(ts_us, "port", f"port:{ts_us}:closed:{port}", "lt-nginx", "port.state", p, boot=boot)


def static_content_changed(ts_us, *, prev_sha=None, sha=None, deleted=False, metadata_changes=None, boot=BOOT,
                           path="/var/lib/linuxtrace-lab/www/static/check.txt"):
    prev_sha = prev_sha or "b" * 64
    sha = sha or "c" * 64
    p = {"role": "static", "path": path, "snapshot_id": f"static-{ts_us}", "previous_id": "static-prev",
         "state": "deleted" if deleted else "present", "previous_state": "present",
         "sha256": None if deleted else sha, "previous_sha256": prev_sha,
         "mode": 0o644, "previous_mode": 0o644, "uid": 0, "gid": 0, "previous_uid": 0, "previous_gid": 0,
         "size_bytes": None if deleted else 21, "previous_size_bytes": 21,
         "content_changed": True, "metadata_changes": metadata_changes or [], "changed_fields": ["content"],
         "semantic_diff": {"listen_changed": False, "upstream_changed": False, "semantic_changed": False,
                           "listen_before": [], "listen_after": [], "upstream_before": [], "upstream_after": []},
         "semantics": {"listen_ports": [], "upstreams": [], "parsed": False},
         "previous_semantics": {"listen_ports": [], "upstreams": [], "parsed": False},
         "gap": False, "inotify_observed": True, "occurred_unknown": False, "error": None}
    return make_event(ts_us, "inotify", f"snapshot:static:static-{ts_us}", "lt-nginx", "static.changed", p, boot=boot)

