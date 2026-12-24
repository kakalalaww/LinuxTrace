"""Regression tests for collector tail resume/checkpoint handling.

Bug history (found 2026-12-23): Store.get_checkpoint returns the outer row
{"source","cursor","updated_us"}; tails previously treated that row as the cursor
payload.  Restarting the collector then replayed old audit/nginx logs from byte 0
and journald saw a dict where a cursor string was required.  These tests verify
that a new tail instance resumes at the saved byte offset without replaying old
lines (and without spawning journalctl).
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from linuxtrace.collectors.audit import AuditTail
from linuxtrace.collectors.bpf_tail import BpfEventTail
from linuxtrace.collectors.logs import NginxErrorTail
from linuxtrace.storage import Store
from tests.helpers import cfg_for
from tests.test_parsers import SAMPLE_CWD, SAMPLE_PATH, SAMPLE_PROCTITLE, SAMPLE_SYSCALL


def _audit_group(sec: str, serial: int) -> str:
    lines = []
    for tpl in (SAMPLE_SYSCALL, SAMPLE_CWD, SAMPLE_PATH, SAMPLE_PROCTITLE):
        lines.append(tpl.replace("1798004314.909:101", f"{sec}.123:{serial}"))
    return "\n".join(lines) + "\n"


class TailResumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = cfg_for(self.root)
        for p in ("etc", "www/static", "log", "run", "state"):
            (self.root / "root" / p).mkdir(parents=True, exist_ok=True)
        self.store = Store(self.cfg["paths"]["db_path"])

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def test_audit_tail_resumes_without_replay(self):
        p = self.cfg["paths"]["audit_log"]
        # two old serials before the first poll must be skipped (cursor starts at EOF)
        Path(p).write_text(_audit_group("1798004001", 201) + _audit_group("1798004002", 202), encoding="utf-8")
        t1 = AuditTail(self.cfg, self.store, boot="b-test")
        self.assertEqual(t1.poll(now=1000), [])
        raw = self.store.get_checkpoint("audit")
        self.assertIn("cursor", raw)
        self.assertIn("offset", raw["cursor"])
        # new serial -> emitted
        with open(p, "a", encoding="utf-8") as f: f.write(_audit_group("1798004010", 203))
        evs = t1.poll(now=2000)
        self.assertEqual([e["payload"]["audit_serial"] for e in evs], [203])
        self.assertEqual(evs[0]["payload"]["auid"], 1000)
        # simulate collector restart: new object reads nested cursor, should NOT replay old
        t2 = AuditTail(self.cfg, self.store, boot="b-test")
        self.assertEqual(t2.poll(now=3000), [])
        with open(p, "a", encoding="utf-8") as f: f.write(_audit_group("1798004020", 204))
        evs2 = t2.poll(now=4000)
        self.assertEqual([e["payload"]["audit_serial"] for e in evs2], [204])
        total = self.store.conn.execute("SELECT COUNT(*) FROM events WHERE source='audit'").fetchone()[0]
        self.assertEqual(total, 2)

    def test_audit_tail_drains_old_inode_before_rotation(self):
        p = self.cfg["paths"]["audit_log"]
        Path(p).write_text(_audit_group("1798004001", 201), encoding="utf-8")
        tail = AuditTail(self.cfg, self.store, boot="b-test")
        self.assertEqual(tail.poll(now=1000), [])
        with open(p, "a", encoding="utf-8") as f:
            f.write(_audit_group("1798004010", 202))
        os.replace(p, p + ".1")
        Path(p).write_text(_audit_group("1798004020", 203), encoding="utf-8")
        evs = tail.poll(now=2000)
        self.assertEqual([e["payload"]["audit_serial"] for e in evs], [202, 203])
        self.assertEqual(tail.checkpoint["rotations"], 1)
        self.assertEqual(tail.checkpoint["inode"], os.stat(p).st_ino)
        self.assertEqual(tail.poll(now=3000), [])

    def test_audit_tail_partial_line_is_not_read_twice(self):
        p = self.cfg["paths"]["audit_log"]
        Path(p).write_text(_audit_group("1798004001", 201), encoding="utf-8")
        tail = AuditTail(self.cfg, self.store, boot="b-test")
        self.assertEqual(tail.poll(now=1000), [])
        group = _audit_group("1798004020", 204).encode()
        half = group.index(b"\n") // 2  # split inside the first (SYSCALL) record
        with open(p, "ab") as f:
            f.write(group[:half])
        self.assertEqual(tail.poll(now=2000), [])
        with open(p, "ab") as f:
            f.write(group[half:])
        evs = tail.poll(now=3000)
        self.assertEqual([e["payload"]["audit_serial"] for e in evs], [204])
        self.assertEqual(tail.poll(now=4000), [])

    def test_nginx_error_tail_resumes_without_replay(self):
        p = self.cfg["paths"]["error_log"]
        old = "2026/12/23 06:00:01 [emerg] 123#0: bind() to 127.0.0.1:18081 failed (98: Address already in use)\n"
        Path(p).write_text(old, encoding="utf-8")
        t1 = NginxErrorTail(self.cfg, self.store, boot="b-test")
        self.assertEqual(t1.poll(now=1000), [])
        raw = self.store.get_checkpoint("nginx_error")
        self.assertIn("cursor", raw)
        new = "2026/12/23 06:00:02 [error] 456#456: *1 open() \"/var/lib/linuxtrace-lab/www/static/check.txt\" failed (13: Permission denied), client: 127.0.0.1, server: _, request: \"GET /static/check.txt HTTP/1.1\"\n"
        with open(p, "a", encoding="utf-8") as f: f.write(new)
        evs = t1.poll(now=2000)
        self.assertEqual(len(evs), 1)
        self.assertIn("permission_denied", evs[0]["payload"]["tags"])
        # restart: no replay
        t2 = NginxErrorTail(self.cfg, self.store, boot="b-test")
        self.assertEqual(t2.poll(now=3000), [])
        newer = "2026/12/23 06:00:03 [warn] 789#0: something benign\n"
        with open(p, "a", encoding="utf-8") as f: f.write(newer)
        evs2 = t2.poll(now=4000)
        self.assertEqual(len(evs2), 1)
        self.assertEqual(evs2[0]["payload"]["level"], "warn")
        total = self.store.conn.execute("SELECT COUNT(*) FROM events WHERE source='nginx_error'").fetchone()[0]
        self.assertEqual(total, 2)

    def test_bpf_tail_resumes_without_replay(self):
        p = self.cfg["paths"]["bpf_events"]
        old = json.dumps({"ts_ns": 1798004001000000000, "pid": 111, "tid": 111, "comm": "nginx", "port": 18081, "ret": -98, "errno": 98, "success": False}) + "\n"
        Path(p).write_text(old, encoding="utf-8")
        t1 = BpfEventTail(self.cfg, self.store, boot="b-test")
        self.assertEqual(t1.poll(now=1000), [])
        raw = self.store.get_checkpoint("bpf")
        self.assertIn("cursor", raw)
        new = json.dumps({"ts_ns": 1798004002000000000, "pid": 112, "tid": 112, "comm": "nginx", "port": 18081, "ret": 0, "errno": 0, "success": True}) + "\n"
        with open(p, "a", encoding="utf-8") as f: f.write(new)
        evs = t1.poll(now=2000)
        self.assertEqual(len(evs), 1); self.assertEqual(evs[0]["payload"]["port"], 18081)
        t2 = BpfEventTail(self.cfg, self.store, boot="b-test")
        self.assertEqual(t2.poll(now=3000), [])
        with open(p, "a", encoding="utf-8") as f: f.write(json.dumps({"ts_ns": 1798004003000000000, "comm": "nginx", "port": 18080, "ret": 0, "errno": 0, "success": True}) + "\n")
        evs2 = t2.poll(now=4000)
        self.assertEqual(len(evs2), 1); self.assertEqual(evs2[0]["payload"]["port"], 18080)
        total = self.store.conn.execute("SELECT COUNT(*) FROM events WHERE source='bpf'").fetchone()[0]
        self.assertEqual(total, 2)


if __name__ == "__main__":
    unittest.main()
