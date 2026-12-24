"""Incremental Linux Audit log reader and multi-record merger.

Reads /var/log/audit/audit.log directly (root-only), groups records by audit
serial, filters to the dedicated lab key, and emits one standard event per
audit event with identity/path fields.  Raw text lines are preserved in payload
for evidence.  No inference is made about login identity when auid is unset.
"""
from __future__ import annotations

import os
import re
from collections import OrderedDict

from ..storage import Store
from ..timeutil import boot_id, mono_ns, now_us, stable_event_id

_HEAD_RE = re.compile(r"^type=(?P<type>\w+)\s+msg=audit\((?P<sec>\d+)\.(?P<frac>\d+):(?P<serial>\d+)\):\s*(?P<rest>.*)$")
_KV_RE = re.compile(r"""([A-Za-z_][A-Za-z0-9_]*)=("[^"]*"|'[^']*'|\S+)""")
_SERIAL_RE = re.compile(r"audit\((\d+)\.(\d+):(\d+)\)")

_SYSCALL_NAMES = {
    0: "read", 1: "write", 2: "open", 3: "close", 4: "stat", 5: "fstat", 6: "lstat", 8: "lseek",
    18: "pwrite64", 59: "execve", 76: "truncate", 77: "ftruncate", 82: "rename", 83: "mkdir",
    84: "rmdir", 85: "creat", 86: "link", 87: "unlink", 88: "symlink", 90: "chmod", 91: "fchmod",
    92: "chown", 93: "fchown", 94: "lchown", 188: "setxattr", 189: "lsetxattr", 190: "fsetxattr",
    257: "openat", 258: "mkdirat", 260: "fchownat", 263: "unlinkat", 264: "renameat", 265: "linkat",
    266: "symlinkat", 268: "fchmodat", 316: "renameat2", 437: "openat2",
}

UNSET_AUID = 4294967295


def _unquote(v: str) -> str:
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        v = v[1:-1]
    return v.replace('\\"', '"').replace("\\\\", "\\")


def _kv(rest: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _KV_RE.finditer(rest):
        out[m.group(1)] = _unquote(m.group(2))
    return out


def _to_int(v: str | None) -> int | None:
    if v is None:
        return None
    try:
        return int(v, 0)
    except (ValueError, TypeError):
        return None


def _audit_ts_us(sec: str, frac: str) -> int:
    return int(sec) * 1_000_000 + int((frac + "000000")[:6])


def parse_audit_lines(lines: list[str]) -> list[dict]:
    """Parse raw audit.log lines into grouped parsed records keyed by serial."""
    groups: "OrderedDict[int, dict]" = OrderedDict()
    for line in lines:
        m = _HEAD_RE.match(line)
        if not m:
            continue
        serial = int(m.group("serial"))
        g = groups.setdefault(serial, {"serial": serial, "ts_us": _audit_ts_us(m.group("sec"), m.group("frac")),
                                       "records": [], "raw": []})
        g["records"].append({"type": m.group("type"), "fields": _kv(m.group("rest"))})
        g["raw"].append(line[:4000])
    return list(groups.values())


def _normalise_group(g: dict, audit_key: str) -> dict | None:
    recs = g["records"]
    syscall_recs = [r for r in recs if r["type"] in ("SYSCALL", "SECCOMP")]
    keys = []
    for r in recs:
        k = r["fields"].get("key")
        if k and audit_key in k:
            keys.append(k)
    if not syscall_recs:
        return None
    # Filter strictly to the dedicated lab key.
    if not any(audit_key in (k or "") for k in keys):
        return None
    sc = syscall_recs[0]["fields"]
    paths = []
    for r in recs:
        if r["type"] == "PATH":
            f = r["fields"]
            paths.append({
                "item": _to_int(f.get("item")), "name": f.get("name", ""), "nametype": f.get("nametype", ""),
                "inode": _to_int(f.get("inode")), "dev": f.get("dev"), "mode": f.get("mode"),
                "ouid": _to_int(f.get("ouid")), "ogid": _to_int(f.get("ogid")),
            })
    cwd = next((r["fields"].get("cwd") for r in recs if r["type"] == "CWD"), None)
    proctitle = next((r["fields"].get("proctitle") for r in recs if r["type"] == "PROCTITLE"), None)
    auid = _to_int(sc.get("auid"))
    payload = {
        "audit_serial": g["serial"],
        "audit_ts_us": g["ts_us"],
        "syscall": _to_int(sc.get("syscall")),
        "syscall_name": _SYSCALL_NAMES.get(_to_int(sc.get("syscall")) or -1, f"syscall_{sc.get('syscall')}"),
        "success": sc.get("success", "?"),
        "exit": _to_int(sc.get("exit")),
        "auid": None if auid in (None, UNSET_AUID) else auid,
        "auid_unset": auid in (None, UNSET_AUID),
        "uid": _to_int(sc.get("uid")), "euid": _to_int(sc.get("euid")), "suid": _to_int(sc.get("suid")),
        "gid": _to_int(sc.get("gid")), "egid": _to_int(sc.get("egid")),
        "pid": _to_int(sc.get("pid")), "ppid": _to_int(sc.get("ppid")),
        "comm": sc.get("comm"), "exe": sc.get("exe"), "tty": sc.get("tty"), "ses": _to_int(sc.get("ses")),
        "key": (keys[0] if keys else None), "paths": paths, "cwd": cwd,
        "proctitle": proctitle, "records": [r["type"] for r in recs],
    }
    return payload


def _find_path_by_inode(path: str, inode: int) -> str | None:
    """Find a rotated sibling (audit.log.1...) that still owns the old inode."""
    directory = os.path.dirname(path) or "."
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                try:
                    if entry.stat(follow_symlinks=False).st_ino == inode:
                        return entry.path
                except OSError:
                    continue
    except OSError:
        pass
    return None


class AuditTail:
    def __init__(self, cfg: dict, store: Store, boot: str | None = None):
        self.cfg = cfg; self.store = store; self.boot = boot or boot_id()
        self.path = cfg["paths"]["audit_log"]
        self.key = cfg["collection"]["audit_key"]
        raw_cp = store.get_checkpoint("audit")
        # Store.get_checkpoint returns {"source","cursor","updated_us"}; the cursor payload is nested.
        self.checkpoint = (raw_cp or {}).get("cursor") or None
        self.carry = b""
        self.pending_groups: dict[int, dict] = {}

    def poll(self, now: int | None = None) -> list[dict]:
        now = now or now_us()
        try:
            st = os.stat(self.path)
        except OSError:
            return []
        inode = int(st.st_ino); size = int(st.st_size)
        cp = self.checkpoint or {}
        if not cp:
            self.checkpoint = {"inode": inode, "offset": size, "rotations": 0}
            with self.store.conn:
                self.store.set_checkpoint("audit", self.checkpoint, now)
            return []
        offset = int(cp.get("offset", 0)); rotations = int(cp.get("rotations", 0))
        inode_changed = cp.get("inode") != inode
        truncated = size < offset
        if inode_changed or truncated:
            if inode_changed:
                # auditd renames audit.log -> audit.log.1 and creates a new file.
                # Drain the unread remainder of the old inode before switching;
                # otherwise an event written just before rotation is lost forever.
                old_path = _find_path_by_inode(self.path, int(cp.get("inode", -1)))
                if old_path:
                    try:
                        with open(old_path, "rb") as oldf:
                            oldf.seek(offset)
                            self.carry += oldf.read()
                    except OSError:
                        pass
            elif truncated:
                # copytruncate cannot be drained (old bytes are gone); do not splice
                # an old partial line into the rewritten file.
                self.carry = b""
            offset = 0; rotations += 1
        if size <= offset and not inode_changed and not truncated:
            return []
        try:
            chunk = b""
            if size > offset:
                with open(self.path, "rb") as f:
                    f.seek(offset)
                    chunk = f.read(2 * 1024 * 1024)
        except OSError:
            return []
        data = self.carry + chunk
        last_nl = data.rfind(b"\n")
        if last_nl == -1:
            self.carry = data
            self.checkpoint = {"inode": inode, "offset": offset + len(chunk), "rotations": rotations}
            with self.store.conn:
                self.store.set_checkpoint("audit", self.checkpoint, now)
            return []
        consumed = data[:last_nl + 1]
        self.carry = data[last_nl + 1:]
        # Checkpoint is the number of bytes read from the new file (carry bytes
        # may sit before them in memory); otherwise a partial line is re-read
        # and concatenated with itself on the next poll.
        new_offset = offset + len(chunk)
        lines = consumed.decode("utf-8", "replace").splitlines()
        # include pending incomplete groups from the previous poll
        groups = parse_audit_lines(lines)
        merged: dict[int, dict] = {}
        for g in list(self.pending_groups.values()) + groups:
            cur = merged.get(g["serial"])
            if cur is None:
                merged[g["serial"]] = {"serial": g["serial"], "ts_us": g["ts_us"], "records": list(g["records"]), "raw": list(g["raw"])}
            else:
                cur["records"].extend(g["records"]); cur["raw"].extend(g["raw"]); cur["ts_us"] = min(cur["ts_us"], g["ts_us"])
        self.pending_groups = {}
        out: list[dict] = []
        for serial, g in merged.items():
            has_sc = any(r["type"] in ("SYSCALL", "SECCOMP") for r in g["records"])
            has_path = any(r["type"] == "PATH" for r in g["records"])
            keyed = any(self.key in (r["fields"].get("key") or "") for r in g["records"])
            if has_sc and keyed and not has_path:
                # PATH records can arrive in a later read; do not emit a partial
                # event without paths, and never drop the held group across polls.
                self.pending_groups[serial] = g
                continue
            payload = _normalise_group(g, self.key)
            if payload is None:
                continue
            source_id = f"audit:{serial}"
            ev = {
                "event_id": stable_event_id(self.boot, "audit", source_id),
                "boot_id": self.boot, "ts_us": int(g["ts_us"]), "ingest_mono_ns": mono_ns(),
                "source": "audit", "source_id": source_id, "service": "lt-nginx",
                "kind": "audit.file_write", "payload": payload, "raw_ref": f"audit:{serial}",
            }
            with self.store.conn:
                eid = self.store.add_event(ev)
            if eid is not None:
                out.append(ev)
        self.checkpoint = {"inode": inode, "offset": new_offset, "rotations": rotations}
        with self.store.conn:
            self.store.set_checkpoint("audit", self.checkpoint, now)
        return out
