"""API/CLI contract tests (upgrade 2026-12-23).

Covers: incident detail evidence normalization (points/ts_us), CLI incident
detail no longer raising KeyError, read-only method guard, validation errors,
metrics bucket incident counts, overview mode/rule_version, newest-N events.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from linuxtrace import cli
from linuxtrace.correlation.engine import analyze, persist_analysis
from linuxtrace.lab.nginx_config import render_nginx_config
from linuxtrace.snapshots import SnapshotManager
from linuxtrace.storage import Store
from linuxtrace.timeutil import boot_id, now_us
from linuxtrace.web.server import STATIC_DIR, Handler
from tests.helpers import action_reload, cfg_for, config_changed, probe, state_nginx_reload


class ApiCliContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.cfg = cfg_for(cls.root)
        for p in ("etc", "www/static", "log", "run", "state"):
            (cls.root / "root" / p).mkdir(parents=True, exist_ok=True)
        cls.cfg_path = cls.root / "root" / "state" / "test-config.json"
        cls.cfg_path.write_text(json.dumps(cls.cfg, ensure_ascii=False), encoding="utf-8")
        # create snapshot baseline files
        Path(cls.cfg["paths"]["config_file"]).write_text(render_nginx_config(cls.cfg), encoding="utf-8")
        Path(cls.cfg["paths"]["static_file"]).write_text("linuxtrace-static-ok\n", encoding="utf-8")
        os.chmod(cls.cfg["paths"]["config_file"], 0o644); os.chmod(cls.cfg["paths"]["static_file"], 0o644)
        cls.store = Store(cls.cfg["paths"]["db_path"])
        cls.boot = boot_id()
        mgr = SnapshotManager(cls.cfg, cls.store, boot=cls.boot)
        mgr.observe("init", now=now_us() - 12_000_000, roles=["config", "static"])
        # S03-like failure 10s ago (must use the real boot_id because live overview filters by boot_id)
        T = now_us() - 10_000_000
        B = cls.boot
        events = [
            config_changed(T, boot=B), action_reload(T + 1_000_000, boot=B), state_nginx_reload(T + 1_500_000, boot=B),
            probe(T + 1_500_000, "entry", "conn_refused", error_kind="connection_refused", boot=B),
            probe(T + 1_500_000, "candidate", "ok", 200, True, boot=B),
            probe(T + 1_500_000, "static", "ok", 200, True, boot=B),
            probe(T + 1_500_000, "backend", "ok", 200, True, boot=B),
            probe(T + 2_500_000, "entry", "conn_refused", error_kind="connection_refused", boot=B),
        ]
        for e in events:
            with cls.store.conn:
                cls.store.add_event(e)
        incs = analyze(events, cls.cfg)
        persist_analysis(cls.store, incs, cls.cfg)
        cls.inc = [i for i in cls.store.list_incidents() if i["target"] == "entry"][0]
        cls.inc_id = cls.inc["incident_id"]
        handler = type("TestLinuxTraceHandler", (Handler,), {"cfg": cls.cfg, "static_dir": STATIC_DIR})
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True); cls.th.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); cls.th.join(timeout=3)
        cls.store.close(); cls.tmp.cleanup()

    def _get(self, path, method="GET"):
        req = urllib.request.Request(self.base + path, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_incident_detail_evidence_normalized(self):
        code, body = self._get(f"/api/incidents/{self.inc_id}")
        self.assertEqual(code, 200)
        d = json.loads(body)
        top = d["candidates"][0]
        self.assertEqual(top["candidate"], "listen_port_changed"); self.assertEqual(top["score"], 100)
        for r in top["reasons"]:
            self.assertIn("points", r); self.assertEqual(r["points"], r["weight"]); self.assertIn("ts_us", r); self.assertIsNotNone(r["ts_us"])
            self.assertEqual(r["event_kind"], "config.changed" if r["rule_id"] in ("service_match", "field_match", "time_proximity") else r["event_kind"])
            self.assertIn("event", r); self.assertIn("ts_iso", r["event"])

    def test_readonly_api_guards_and_validation(self):
        self.assertEqual(self._get("/api/events", "POST")[0], 405)
        self.assertEqual(self._get("/api/events?limit=0")[0], 422)
        self.assertEqual(self._get("/api/events?cursor=bad!")[0], 422)
        self.assertEqual(self._get("/api/nope")[0], 404)
        self.assertEqual(self._get("/api/incidents/nope")[0], 404)
        for path in ("/api/health", "/api/overview", "/api/events?limit=2&tail=1", "/api/snapshots", "/api/incidents", "/api/actions", "/api/metrics?range=3600&step=60"):
            code, body = self._get(path)
            self.assertEqual(code, 200, path)
            self.assertIsInstance(json.loads(body), dict)

    def test_overview_fields_tail_and_metrics(self):
        code, body = self._get("/api/overview")
        self.assertEqual(code, 200)
        ov = json.loads(body)
        self.assertEqual(ov["mode"], "test"); self.assertIn("rule_version", ov)
        self.assertEqual(ov["incidents"]["open_total"], 1); self.assertEqual(len(ov["incidents"]["open"]), 1)
        # tail=1 returns newest N in ascending order (UI reverses for newest-first display)
        code, body = self._get("/api/events?limit=3&tail=1")
        items = json.loads(body)["items"]
        self.assertEqual(len(items), 3)
        self.assertLessEqual(items[0]["ts_us"], items[-1]["ts_us"])
        # metrics bucket should include the real incident opened_us (previously always 0)
        code, body = self._get("/api/metrics?range=3600&step=60")
        met = json.loads(body)
        self.assertGreaterEqual(met["incidents_opened"], 1)
        self.assertGreaterEqual(sum(b["events"] for b in met["buckets"]), 8)
        self.assertGreaterEqual(sum(b["incidents_opened"] for b in met["buckets"]), 1)
        # source health should expose healthy + tail data when heartbeat absent -> all tails not active
        for name in ("audit", "nginx_error", "journal", "bpf"):
            self.assertIn("healthy", ov["collector"]["sources"][name])

    def test_event_search_full_history(self):
        # q searches payload/kind/source/service/source_id/event_id across the full store, not just the loaded page.
        code, body = self._get("/api/events?q=connection_refused&limit=50&tail=1")
        self.assertEqual(code, 200)
        d = json.loads(body)
        self.assertEqual(d["q"], "connection_refused")
        self.assertGreater(len(d["items"]), 0)
        for it in d["items"]:
            hay = json.dumps(it["payload"], ensure_ascii=False).lower() + " " + it["kind"].lower() + " " + it["source"].lower()
            self.assertIn("connection_refused", hay)
        # literal search: '%' must not act as a SQL wildcard
        code, body = self._get("/api/events?q=%25&limit=10")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["items"], [])
        code, body = self._get("/api/events?q=zzz-no-such-event-zzz&limit=10")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["items"], [])
        self.assertEqual(json.loads(body)["q"], "zzz-no-such-event-zzz")
        # payload match for historical semantic diff
        code, body = self._get("/api/events?q=listen_changed&limit=10")
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(json.loads(body)["items"]), 1)
        # search + source/kind filters combine with AND semantics
        code, body = self._get("/api/events?q=entry&source=probe&kind=probe.result&limit=10")
        self.assertEqual(code, 200)
        items = json.loads(body)["items"]
        self.assertGreater(len(items), 0)
        self.assertTrue(all(i["source"] == "probe" and i["kind"] == "probe.result" for i in items))
        # q length is bounded
        self.assertEqual(self._get("/api/events?q=" + "a" * 121)[0], 422)

    def test_cli_incident_detail_no_keyerror(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["--config", str(self.cfg_path), "incidents", self.inc_id])
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("listen_port_changed", out)
        self.assertIn("+25 [field_match]", out)
        self.assertIn("missing_sources", out)
        # json mode should also work and include normalized evidence
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            rc2 = cli.main(["--config", str(self.cfg_path), "incidents", self.inc_id, "--json"])
        self.assertEqual(rc2, 0)
        d = json.loads(buf2.getvalue())
        self.assertIn("candidates", d); self.assertIn("points", d["candidates"][0]["reasons"][0])


if __name__ == "__main__":
    unittest.main()
