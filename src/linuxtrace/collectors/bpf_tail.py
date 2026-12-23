"""Tail JSONL bind events produced by the optional eBPF loader."""
from __future__ import annotations

import json
import os

from ..storage import Store
from ..timeutil import boot_id, mono_ns, now_us, short_hash, stable_event_id


class BpfEventTail:
    def __init__(self, cfg: dict, store: Store, boot: str | None = None):
        self.cfg = cfg; self.store = store; self.boot = boot or boot_id()
        self.path = cfg["paths"]["bpf_events"]
        raw_cp = store.get_checkpoint("bpf")
        self.checkpoint = (raw_cp or {}).get("cursor") or None
        self.carry = ""

    def poll(self, now: int | None = None) -> list[dict]:
        now = now or now_us()
        try:
            st = os.stat(self.path)
        except OSError:
            return []
        inode = int(st.st_ino); size = int(st.st_size)
        cp = self.checkpoint or {}
        if not cp:
            self.checkpoint = {"inode": inode, "offset": size, "lines": 0}
            with self.store.conn:
                self.store.set_checkpoint("bpf", self.checkpoint, now)
            return []
        offset = int(cp.get("offset", 0)); line_no = int(cp.get("lines", 0))
        if cp.get("inode") != inode or size < offset:
            offset = 0
        if size <= offset:
            return []
        try:
            with open(self.path, "rb") as f:
                f.seek(offset); chunk = f.read(1024 * 1024)
        except OSError:
            return []
        last_nl = chunk.rfind(b"\n")
        if last_nl == -1:
            return []
        consumed = chunk[:last_nl + 1]
        new_offset = offset + len(consumed)
        out: list[dict] = []
        for raw in consumed.decode("utf-8", "replace").splitlines():
            line_no += 1
            line = raw.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            sid = f"bpf:{inode}:{line_no}"
            ts_ns = rec.get("ts_ns")
            if isinstance(ts_ns, (int, float)) and ts_ns > 0:
                ts_us = int(ts_ns // 1000)
            else:
                ts_us = now
            payload = dict(rec)
            payload["source_file"] = self.path
            payload["line_no"] = line_no
            ev = {
                "event_id": stable_event_id(self.boot, "bpf", sid),
                "boot_id": self.boot, "ts_us": int(ts_us), "ingest_mono_ns": mono_ns(),
                "source": "bpf", "source_id": sid, "service": self.cfg["service"]["id"],
                "kind": "bpf.bind", "payload": payload, "raw_ref": f"file:{self.path}:{line_no}",
            }
            with self.store.conn:
                eid = self.store.add_event(ev)
            if eid is not None:
                out.append(ev)
        self.checkpoint = {"inode": inode, "offset": new_offset, "lines": line_no}
        with self.store.conn:
            self.store.set_checkpoint("bpf", self.checkpoint, now)
        return out
