"""Recorded privileged/local actions (nginx check, reload, restore)."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import time
import uuid

from .timeutil import boot_id, json_dumps, mono_ns, now_us, rand_suffix, stable_event_id


def _tail(text: str | None, limit: int = 4000) -> str:
    if not text:
        return ""
    text = text.strip()
    return text if len(text) <= limit else text[-limit:]


def sha256_file(path: str) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def new_action_id(prefix: str = "act") -> str:
    # UTC timestamp + random suffix; safe as filename/id
    return f"{prefix}-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}-{rand_suffix(4)}"


def record_action_event(store, cfg: dict, kind: str, command: list[str], rc: int, start_us: int, end_us: int,
                        stdout: str = "", stderr: str = "", ok: bool | None = None, extra: dict | None = None,
                        actor: str = "", action_id: str | None = None, service: str | None = None) -> dict:
    """Insert both an actions row and an action.* event in one transaction."""
    service = service or cfg["service"]["id"]
    action_id = action_id or new_action_id("act")
    duration_ms = round((end_us - start_us) / 1000.0, 3)
    ok_bool = bool(rc == 0) if ok is None else bool(ok)
    extra = dict(extra or {})
    payload = {
        "action_id": action_id, "kind": kind, "service": service, "command": list(command),
        "rc": int(rc), "ok": ok_bool, "duration_ms": duration_ms,
        "start_us": int(start_us), "end_us": int(end_us),
        "stdout_tail": _tail(stdout), "stderr_tail": _tail(stderr),
        "actor": actor,
    }
    payload.update(extra)
    boot = boot_id()
    source_id = action_id
    event_id = stable_event_id(boot, "action", source_id)
    event = {
        "event_id": event_id, "boot_id": boot, "ts_us": int(end_us), "ingest_mono_ns": mono_ns(),
        "source": "action", "source_id": source_id, "service": service,
        "kind": f"action.{kind}", "payload": payload, "raw_ref": None,
    }
    action = {
        "action_id": action_id, "event_id": event_id, "ts_us": int(end_us), "ingest_mono_ns": mono_ns(),
        "service": service, "kind": kind, "command": list(command), "rc": int(rc), "duration_ms": duration_ms,
        "ok": ok_bool, "stdout_tail": _tail(stdout), "stderr_tail": _tail(stderr),
        "payload": extra, "actor": actor,
    }
    with store.conn:
        store.add_event(event)
        store.add_action(action)
    return {"action_id": action_id, "event_id": event_id, "event": event, "action": action}


def _run(command: list[str], timeout: float = 20.0) -> tuple[int, str, str, int, int, float]:
    start_us = now_us()
    t0 = time.monotonic()
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        rc, out, err = proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        rc = 124
        out = (exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""))
        err = (exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")) + f"\n[timeout after {timeout}s]"
    except FileNotFoundError as exc:
        rc, out, err = 127, "", f"command not found: {exc}"
    except PermissionError as exc:
        rc, out, err = 126, "", f"permission denied: {exc}"
    end_us = now_us()
    return rc, out, err, start_us, end_us, (time.monotonic() - t0) * 1000.0


def current_config_info(cfg: dict) -> dict:
    path = cfg["paths"]["config_file"]
    try:
        st = os.lstat(path)
        regular = not os.path.islink(path) and os.path.isfile(path)
        return {"config_sha256": sha256_file(path), "config_size": st.st_size, "config_mode": st.st_mode & 0o7777,
                "config_is_regular": regular}
    except OSError:
        return {"config_sha256": None, "config_size": None, "config_mode": None, "config_is_regular": False}


def check_nginx(store, cfg: dict, actor: str = "", timeout: float = 20.0) -> dict:
    cmd = [cfg["service"]["nginx_binary"], "-t", "-c", cfg["paths"]["config_file"], "-p", cfg["paths"]["nginx_prefix"]]
    rc, out, err, start_us, end_us, dur = _run(cmd, timeout=timeout)
    extra = current_config_info(cfg)
    extra["check_kind"] = "nginx -t"
    return record_action_event(store, cfg, "check", cmd, rc, start_us, end_us, out, err, rc == 0, extra, actor)


def reload_nginx(store, cfg: dict, actor: str = "", timeout: float = 20.0) -> dict:
    cmd = ["systemctl", "reload", cfg["service"]["unit"]]
    rc, out, err, start_us, end_us, dur = _run(cmd, timeout=timeout)
    extra = current_config_info(cfg)
    extra["reload_kind"] = "systemctl-reload-hup"
    return record_action_event(store, cfg, "reload", cmd, rc, start_us, end_us, out, err, rc == 0, extra, actor)


def record_restore_event(store, cfg: dict, action_id: str, command: list[str], rc: int, start_us: int, end_us: int,
                         extra: dict, stdout: str = "", stderr: str = "", actor: str = "") -> dict:
    return record_action_event(store, cfg, "restore", command, rc, start_us, end_us, stdout, stderr, rc == 0,
                               extra, actor, action_id)
