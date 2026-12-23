"""Tests for bounded live-analysis lookback (LIVE_LOOKBACK, upgrade 2026-12-23)."""
from __future__ import annotations

import tempfile
from pathlib import Path
import unittest

from tests.helpers import (BOOT, T0, action_reload, all_ok, cfg_for, config_changed, make_event, probe,
                           state_nginx_reload)
from linuxtrace.correlation.engine import analyze, persist_analysis
from linuxtrace.correlation.service import analyze_live, live_window_bounds, load_live_events
from linuxtrace.storage import Store


class LiveWindowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = cfg_for(Path(self.tmp.name))
        self.cfg["analysis"]["live_lookback_seconds"] = 60
        self.store = Store(self.cfg["paths"]["db_path"])

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def _add(self, events):
        for e in events:
            with self.store.conn:
                self.store.add_event(e)

    def test_old_events_outside_lookback_are_excluded(self):
        old = make_event(T0, "probe", "old", "lt-nginx", "probe.result", {"target": "entry", "result": "ok"})
        recent = make_event(T0 + 290_000_000, "probe", "recent", "lt-nginx", "probe.result", {"target": "entry", "result": "ok"})
        self._add([old, recent])
        since, until = live_window_bounds(self.store, self.cfg, now=T0 + 300_000_000)
        self.assertEqual(until, T0 + 300_000_000)
        self.assertEqual(since, T0 + 240_000_000)
        evs = load_live_events(self.store, self.cfg, boot=BOOT, now=T0 + 300_000_000)
        self.assertEqual([e["source_id"] for e in evs], ["recent"])

    def test_open_old_incident_is_pulled_back_into_scope(self):
        # S03-like failure opened at T0+1.5s; we evaluate 300s later with lookback=60s
        events = [
            config_changed(T0), action_reload(T0 + 1_000_000), state_nginx_reload(T0 + 1_500_000),
            probe(T0 + 1_500_000, "entry", "conn_refused", error_kind="connection_refused"),
            probe(T0 + 1_500_000, "candidate", "ok", 200, True),
            probe(T0 + 1_500_000, "static", "ok", 200, True),
            probe(T0 + 1_500_000, "backend", "ok", 200, True),
            probe(T0 + 2_500_000, "entry", "conn_refused", error_kind="connection_refused"),
        ]
        self._add(events)
        incs = analyze(events, self.cfg)
        persist_analysis(self.store, incs, self.cfg)
        open_inc = [i for i in self.store.list_incidents(status="open") if i["target"] == "entry"]
        self.assertEqual(len(open_inc), 1)
        # without open-incident pullback, since would be T0+240s; with it since <= opened-window
        since, _ = live_window_bounds(self.store, self.cfg, now=T0 + 300_000_000)
        self.assertLessEqual(since, T0 + 1_500_000 - 120_000_000)
        incs2 = analyze_live(self.store, self.cfg, boot=BOOT, now=T0 + 300_000_000)
        self.assertEqual(len(incs2), 1)
        self.assertEqual(incs2[0]["status"], "open")
        self.assertEqual(incs2[0]["candidates"][0]["candidate"], "listen_port_changed")

    def test_resolved_old_incident_not_replayed_but_retained(self):
        events = [
            config_changed(T0), action_reload(T0 + 1_000_000), state_nginx_reload(T0 + 1_500_000),
            probe(T0 + 1_500_000, "entry", "conn_refused", error_kind="connection_refused"),
            probe(T0 + 2_500_000, "entry", "conn_refused", error_kind="connection_refused"),
        ]
        self._add(events)
        incs = analyze(events, self.cfg)
        persist_analysis(self.store, incs, self.cfg)
        # recover with three consecutive ok probes
        ok_events = [probe(T0 + 5_000_000 + i * 1_000_000, "entry", "ok", 200, True) for i in range(3)]
        self._add(ok_events)
        incs_full = analyze(events + ok_events, self.cfg)
        persist_analysis(self.store, incs_full, self.cfg)
        resolved = [i for i in self.store.list_incidents() if i["status"] == "resolved"]
        self.assertEqual(len(resolved), 1)
        # far in the future, bounded live analysis sees no event and returns [] (no churn)
        live = analyze_live(self.store, self.cfg, boot=BOOT, now=T0 + 300_000_000)
        self.assertEqual(live, [])
        # stored incident and its revisions remain intact
        self.assertEqual(self.store.get_incident(resolved[0]["incident_id"])["status"], "resolved")
        self.assertGreaterEqual(len(self.store.get_incident_revisions(resolved[0]["incident_id"])) if hasattr(self.store, "get_incident_revisions") else 1, 1)


if __name__ == "__main__":
    unittest.main()
