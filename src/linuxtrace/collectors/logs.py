"""Tail the independent Nginx error log with inode+offset cursor and rotation handling."""
from __future__ import annotations

import os
import re
from typing import Any

from ..storage import Store
from ..timeutil import boot_id, mono_ns, now_us, parse_nginx_time, stable_event_id

_HEAD_RE = re.compile(r"^(?P<ts>\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}) \[(?P<level>[a-z]+)\] (?P<pid>\d+)#\d+: (?P<msg>.*)$")
_OPEN_RE = re.compile(r'open\(\) "(?P<path>[^"]+)" failed \((\d+): (?P<err>[^)]+)\)')
_ERRNO_RE = re.compile(r"\((\d+): (?P<txt>[^)]+)\)")
_UPSTREAM_RE = re.compile(r'upstream: "(?P<up>[^"]+)"')
_PATH_RE = re.compile(r'^(?:open|stat|access)\(\) "(?P<path>[^"]+)" failed')

KEEP_LEVELS = {"emerg", "alert", "crit", "error", "warn"}


def parse_error_line(line: str) -> dict | None:
    m = _HEAD_RE.match(line)
    if not m:
        return None
    msg = m.group("msg")
    level = m.group("level")
    pid = int(m.group("pid"))
    try:
        ts_us = parse_nginx_time(m.group("ts"))
    except ValueError:
        ts_us = now_us()
    tags: list[str] = []
    if "Permission denied" in msg or "Permission denied" in line:
        tags.append("permission_denied")
    if "bind() to" in msg and ("failed" in msg or "could not bind" in msg):
        tags.append("bind_failed")
    if "Address already in use" in msg or "(98:" in msg:
        tags.append("address_in_use")
    if "connect() failed" in msg and "upstream" in msg:
        tags.append("upstream_connect_failed")
    if level in ("emerg", "alert", "crit") and "bind" in msg.lower():
        if "bind_failed" not in tags: tags.append("bind_failed")
    path = None
    om = _OPEN_RE.search(msg)
    if om:
        path = om.group("path")
    else:
        pm = _PATH_RE.match(msg)
        if pm: path = pm.group("path")
        else:
            pm2 = re.search(r'open\(\) "([^"]+)" failed', msg)
            if pm2: path = pm2.group(1)
    errno = None; errno_text = None
    em = _ERRNO_RE.search(msg)
    if em:
        errno = int(em.group(1)); errno_text = em.group("txt")
    upstream = None
    um = _UPSTREAM_RE.search(msg)
    if um:
        upstream = um.group("up")
    return {"log_ts": m.group("ts"), "ts_us": ts_us, "level": level, "pid": pid, "message": msg,
            "tags": sorted(set(tags)), "path": path, "errno": errno, "errno_text": errno_text,
            "upstream": upstream}


class NginxErrorTail:
    def __init__(self, cfg: dict, store: Store, boot: str | None = None):
        self.cfg = cfg; self.store = store; self.boot = boot or boot_id()
        self.path = cfg["paths"]["error_log"]
        raw_cp = store.get_checkpoint("nginx_error")
        self.checkpoint = (raw_cp or {}).get("cursor") or None

    def poll(self, now: int | None = None) -> list[dict]:
        now = now or now_us()
        try:
            st = os.stat(self.path)
        except OSError:
            return []
        inode = int(st.st_ino)
        size = int(st.st_size)
        cp = self.checkpoint or {}
        if not cp:
            # first start: skip historical lines; record cursor at EOF
            self.checkpoint = {"inode": inode, "offset": size, "rotations": 0}
            with self.store.conn:
                self.store.set_checkpoint("nginx_error", self.checkpoint, now)
            return []
        offset = int(cp.get("offset", 0))
        rotations = int(cp.get("rotations", 0))
        if cp.get("inode") != inode or size < offset:
            offset = 0; rotations += 1
        if size <= offset:
            if cp.get("inode") != inode:
                self.checkpoint = {"inode": inode, "offset": offset, "rotations": rotations}
                with self.store.conn:
                    self.store.set_checkpoint("nginx_error", self.checkpoint, now)
            return []
        try:
            with open(self.path, "rb") as f:
                f.seek(offset)
                chunk = f.read(1024 * 1024)
        except OSError:
            return []
        # only consume complete lines
        last_nl = chunk.rfind(b"\n")
        if last_nl == -1:
            return []
        consumed = chunk[:last_nl + 1]
        new_offset = offset + len(consumed)
        out: list[dict] = []
        pos = offset
        for raw_line in consumed.splitlines(keepends=True):
            line_start = pos; pos += len(raw_line)
            line = raw_line.decode("utf-8", "replace").rstrip("\r\n")
            parsed = parse_error_line(line)
            if not parsed:
                continue
            if parsed["level"] not in KEEP_LEVELS:
                continue
            source_id = f"nginx_error:{inode}:{line_start}"
            payload = dict(parsed)
            payload["raw"] = line[:4000]
            payload["log_path"] = self.path
            payload["line_offset"] = line_start
            ev = {
                "event_id": stable_event_id(self.boot, "nginx_error", source_id),
                "boot_id": self.boot, "ts_us": int(parsed["ts_us"]), "ingest_mono_ns": mono_ns(),
                "source": "nginx_error", "source_id": source_id, "service": self.cfg["service"]["id"],
                "kind": "nginx.error", "payload": payload, "raw_ref": f"file:{self.path}@{line_start}",
            }
            with self.store.conn:
                eid = self.store.add_event(ev)
            if eid is not None:
                out.append(ev)
        self.checkpoint = {"inode": inode, "offset": new_offset, "rotations": rotations}
        with self.store.conn:
            self.store.set_checkpoint("nginx_error", self.checkpoint, now)
        return out
