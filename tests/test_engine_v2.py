"""Rule_version v2 candidate coverage tests: nginx_stopped and static_content_changed."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.helpers import (BOOT, T0, audit_write, cfg_for, make_event, port_closed, probe, static_changed,
                           static_content_changed, state_backend_stopped, state_nginx_stopped)
from linuxtrace.correlation.engine import analyze

RULE5 = {"service_match", "field_match", "activation", "independent_evidence", "time_proximity"}


class NginxStoppedTests(unittest.TestCase):
    def setUp(self):
        self.cfg = cfg_for(Path(tempfile.mkdtemp()))
        t = T0
        self.events = [
            state_nginx_stopped(t + 1_000_000),
            port_closed(t + 1_000_000, 18080, "nginx", 2100),
            probe(t + 1_500_000, "entry", "conn_refused", error_kind="connection_refused"),
            probe(t + 1_500_000, "static", "conn_refused", error_kind="connection_refused"),
            probe(t + 1_500_000, "candidate", "conn_refused", error_kind="connection_refused"),
            probe(t + 1_500_000, "backend", "ok", 200, True),
            probe(t + 2_500_000, "entry", "conn_refused", error_kind="connection_refused"),
            probe(t + 2_500_000, "static", "conn_refused", error_kind="connection_refused"),
            probe(t + 2_500_000, "backend", "ok", 200, True),
        ]

    def test_nginx_stopped_ranks_100_for_entry_and_static(self):
        incs = analyze(self.events, self.cfg)
        self.assertEqual(len(incs), 2)
        self.assertEqual({i["target"] for i in incs}, {"entry", "static"})
        for inc in incs:
            top = inc["candidates"][0]
            self.assertEqual(top["candidate"], "nginx_stopped")
            self.assertEqual(top["score"], 100)
            self.assertEqual(top["classification"], "strong")
            self.assertTrue(top["runtime_evidence"])
            self.assertEqual({r["rule_id"] for r in top["reasons"]}, RULE5)
            self.assertEqual(top["counter_evidence"], [])
            self.assertNotIn("backend_stopped", [c["candidate"] for c in inc["candidates"]])
            self.assertEqual(inc["missing_sources"], [])
        # independent evidence should be the healthy backend direct probe for both
        top = incs[0]["candidates"][0]
        indep = [r for r in top["reasons"] if r["rule_id"] == "independent_evidence"][0]
        self.assertIn("后端直连", indep["reason"])

    def test_backend_down_does_not_emit_nginx_stopped(self):
        t = T0
        evs = [
            state_backend_stopped(t + 1_000_000),
            probe(t + 1_500_000, "entry", "http_error", 502, False, "http_502"),
            probe(t + 1_500_000, "static", "ok", 200, True),
            probe(t + 1_500_000, "backend", "conn_refused", error_kind="connection_refused"),
            probe(t + 2_500_000, "entry", "http_error", 502, False, "http_502"),
            probe(t + 2_500_000, "backend", "conn_refused", error_kind="connection_refused"),
        ]
        incs = analyze(evs, self.cfg)
        biz = [i for i in incs if i["domain"] == "business"]
        self.assertEqual(len(biz), 1)
        self.assertNotIn("nginx_stopped", [c["candidate"] for c in biz[0]["candidates"]])
        self.assertEqual(biz[0]["candidates"][0]["candidate"], "backend_stopped")

    def test_nginx_state_transition_without_port_closed_does_not_claim_nginx_stopped(self):
        t = T0
        evs = [
            state_nginx_stopped(t + 1_000_000),
            probe(t + 1_500_000, "entry", "conn_refused", error_kind="connection_refused"),
            probe(t + 1_500_000, "backend", "ok", 200, True),
            probe(t + 2_500_000, "entry", "conn_refused", error_kind="connection_refused"),
        ]
        incs = analyze(evs, self.cfg)
        entry = [i for i in incs if i["domain"] == "business" and i["target"] == "entry"][0]
        self.assertNotIn("nginx_stopped", [c["candidate"] for c in entry["candidates"]])


class StaticContentTests(unittest.TestCase):
    def setUp(self):
        self.cfg = cfg_for(Path(tempfile.mkdtemp()))
        self.t = T0

    def _events(self, deleted=False):
        t = self.t
        spath = self.cfg["paths"]["static_file"]
        if deleted:
            fail = lambda ts: probe(ts, "static", "http_error", 404, False, "http_404")
        else:
            fail = lambda ts: probe(ts, "static", "body_mismatch", 200, False, "body_mismatch")
        return [
            static_content_changed(t, deleted=deleted, path=spath),
            audit_write(t + 50_000, path=spath, euid=0),
            probe(t + 1_500_000, "entry", "ok", 200, True),
            fail(t + 1_500_000),
            probe(t + 1_500_000, "backend", "ok", 200, True),
            probe(t + 1_500_000, "candidate", "conn_refused", error_kind="connection_refused"),
            probe(t + 2_500_000, "entry", "ok", 200, True),
            fail(t + 2_500_000),
            probe(t + 2_500_000, "backend", "ok", 200, True),
        ]

    def test_static_content_mismatch_ranks_100_and_does_not_require_bpf(self):
        incs = analyze(self._events(), self.cfg)
        biz = [i for i in incs if i["domain"] == "business"]
        self.assertEqual(len(biz), 1)
        inc = biz[0]
        self.assertEqual(inc["target"], "static")
        top = inc["candidates"][0]
        self.assertEqual(top["candidate"], "static_content_changed")
        self.assertEqual(top["score"], 100); self.assertEqual(top["classification"], "strong")
        self.assertEqual({r["rule_id"] for r in top["reasons"]}, RULE5)
        self.assertEqual(top["counter_evidence"], [])
        # static-only change: audit is present, eBPF bind is NOT an expected source
        self.assertEqual(inc["missing_sources"], [])
        self.assertIn("body_mismatch", top["summary"] + " " + " ".join(r["reason"] for r in top["reasons"]))
        self.assertNotIn("static_permission_changed", [c["candidate"] for c in inc["candidates"]])
        self.assertNotIn("config_changed_unrelated", [c["candidate"] for c in inc["candidates"]])

    def test_static_deleted_content_candidate(self):
        incs = analyze(self._events(deleted=True), self.cfg)
        biz = [i for i in incs if i["domain"] == "business"]
        self.assertEqual(len(biz), 1)
        top = biz[0]["candidates"][0]
        self.assertEqual(top["candidate"], "static_content_changed"); self.assertEqual(top["score"], 100)
        self.assertIn("删除", top["summary"])
        self.assertEqual(biz[0]["missing_sources"], [])

    def test_metadata_only_static_change_keeps_permission_candidate_and_no_bpf_missing(self):
        t = self.t
        spath = self.cfg["paths"]["static_file"]
        evs = [
            static_changed(t, mode=0o600, metadata_changes=["mode"], path=spath),
            audit_write(t + 50_000, path=spath, euid=0),
            probe(t + 1_500_000, "entry", "ok", 200, True),
            probe(t + 1_500_000, "static", "http_error", 403, False, "http_403"),
            probe(t + 2_500_000, "static", "http_error", 403, False, "http_403"),
        ]
        incs = analyze(evs, self.cfg)
        biz = [i for i in incs if i["domain"] == "business" and i["target"] == "static"]
        self.assertEqual(len(biz), 1)
        top = biz[0]["candidates"][0]
        self.assertEqual(top["candidate"], "static_permission_changed"); self.assertEqual(top["score"], 100)
        self.assertEqual(biz[0]["missing_sources"], [])


if __name__ == "__main__":
    unittest.main()
