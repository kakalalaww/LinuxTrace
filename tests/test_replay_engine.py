"""Offline replay engine tests: fixture determinism, missing-audit honesty, parser errors."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from linuxtrace.replay import load_events_jsonl, replay_events, replay_file
from tests.helpers import cfg_for

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"


class ReplayEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = cfg_for(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_audit_fixture_replays_listen_port_changed_100(self):
        events = load_events_jsonl(str(FIX / "port-change-no-audit.jsonl"))
        self.assertGreater(len(events), 10)
        self.assertNotIn("audit", {e["source"] for e in events})
        res = replay_events(events, self.cfg)
        self.assertEqual(res["mode"], "replay")
        self.assertEqual(res["rule_version"], "v3")
        self.assertEqual(res["event_count"], len(events))
        entry = [i for i in res["incidents"] if i["domain"] == "business" and i["target"] == "entry"]
        self.assertEqual(len(entry), 1)
        inc = entry[0]
        top = inc["candidates"][0]
        self.assertEqual(top["candidate"], "listen_port_changed")
        self.assertEqual(top["score"], 100)
        self.assertEqual(top["classification"], "strong")
        self.assertEqual(inc["top_candidate"], "listen_port_changed")
        self.assertIn("audit", inc["missing_sources"])
        self.assertIn("bpf", inc["missing_sources"])
        rules = {r["rule_id"] for r in top["reasons"]}
        self.assertTrue({"service_match", "field_match", "activation", "independent_evidence", "time_proximity"} <= rules)
        for r in top["reasons"]:
            self.assertIn("points", r); self.assertIn("event_id", r)
            self.assertTrue(any(e["event_id"] == r["event_id"] for e in events))
        # full incidents contain the enriched evidence rows the summary is derived from
        full = [i for i in res["incidents_full"] if i["domain"] == "business" and i["target"] == "entry"][0]
        self.assertTrue(full.get("evidence"))

    def test_replay_is_deterministic_under_input_order_and_boot(self):
        events = load_events_jsonl(str(FIX / "port-change-no-audit.jsonl"))
        a = replay_events(events, self.cfg)
        b = replay_events(list(reversed(events)), self.cfg)
        self.assertEqual(json.dumps(a["incidents"], sort_keys=True, ensure_ascii=False), json.dumps(b["incidents"], sort_keys=True, ensure_ascii=False))
        booth = events[0]["boot_id"]
        c = replay_events(events, self.cfg, boot=booth)
        self.assertEqual([i["incident_id"] for i in a["incidents"]], [i["incident_id"] for i in c["incidents"]])

    def test_full_audit_fixture_restores_identity_without_changing_ranking(self):
        miss = replay_events(load_events_jsonl(str(FIX / "port-change-no-audit.jsonl")), self.cfg)
        full = replay_events(load_events_jsonl(str(FIX / "port-change-with-audit.jsonl")), self.cfg)
        e1 = [i for i in miss["incidents"] if i["target"] == "entry"][0]
        e2 = [i for i in full["incidents"] if i["target"] == "entry"][0]
        self.assertIn("audit", e1["missing_sources"])
        self.assertNotIn("audit", e2["missing_sources"])
        self.assertEqual([(c["candidate"], c["score"]) for c in e1["candidates"]], [(c["candidate"], c["score"]) for c in e2["candidates"]])

    def test_loader_accepts_payload_json_comments_and_sorts(self):
        path = Path(self.tmp.name) / "sample.jsonl"
        a = {"boot_id": "boot-x", "ts_us": 200, "source": "audit", "source_id": "b", "service": "lt-nginx", "kind": "audit.file_write", "payload": {"x": 1}}
        b = {"boot_id": "boot-x", "ts_us": 100, "source": "audit", "source_id": "a", "service": "lt-nginx", "kind": "audit.file_write", "payload_json": json.dumps({"x": 2})}
        path.write_text("# comment\n\n" + json.dumps(a) + "\n" + json.dumps(b) + "\n", encoding="utf-8")
        evs = load_events_jsonl(str(path))
        self.assertEqual([e["source_id"] for e in evs], ["a", "b"])
        self.assertEqual(evs[0]["payload"], {"x": 2})
        self.assertTrue(all("event_id" in e and "ingest_mono_ns" in e for e in evs))
        res = replay_file(str(path), self.cfg)
        self.assertEqual(res["event_count"], 2)

    def test_loader_rejects_bad_json_and_missing_required_fields(self):
        p1 = Path(self.tmp.name) / "bad.jsonl"; p1.write_text("{not json}\n", encoding="utf-8")
        with self.assertRaises(ValueError) as cm:
            load_events_jsonl(str(p1))
        self.assertIn("invalid JSON", str(cm.exception))
        p2 = Path(self.tmp.name) / "missing.jsonl"; p2.write_text(json.dumps({"ts_us": 1}) + "\n", encoding="utf-8")
        with self.assertRaises(ValueError) as cm2:
            load_events_jsonl(str(p2))
        self.assertIn("missing field", str(cm2.exception))


if __name__ == "__main__":
    unittest.main()
