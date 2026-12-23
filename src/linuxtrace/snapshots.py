"""File snapshots, content-addressed objects and diff helpers."""
from __future__ import annotations

import difflib
import hashlib
import os
import stat
import time
from typing import Any

from .nginx_semantics import extract_semantics, semantic_diff
from .storage import Store
from .timeutil import boot_id, json_dumps, now_us, stable_event_id

ROLE_FILES = {
    "config": ("config_file", "lt-nginx"),
    "static": ("static_file", "lt-nginx"),
}


class SnapshotError(RuntimeError):
    pass


def object_path(cfg: dict, object_ref: str | None) -> str | None:
    if not object_ref:
        return None
    # object_ref is a sha256 filename; reject traversal even if DB tampered.
    if "/" in object_ref or "\\" in object_ref or object_ref in (".", ".."):
        return None
    return os.path.join(cfg["paths"]["objects_dir"], object_ref)


def store_object(cfg: dict, data: bytes) -> str:
    """Write content-addressed object atomically; return sha256 object_ref."""
    sha = hashlib.sha256(data).hexdigest()
    objdir = cfg["paths"]["objects_dir"]
    os.makedirs(objdir, exist_ok=True)
    path = os.path.join(objdir, sha)
    if not os.path.exists(path):
        tmp = f"{path}.tmp.{os.getpid()}"
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    return sha


def read_object(cfg: dict, object_ref: str | None) -> bytes | None:
    p = object_path(cfg, object_ref)
    if not p:
        return None
    try:
        with open(p, "rb") as f:
            return f.read()
    except OSError:
        return None


def snapshot_text(cfg: dict, snap: dict | None) -> str | None:
    if not snap or snap.get("state") != "present":
        return None
    data = read_object(cfg, snap.get("object_ref"))
    if data is None:
        return None
    return data.decode("utf-8", "replace")


def _read_path(path: str, max_bytes: int) -> dict:
    """Read a monitored regular file once, refusing symlinks / special files.

    Returns dict with state, data(bytes|None), sha256, uid,gid,mode,size_bytes,mtime_us,error.
    """
    base = {"state": "present", "data": None, "sha256": None, "uid": None, "gid": None, "mode": None,
            "size_bytes": None, "mtime_us": None, "error": None}
    try:
        st0 = os.lstat(path)
    except FileNotFoundError:
        base["state"] = "deleted"; return base
    except PermissionError as exc:
        base["state"] = "unreadable"; base["error"] = "permission_denied"; return base
    except OSError as exc:
        base["state"] = "unreadable"; base["error"] = type(exc).__name__; return base
    if stat.S_ISLNK(st0.st_mode):
        base["state"] = "unreadable"; base["error"] = "symlink_not_allowed"; return base
    if not stat.S_ISREG(st0.st_mode):
        base["state"] = "unreadable"; base["error"] = "not_regular_file"; return base
    base.update({"uid": st0.st_uid, "gid": st0.st_gid, "mode": stat.S_IMODE(st0.st_mode),
                 "size_bytes": st0.st_size, "mtime_us": st0.st_mtime_ns // 1000})
    if st0.st_size > max_bytes:
        base["state"] = "unreadable"; base["error"] = "too_large"; return base
    try:
        with open(path, "rb") as f:
            data = f.read(max_bytes + 1)
    except FileNotFoundError:
        base["state"] = "deleted"; return base
    except PermissionError:
        base["state"] = "unreadable"; base["error"] = "permission_denied"; return base
    except OSError as exc:
        base["state"] = "unreadable"; base["error"] = type(exc).__name__; return base
    if len(data) > max_bytes:
        base["state"] = "unreadable"; base["error"] = "too_large"; return base
    base["data"] = data
    base["sha256"] = hashlib.sha256(data).hexdigest()
    base["size_bytes"] = len(data)
    return base


def _metadata_changes(prev: dict | None, cur: dict) -> list[str]:
    if prev is None:
        return []
    changes: list[str] = []
    if prev.get("state") != cur.get("state"):
        changes.append("state")
    if prev.get("sha256") != cur.get("sha256"):
        changes.append("content")
    for field, label in (("mode", "mode"), ("uid", "uid"), ("gid", "gid"), ("size_bytes", "size")):
        if prev.get(field) != cur.get(field) and label != "size":
            changes.append(label)
    return changes


def _octal(mode: int | None) -> str | None:
    return None if mode is None else f"0{oct(mode)[2:]}"


def diff_snapshots(cfg: dict, prev: dict | None, cur: dict) -> dict:
    """Return structured diff + unified text diff between snapshots."""
    prev_text = snapshot_text(cfg, prev) if prev else None
    cur_text = snapshot_text(cfg, cur)
    prev_sem = extract_semantics(prev_text) if prev_text is not None else {"listen_ports": [], "upstreams": [], "parsed": False}
    cur_sem = extract_semantics(cur_text) if cur_text is not None else {"listen_ports": [], "upstreams": [], "parsed": False}
    sem = semantic_diff(prev_sem, cur_sem)
    content_changed = (prev is None) or (prev.get("sha256") != cur.get("sha256")) or (prev.get("state") != cur.get("state"))
    metadata_changes = _metadata_changes(prev, cur)
    text_diff = []
    if prev_text is not None or cur_text is not None:
        a = (prev_text or "").splitlines(keepends=True)
        b = (cur_text or "").splitlines(keepends=True)
        for line in difflib.unified_diff(a, b, fromfile=f"a/{os.path.basename(cur['path'])}", tofile=f"b/{os.path.basename(cur['path'])}", n=3):
            text_diff.append(line.rstrip("\n"))
        if len(text_diff) > 400:
            text_diff = text_diff[:400]
    return {
        "content_changed": content_changed,
        "metadata_changes": metadata_changes,
        "previous": None if prev is None else {k: prev.get(k) for k in ("snapshot_id", "state", "sha256", "uid", "gid", "mode", "size_bytes", "mtime_us", "ts_us")},
        "current": {k: cur.get(k) for k in ("snapshot_id", "state", "sha256", "uid", "gid", "mode", "size_bytes", "mtime_us", "ts_us")},
        "previous_mode_octal": _octal(prev.get("mode")) if prev else None,
        "current_mode_octal": _octal(cur.get("mode")),
        "semantics_previous": prev_sem,
        "semantics_current": cur_sem,
        "semantic_diff": sem,
        "text_diff": text_diff,
        "text_diff_truncated": len(text_diff) >= 400,
    }


class SnapshotManager:
    """Captures initial baseline and every content/metadata change of whitelisted files."""

    def __init__(self, cfg: dict, store: Store, boot: str | None = None):
        self.cfg = cfg
        self.store = store
        self.boot = boot or boot_id()
        self.max_bytes = int(cfg["collection"]["max_snapshot_bytes"])
        self.roles: dict[str, dict] = {}
        for role, (key, _svc) in ROLE_FILES.items():
            path = cfg["paths"][key]
            last = store.latest_snapshot(role=role, path=path)
            self.roles[role] = {"path": path, "service": _svc, "last": last}

    def last_snapshot(self, role: str) -> dict | None:
        return self.roles[role]["last"]

    def _event_for_snapshot(self, role: str, snap: dict, prev: dict | None, source: str, gap: bool, now: int, cur: dict | None = None) -> tuple[dict, dict]:
        """Build (event, payload) for a new snapshot row (already has snapshot_id)."""
        path = snap["path"]
        prev_text = snapshot_text(self.cfg, prev) if prev else None
        cur_text = snapshot_text(self.cfg, snap)
        prev_sem = extract_semantics(prev_text) if prev_text is not None else {"listen_ports": [], "upstreams": [], "parsed": False}
        cur_sem = extract_semantics(cur_text) if cur_text is not None else {"listen_ports": [], "upstreams": [], "parsed": False}
        sem = semantic_diff(prev_sem, cur_sem)
        metadata_changes = _metadata_changes(prev, snap)
        baseline = prev is None
        kind = "snapshot.baseline" if baseline else ("config.changed" if role == "config" else "static.changed")
        payload = {
            "role": role,
            "path": path,
            "snapshot_id": snap["snapshot_id"],
            "previous_id": snap.get("previous_id"),
            "state": snap["state"],
            "previous_state": None if prev is None else prev.get("state"),
            "sha256": snap.get("sha256"),
            "previous_sha256": None if prev is None else prev.get("sha256"),
            "mode": snap.get("mode"),
            "previous_mode": None if prev is None else prev.get("mode"),
            "uid": snap.get("uid"), "gid": snap.get("gid"),
            "previous_uid": None if prev is None else prev.get("uid"),
            "previous_gid": None if prev is None else prev.get("gid"),
            "size_bytes": snap.get("size_bytes"), "mtime_us": snap.get("mtime_us"),
            "content_changed": baseline or (prev is not None and (prev.get("sha256") != snap.get("sha256") or prev.get("state") != snap.get("state"))),
            "metadata_changes": metadata_changes,
            "changed_fields": (["content"] if (prev is None or prev.get("sha256") != snap.get("sha256")) else []) + [m for m in metadata_changes if m not in ("content",)],
            "semantics": cur_sem,
            "previous_semantics": prev_sem,
            "semantic_diff": sem,
            "gap": bool(gap),
            "inotify_observed": not bool(gap) and source == "inotify",
            "occurred_unknown": bool(gap),
            "error": (cur or {}).get("error"),
        }
        source_id = f"snapshot:{role}:{snap['snapshot_id']}"
        ev = {
            "event_id": stable_event_id(self.boot, source, source_id),
            "boot_id": self.boot,
            "ts_us": now,
            "ingest_mono_ns": 0,
            "source": source,
            "source_id": source_id,
            "service": self.roles[role]["service"],
            "kind": kind,
            "payload": payload,
            "raw_ref": f"snapshots/{snap['snapshot_id']}",
        }
        return ev, payload

    def _create_snapshot(self, role: str, cur: dict, prev: dict | None, now: int, source: str, gap: bool) -> dict:
        seq = self.store.next_snapshot_seq(role)
        snap_id = f"{role}-{seq:04d}"
        object_ref = None
        if cur["state"] == "present" and cur.get("data") is not None:
            object_ref = store_object(self.cfg, cur["data"])
        snap = {
            "snapshot_id": snap_id, "path": self.roles[role]["path"], "role": role,
            "previous_id": prev.get("snapshot_id") if prev else None,
            "ts_us": now, "sha256": cur.get("sha256"), "object_ref": object_ref,
            "uid": cur.get("uid"), "gid": cur.get("gid"), "mode": cur.get("mode"),
            "size_bytes": cur.get("size_bytes"), "mtime_us": cur.get("mtime_us"),
            "state": cur["state"], "gap": 1 if gap else 0, "detected_us": now,
            "event_id": None,
        }
        ev, payload = self._event_for_snapshot(role, snap, prev, source, gap, now, cur)
        with self.store.conn:
            inserted = self.store.add_event(ev)
            if inserted is None:
                # This should not happen for a new snapshot id; return existing event id for safety.
                ev["event_id"] = ev["event_id"]
            snap["event_id"] = ev["event_id"]
            self.store.add_snapshot(snap)
        self.roles[role]["last"] = snap
        return {"snapshot": snap, "event": ev, "payload": payload}

    def observe(self, trigger: str, now: int | None = None, gap: bool = False, roles: list[str] | None = None) -> list[dict]:
        """Compare whitelisted files with previous snapshot; create versions on change.

        trigger: 'inotify' | 'reconcile' | 'init'
        gap: True when collector was down and the change time is unknown (reconcile after gap).
        Returns list of created snapshot/event bundles.
        """
        now = now_us() if now is None else now
        out: list[dict] = []
        for role in (roles or list(self.roles)):
            info = self.roles[role]
            prev = info["last"]
            cur = _read_path(info["path"], self.max_bytes)
            if prev is None:
                out.append(self._create_snapshot(role, cur, None, now, trigger, False))
                continue
            same = (prev.get("state") == cur["state"] and prev.get("sha256") == cur.get("sha256")
                    and prev.get("uid") == cur.get("uid") and prev.get("gid") == cur.get("gid")
                    and prev.get("mode") == cur.get("mode"))
            if same:
                continue
            out.append(self._create_snapshot(role, cur, prev, now, trigger, gap))
        return out
