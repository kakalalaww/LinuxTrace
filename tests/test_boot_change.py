"""Boot-change handling tests (round 3): old-boot open incidents close as unconfirmed."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.helpers import (BOOT, T0, action_reload, cfg_for, config_changed, probe, state_nginx_reload)
from linuxtrace.collectors.collector import _handle_boot_change
from linuxtrace.correlation.engine import analyze, persist_analysis
from linuxtrace.storage import Store


class BootChangeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = cfg_for(Path(self.tmp.name))
        self.store = Store(self.cfg["paths"]["db_path"])
        events = [
            config_changed(T0), action_reload(T0 + 1_000_000), state_nginx_reload(T0 + 1_500_000),
            probe(T0 + 1_500_000, "entry", "conn_refused", error_kind="connection_refused"),
            probe(T0 + 2_500_000, "entry", "conn_refused", error_kind="connection_refused"),
        ]
        for e in events:
            with self.store.conn:
                self.store.add_event(e)
        persist_analysis(self.store, analyze(events, self.cfg), self.cfg)
        self.open_id = self.store.list_incidents(status="open")[0]["incident_id"]

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def test_close_stale_open_incidents_preserves_evidence_and_marks_unconfirmed(self):
        now = T0 + 100_000_000
        closed = self.store.close_stale_open_incidents(now, "host reboot test")
        self.assertEqual(closed, [self.open_id])
        inc = self.store.get_incident(self.open_id)
        self.assertEqual(inc["status"], "resolved")
        self.assertEqual(inc["resolved_us"], now)
        s = inc["summary"]
        self.assertEqual(s.get("resolved_by"), "boot_changed")
        self.assertIs(s.get("resolution_confirmed"), False)
        self.assertIn("host reboot test", s.get("resolved_reason", ""))
        # evidence and candidate ranking retained
        self.assertGreaterEqual(len(self.store.get_incident_candidates(self.open_id)), 1)
        self.assertGreaterEqual(len(self.store.get_incident_evidence(self.open_id)), 1)
        # idempotent: second call closes nothing
        self.assertEqual(self.store.close_stale_open_incidents(now + 1, "again"), [])

    def test_handle_boot_change_emits_event_and_only_closes_on_boot_diff(self):
        prev_hb = {"updated_us": T0 + 3_000_000, "cursor": {"boot_id": BOOT, "collector_pid": 123}}
        boot_changed, closed = _handle_boot_change(self.store, self.cfg, T0 + 100_000_000, "new-boot-xyz", prev_hb)
        self.assertTrue(boot_changed); self.assertEqual(closed, [self.open_id])
        ev = self.store.conn.execute("SELECT kind, payload_json, boot_id FROM events WHERE kind='collector.boot_changed'").fetchone()
        self.assertIsNotNone(ev); self.assertEqual(ev["boot_id"], "new-boot-xyz")
        import json
        payload = json.loads(ev["payload_json"])
        self.assertEqual(payload["previous_boot_id"], BOOT)
        self.assertEqual(payload["boot_id"], "new-boot-xyz")
        self.assertEqual(payload["closed_open_incident_ids"], [self.open_id])
        # same boot again: no change, no extra event
        same_hb = {"updated_us": T0 + 100_000_000, "cursor": {"boot_id": "new-boot-xyz", "collector_pid": 124}}
        changed2, closed2 = _handle_boot_change(self.store, self.cfg, T0 + 101_000_000, "new-boot-xyz", same_hb)
        self.assertFalse(changed2); self.assertEqual(closed2, [])
        self.assertEqual(self.store.conn.execute("SELECT COUNT(*) FROM events WHERE kind='collector.boot_changed'").fetchone()[0], 1)
        # no previous heartbeat: first startup is not a reboot
        changed3, closed3 = _handle_boot_change(self.store, self.cfg, T0 + 102_000_000, "third-boot", None)
        self.assertFalse(changed3); self.assertEqual(closed3, [])


if __name__ == "__main__":
    unittest.main()
