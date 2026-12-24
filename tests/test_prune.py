"""Retention tests (v1.3.0): prune old probe.result events while protecting incident evidence."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from linuxtrace.correlation.engine import analyze, persist_analysis
from linuxtrace.storage import Store
from tests.helpers import BOOT, T0, action_reload, cfg_for, config_changed, make_event, probe, state_nginx_reload


class PruneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = cfg_for(Path(self.tmp.name))
        self.store = Store(self.cfg["paths"]["db_path"])
        t = T0
        # protected incident evidence: entry failures + config/action/state
        base = [
            config_changed(t),
            action_reload(t + 1_000_000),
            state_nginx_reload(t + 1_500_000),
            probe(t + 1_500_000, "entry", "conn_refused", error_kind="connection_refused"),
            probe(t + 2_500_000, "entry", "conn_refused", error_kind="connection_refused"),
            probe(t + 2_500_000, "candidate", "ok", 200, True),
            probe(t + 2_500_000, "static", "ok", 200, True),
            probe(t + 2_500_000, "backend", "ok", 200, True),
        ]
        # old, unreferenced probes (outside the incident/evidence set)
        old_extra = [probe(t - 100_000_000, "entry", "ok", 200, True), probe(t - 90_000_000, "candidate", "ok", 200, True)]
        # old non-probe event must be kept
        self.old_audit = make_event(t - 80_000_000, "audit", "old-audit-1", "lt-nginx", "audit.file_write", {"auid": 1000, "euid": 0, "paths": []}, boot=BOOT)
        # recent probes must be kept
        recent = [probe(t + 200_000_000, "entry", "ok", 200, True), probe(t + 200_000_000, "static", "ok", 200, True)]
        self.all_events = base + old_extra + [self.old_audit] + recent
        self.recent_ids = [e["event_id"] for e in recent]
        for e in self.all_events:
            with self.store.conn:
                self.store.add_event(e)
                if e["kind"] == "probe.result":
                    self.store.add_probe(e["event_id"], e["payload"])
        persist_analysis(self.store, analyze(base, self.cfg), self.cfg)
        self.incident_id = self.store.list_incidents()[0]["incident_id"]
        self.old_extra_ids = [e["event_id"] for e in old_extra]
        # only evidence-referenced probe events are protected (e.g. candidate-port success), not all entry failure probes
        self.protected_ids = [r["event_id"] for r in self.store.get_incident_evidence(self.incident_id)
                              if r.get("event_kind") == "probe.result"]
        self.assertGreaterEqual(len(self.protected_ids), 1)
        self.cutoff = t + 50_000_000

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def test_dry_run_does_not_modify_and_counts_are_exact(self):
        before_events = self.store.count_events()
        before_probes = int(self.store.conn.execute("SELECT COUNT(*) FROM probes").fetchone()[0])
        res = self.store.prune_probe_history(self.cutoff, dry_run=True)
        self.assertTrue(res["dry_run"])
        # 5 base probes (1 evidence-referenced + 4 unreferenced) + 2 old extra = 7
        self.assertEqual(res["old_probe_events"], 7)
        self.assertEqual(res["protected_evidence_probe_events"], len(self.protected_ids))
        self.assertEqual(res["deletable_probe_events"], 7 - len(self.protected_ids))
        self.assertEqual(res["deleted_probe_events"], 0)
        self.assertEqual(self.store.count_events(), before_events)
        self.assertEqual(self.store.conn.execute("SELECT COUNT(*) FROM probes").fetchone()[0], before_probes)

    def test_confirm_prunes_only_unreferenced_old_probes(self):
        ev_before = self.store.count_events()
        evidence_before = len(self.store.get_incident_evidence(self.incident_id))
        res = self.store.prune_probe_history(self.cutoff, dry_run=False, vacuum=False)
        n_del = 7 - len(self.protected_ids)
        self.assertEqual(res["deleted_probe_events"], n_del)
        self.assertEqual(res["deleted_probe_rows"], n_del)
        self.assertEqual(res["events_after"], ev_before - n_del)
        # removed old unreferenced probes & probes rows
        for eid in self.old_extra_ids:
            self.assertIsNone(self.store.get_event(eid)); self.assertIsNone(self.store.get_probe(eid))
        # old evidence-referenced entry probes, recent probes, old non-probe audit all kept
        for eid in self.protected_ids + self.recent_ids + [self.old_audit["event_id"]]:
            self.assertIsNotNone(self.store.get_event(eid), eid)
        for eid in self.protected_ids + self.recent_ids:
            self.assertIsNotNone(self.store.get_probe(eid), eid)
        # incident, candidates and evidence are intact
        self.assertIsNotNone(self.store.get_incident(self.incident_id))
        self.assertEqual(len(self.store.get_incident_evidence(self.incident_id)), evidence_before)
        self.assertGreaterEqual(len(self.store.get_incident_candidates(self.incident_id)), 1)
        # idempotent second run: nothing left to delete
        res2 = self.store.prune_probe_history(self.cutoff, dry_run=False)
        self.assertEqual(res2["deletable_probe_events"], 0); self.assertEqual(res2["deleted_probe_events"], 0)
        self.assertEqual(res2["old_probe_events"], len(self.protected_ids))

    def test_vacuum_runs_on_confirm(self):
        res = self.store.prune_probe_history(self.cutoff, dry_run=False, vacuum=True)
        self.assertEqual(res["deleted_probe_events"], 7 - len(self.protected_ids))
        self.assertNotIn("vacuum_error", res)
        self.assertEqual(res["events_after"], res["events_before"] - (7 - len(self.protected_ids)))


class PruneCounterEvidenceTests(unittest.TestCase):
    """A probe referenced only from candidate counter-evidence must survive prune."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = cfg_for(Path(self.tmp.name))
        self.store = Store(self.cfg['paths']['db_path'])
        t = T0
        events = [
            config_changed(t, listen_before=(18080,), listen_after=(18080,),
                           up_before=('127.0.0.1:19090',), up_after=('127.0.0.1:19091',)),
            action_reload(t + 1_000_000), state_nginx_reload(t + 1_500_000),
            probe(t + 1_500_000, 'entry', 'http_error', 502, False, 'http_502'),
            probe(t + 1_500_000, 'backend', 'conn_refused', error_kind='connection_refused'),
            probe(t + 2_500_000, 'entry', 'http_error', 502, False, 'http_502'),
            probe(t + 2_500_000, 'backend', 'conn_refused', error_kind='connection_refused'),
        ]
        for e in events:
            with self.store.conn:
                self.store.add_event(e)
                if e['kind'] == 'probe.result':
                    self.store.add_probe(e['event_id'], e['payload'])
        persist_analysis(self.store, analyze(events, self.cfg), self.cfg)
        inc = self.store.list_incidents()[0]
        counter_ids = {x['event_id'] for c in self.store.get_incident_candidates(inc['incident_id'])
                       for x in c.get('counter_evidence', [])}
        self.counter_probe_ids = [eid for eid in counter_ids
                                  if (ev := self.store.get_event(eid)) is not None and ev['kind'] == 'probe.result']
        self.assertGreaterEqual(len(self.counter_probe_ids), 1)
        self.assertEqual(self.store.get_probe(self.counter_probe_ids[0]) is not None, True)
        self.cutoff = t + 50_000_000

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def test_counter_referenced_old_probe_is_protected(self):
        res = self.store.prune_probe_history(self.cutoff, dry_run=False, vacuum=False)
        for eid in self.counter_probe_ids:
            self.assertIsNotNone(self.store.get_event(eid))
            self.assertIsNotNone(self.store.get_probe(eid))
        self.assertGreaterEqual(res['protected_evidence_probe_events'], len(self.counter_probe_ids))
        self.assertLess(res['deleted_probe_events'], res['old_probe_events'])


if __name__ == "__main__":
    unittest.main()
