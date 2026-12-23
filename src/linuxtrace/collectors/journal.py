"""Cursor-based journald reader for the two independent lab services.

Uses journalctl JSON output and --after-cursor so restart/rotation/duplicate
handling stays deterministic.  Starts at current tail on first run.
"""
from __future__ import annotations

import json
import shutil
import subprocess

from ..storage import Store
from ..timeutil import boot_id, mono_ns, now_us, short_hash, stable_event_id


class JournalTail:
    def __init__(self, cfg: dict, store: Store, boot: str | None = None):
        self.cfg = cfg; self.store = store; self.boot = boot or boot_id()
        self.units = [cfg["service"]["unit"], cfg["service"]["backend_unit"]]
        raw_cp = store.get_checkpoint("journal")
        # nested: outer checkpoint row -> inner cursor payload {"cursor": "..."}
        self.checkpoint = (raw_cp or {}).get("cursor") or None
        self.journalctl = shutil.which("journalctl") or "/usr/bin/journalctl"
        self.error = ""

    def _run(self, args: list[str], timeout: float = 8.0) -> list[dict]:
        try:
            p = subprocess.run([self.journalctl] + args, capture_output=True, text=True, timeout=timeout, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return []
        if p.returncode != 0:
            self.error = (p.stderr or "").strip()[:300]
            return []
        self.error = ""
        out = []
        for line in (p.stdout or "").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def _unit_args(self) -> list[str]:
        args: list[str] = []
        for u in self.units:
            args += ["-u", u]
        return args

    def poll(self, now: int | None = None) -> list[dict]:
        now = now or now_us()
        cp = self.checkpoint or {}
        cursor = cp.get("cursor")
        if not cursor:
            # initialize at current tail; do not replay historic entries
            recs = self._run(self._unit_args() + ["-o", "json", "--no-pager", "-n", "1"], timeout=6.0)
            if recs:
                cursor = recs[-1].get("__CURSOR")
                self.checkpoint = {"cursor": cursor or ""}
                with self.store.conn:
                    self.store.set_checkpoint("journal", self.checkpoint, now)
            return []
        recs = self._run(self._unit_args() + ["--after-cursor=" + cursor, "-o", "json", "--no-pager", "-n", "300"])
        if not recs:
            with self.store.conn:
                self.store.set_checkpoint("journal", self.checkpoint or {"cursor": cursor}, now)
            return []
        out: list[dict] = []
        last_cursor = cursor
        for rec in recs:
            cur = rec.get("__CURSOR") or ""
            if not cur:
                continue
            last_cursor = cur
            unit = rec.get("_SYSTEMD_UNIT") or rec.get("UNIT") or ""
            if unit and unit not in self.units:
                continue
            message = rec.get("MESSAGE")
            if isinstance(message, list):
                message = bytes(int(x) for x in message).decode("utf-8", "replace")
            message = str(message if message is not None else "")
            if len(message) > 4000:
                message = message[:4000]
            ts_raw = rec.get("__REALTIME_TIMESTAMP")
            try:
                ts_us = int(ts_raw) if ts_raw is not None else now
            except (ValueError, TypeError):
                ts_us = now
            priority = rec.get("PRIORITY")
            try:
                priority_i = int(priority) if priority is not None else 6
            except (ValueError, TypeError):
                priority_i = 6
            sid = "journal:" + short_hash(cur, 24)
            svc = self.cfg["service"]["backend_id"] if unit == self.cfg["service"]["backend_unit"] else self.cfg["service"]["id"]
            payload = {"unit": unit, "priority": priority_i, "message": message,
                       "identifier": rec.get("SYSLOG_IDENTIFIER") or rec.get("_COMM") or "",
                       "pid": rec.get("_PID"), "comm": rec.get("_COMM") or "", "cursor_hash": short_hash(cur, 24)}
            ev = {
                "event_id": stable_event_id(self.boot, "journal", sid),
                "boot_id": self.boot, "ts_us": int(ts_us), "ingest_mono_ns": mono_ns(),
                "source": "journal", "source_id": sid, "service": svc,
                "kind": "journal.entry", "payload": payload, "raw_ref": "journald",
            }
            with self.store.conn:
                eid = self.store.add_event(ev)
            if eid is not None:
                out.append(ev)
        self.checkpoint = {"cursor": last_cursor}
        with self.store.conn:
            self.store.set_checkpoint("journal", self.checkpoint, now)
        return out
