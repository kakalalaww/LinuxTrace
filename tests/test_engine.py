from __future__ import annotations

import tempfile
import unittest

from linuxtrace.config import make_test_config
from linuxtrace.correlation.engine import analyze, persist_analysis
from linuxtrace.replay import replay_events
from linuxtrace.storage import Store
from tests.helpers import (
    BOOT,
    T0,
    action_check,
    action_reload,
    audit_write,
    config_changed,
    log_error,
    port_opened,
    probe,
    state_backend_stopped,
    state_nginx_reload,
    static_changed,
)


def _one(incs, predicate=lambda i: True):
    found = [i for i in incs if predicate(i)]
    assert len(found) == 1, f"expected 1 incident, got {[(i['incident_id'], i['status']) for i in incs]}"
    return found[0]


def _top(inc):
    return inc["candidates"][0]


class EngineS03(unittest.TestCase):
    def setUp(self):
        self.cfg = make_test_config(tempfile.mkdtemp())
        t0 = T0
        self.events = [
            config_changed(t0),
            audit_write(t0 + 50_000),
            action_reload(t0 + 1_000_000),
            state_nginx_reload(t0 + 1_500_000),
            port_opened(t0 + 1_500_000, 18081, "nginx", 2200),
            probe(t0 + 1_500_000, "entry", "conn_refused", error_kind="connection_refused"),
            probe(t0 + 1_500_000, "candidate", "ok", 200, True),
            probe(t0 + 1_500_000, "static", "ok", 200, True),
            probe(t0 + 1_500_000, "backend", "ok", 200, True),
            probe(t0 + 2_500_000, "entry", "conn_refused", error_kind="connection_refused"),
            probe(t0 + 2_500_000, "candidate", "ok", 200, True),
        ]

    def test_s03_listen_port_top_candidate_100(self):
        incs = analyze(self.events, self.cfg)
        inc = _one(incs, lambda i: i["domain"] == "business")
        self.assertEqual(inc["target"], "entry")
        self.assertEqual(inc["status"], "open")
        top = _top(inc)
        self.assertEqual(top["candidate"], "listen_port_changed")
        self.assertEqual(top["score"], 100)
        self.assertEqual(top["classification"], "strong")
        self.assertTrue(top["runtime_evidence"])
        rule_ids = {r["rule_id"] for r in top["reasons"]}
        self.assertEqual(rule_ids, {"service_match", "field_match", "activation", "independent_evidence", "time_proximity"})
        self.assertEqual(len([i for i in incs if i["domain"] == "publish"]), 0)
        self.assertIn("bpf", inc["missing_sources"])
        self.assertNotIn("audit", inc["missing_sources"])
        self.assertEqual(top["counter_evidence"], [])

    def test_deterministic_and_persist_revision(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = make_test_config(d)
            st = Store(cfg["paths"]["db_path"])
            no_audit = [e for e in self.events if e["source"] != "audit"]
            for e in no_audit:
                with st.conn:
                    st.add_event(e)
            incs = analyze(st.fetch_events(), cfg)
            self.assertIn("audit", incs[0]["missing_sources"])
            persist_analysis(st, incs, cfg)
            inc = st.list_incidents()[0]
            self.assertEqual(inc["revision"], 1)
            persist_analysis(st, analyze(st.fetch_events(), cfg), cfg)
            self.assertEqual(st.get_incident(inc["incident_id"])["revision"], 1)
            # late audit arrives -> revision 2 while revision 1 evidence stays retained
            missing = audit_write(T0 + 60_000)
            with st.conn:
                st.add_event(missing)
            incs2 = analyze(st.fetch_events(), cfg)
            persist_analysis(st, incs2, cfg)
            inc2 = st.get_incident(inc["incident_id"])
            self.assertEqual(inc2["revision"], 2)
            old_rev_evidence = st.conn.execute("SELECT COUNT(*) FROM incident_evidence WHERE incident_id=? AND revision=1", (inc["incident_id"],)).fetchone()[0]
            new_rev_evidence = st.conn.execute("SELECT COUNT(*) FROM incident_evidence WHERE incident_id=? AND revision=2", (inc["incident_id"],)).fetchone()[0]
            self.assertGreater(old_rev_evidence, 0)
            self.assertGreater(new_rev_evidence, 0)
            st.close()

    def test_same_input_same_ranking(self):
        a = analyze(list(reversed(self.events)), self.cfg)
        b = analyze(self.events, self.cfg)
        self.assertEqual([(i["incident_id"], [(c["candidate"], c["score"]) for c in i["candidates"]]) for i in a],
                         [(i["incident_id"], [(c["candidate"], c["score"]) for c in i["candidates"]]) for i in b])

    def test_missing_audit_makes_operator_unknown(self):
        events = [e for e in self.events if e["source"] != "audit"]
        inc = _one(analyze(events, self.cfg))
        self.assertIn("audit", inc["missing_sources"])
        self.assertEqual(_top(inc)["score"], 100)


class EnginePublish(unittest.TestCase):
    def setUp(self):
        self.cfg = make_test_config(tempfile.mkdtemp())

    def test_s05_bind_failure_no_business_incident(self):
        t0 = T0
        r = t0 + 1_000_000
        events = [
            config_changed(t0),
            audit_write(t0 + 50_000),
            action_check(t0 + 500_000, ok=True, rc=0),
            action_reload(r),
            log_error(r + 300_000, ["bind_failed", "address_in_use"]),
            probe(r + 500_000, "entry", "ok", 200, True),
            probe(r + 500_000, "static", "ok", 200, True),
            probe(r + 500_000, "backend", "ok", 200, True),
            probe(r + 500_000, "candidate", "remote_disconnected"),
            probe(r + 1_500_000, "entry", "ok", 200, True),
        ]
        incs = analyze(events, self.cfg)
        self.assertEqual([i for i in incs if i["domain"] == "business"], [])
        pub = _one(incs, lambda i: i["domain"] == "publish")
        self.assertEqual(pub["kind"], "publish_failed")
        self.assertEqual(pub["status"], "open")
        top = _top(pub)
        self.assertEqual(top["candidate"], "bind_conflict")
        self.assertEqual(top["score"], 100)
        self.assertEqual(top["classification"], "strong")
        self.assertIn("bind_failed", {r["rule_id"] for r in top["reasons"]})
        self.assertIn("old_service_alive", {r["rule_id"] for r in top["reasons"]})

    def test_s04_check_failure(self):
        t0 = T0
        events = [config_changed(t0, listen_before=(18080,), listen_after=(18080,), changed_fields=[]),
                  audit_write(t0 + 50_000),
                  action_check(t0 + 500_000, ok=False, rc=1),
                  probe(t0 + 1_500_000, "entry", "ok", 200, True),
                  probe(t0 + 1_500_000, "static", "ok", 200, True),
                  probe(t0 + 1_500_000, "backend", "ok", 200, True)]
        incs = analyze(events, self.cfg)
        self.assertEqual([i for i in incs if i["domain"] == "business"], [])
        pub = _one(incs, lambda i: i["domain"] == "publish")
        self.assertEqual(pub["kind"], "config_check_failed")
        top = _top(pub)
        self.assertEqual(top["candidate"], "invalid_configuration")
        self.assertEqual(top["score"], 100)
        self.assertIn("check_failed", {r["rule_id"] for r in top["reasons"]})

    def test_publish_resolved_by_later_applied_reload(self):
        t0 = T0; r = t0 + 1_000_000
        events = [config_changed(t0), action_reload(r), log_error(r + 300_000, ["bind_failed", "address_in_use"]),
                  probe(r + 500_000, "entry", "ok", 200, True),
                  action_reload(r + 5_000_000), state_nginx_reload(r + 5_500_000, worker_pid=3300),
                  probe(r + 6_000_000, "entry", "ok", 200, True)]
        incs = analyze(events, self.cfg)
        pub = _one(incs, lambda i: i["domain"] == "publish")
        self.assertEqual(pub["status"], "resolved")
        self.assertIsNotNone(pub["resolved_us"])
        # only one publish incident, not a second one for the successful reload
        self.assertEqual(len([i for i in incs if i["domain"] == "publish"]), 1)


class EngineOtherCauses(unittest.TestCase):
    def setUp(self):
        self.cfg = make_test_config(tempfile.mkdtemp())

    def test_s06_upstream_changed(self):
        t0 = T0
        events = [config_changed(t0, up_before=(("127.0.0.1:19090"),), up_after=(("127.0.0.1:19091"),)),
                  audit_write(t0 + 50_000), action_reload(t0 + 1_000_000), state_nginx_reload(t0 + 1_500_000),
                  log_error(t0 + 1_600_000, ["upstream_connect_failed"], "connect() failed (111: Connection refused) while connecting to upstream, upstream: \"http://127.0.0.1:19091/health\"", level="error"),
                  probe(t0 + 2_000_000, "entry", "http_error", 502, False, "http_502"),
                  probe(t0 + 2_000_000, "backend", "ok", 200, True),
                  probe(t0 + 2_000_000, "static", "ok", 200, True),
                  probe(t0 + 2_000_000, "candidate", "conn_refused"),
                  probe(t0 + 3_000_000, "entry", "http_error", 502, False, "http_502")]
        inc = _one(analyze(events, self.cfg), lambda i: i["domain"] == "business")
        top = _top(inc)
        self.assertEqual(top["candidate"], "upstream_changed")
        self.assertEqual(top["score"], 100)
        self.assertEqual(top["classification"], "strong")
        self.assertIn("independent_evidence", {r["rule_id"] for r in top["reasons"]})

    def test_s07_backend_stopped_no_config(self):
        t0 = T0
        events = [probe(t0, "entry", "ok", 200, True), probe(t0, "backend", "ok", 200, True),
                  state_backend_stopped(t0 + 1_000_000),
                  log_error(t0 + 1_100_000, ["upstream_connect_failed"], "connect() failed (111: Connection refused) while connecting to upstream", level="error"),
                  probe(t0 + 1_500_000, "entry", "http_error", 502, False, "http_502"),
                  probe(t0 + 1_500_000, "backend", "conn_refused", error_kind="connection_refused"),
                  probe(t0 + 1_500_000, "static", "ok", 200, True),
                  probe(t0 + 1_500_000, "candidate", "conn_refused"),
                  probe(t0 + 2_500_000, "entry", "http_error", 502, False, "http_502")]
        inc = _one(analyze(events, self.cfg), lambda i: i["domain"] == "business")
        top = _top(inc)
        self.assertEqual(top["candidate"], "backend_stopped")
        self.assertEqual(top["score"], 100)
        self.assertEqual(top["classification"], "strong")

    def test_s09_unrelated_config_is_insufficient(self):
        t0 = T0
        events = [probe(t0, "entry", "ok", 200, True),
                  config_changed(t0 + 500_000, listen_before=(18080,), listen_after=(18080,), up_before=("127.0.0.1:19090",), up_after=("127.0.0.1:19090",), changed_fields=[]),
                  audit_write(t0 + 550_000),
                  state_backend_stopped(t0 + 1_000_000),
                  probe(t0 + 1_500_000, "entry", "http_error", 502, False, "http_502"),
                  probe(t0 + 1_500_000, "backend", "conn_refused", error_kind="connection_refused"),
                  probe(t0 + 1_500_000, "static", "ok", 200, True),
                  probe(t0 + 1_500_000, "candidate", "conn_refused"),
                  probe(t0 + 2_500_000, "entry", "http_error", 502, False, "http_502")]
        inc = _one(analyze(events, self.cfg), lambda i: i["domain"] == "business")
        top = _top(inc)
        self.assertEqual(top["candidate"], "backend_stopped")
        self.assertEqual(top["score"], 100)
        low = [c for c in inc["candidates"] if c["candidate"] == "config_changed_unrelated"]
        self.assertEqual(len(low), 1)
        self.assertEqual(low[0]["score"], 30)
        self.assertEqual(low[0]["classification"], "insufficient")
        self.assertFalse(low[0]["runtime_evidence"])
        self.assertTrue(low[0]["counter_evidence"])

    def test_s08_static_permission(self):
        t0 = T0
        sp = self.cfg["paths"]["static_file"]
        events = [static_changed(t0, mode=0o600, prev_mode=0o644, path=sp),
                  audit_write(t0 + 50_000, path=sp, exe="/usr/bin/chmod"),
                  log_error(t0 + 200_000, ["permission_denied"], 'open() "/var/lib/linuxtrace-lab/www/static/check.txt" failed (13: Permission denied), client: 127.0.0.1', level="error"),
                  probe(t0 + 1_000_000, "static", "http_error", 403, False, "http_403"),
                  probe(t0 + 1_000_000, "entry", "ok", 200, True),
                  probe(t0 + 1_000_000, "backend", "ok", 200, True),
                  probe(t0 + 1_000_000, "candidate", "conn_refused"),
                  probe(t0 + 2_000_000, "static", "http_error", 403, False, "http_403"),
                  probe(t0 + 2_000_000, "entry", "ok", 200, True)]
        inc = _one(analyze(events, self.cfg), lambda i: i["domain"] == "business")
        self.assertEqual(inc["target"], "static")
        top = _top(inc)
        self.assertEqual(top["candidate"], "static_permission_changed")
        self.assertEqual(top["score"], 100)
        self.assertEqual(top["classification"], "strong")
        self.assertIn("independent_evidence", {r["rule_id"] for r in top["reasons"]})
        self.assertTrue(any("Permission denied" in r["reason"] for r in top["reasons"]))

    def test_s14_single_jitter_no_incident_then_sustained_one_resolved(self):
        t0 = T0
        events = [probe(t0, "entry", "ok", 200, True),
                  probe(t0 + 1_000_000, "entry", "timeout", error_kind="timeout"),
                  probe(t0 + 2_000_000, "entry", "ok", 200, True),
                  probe(t0 + 3_000_000, "entry", "ok", 200, True),
                  probe(t0 + 4_000_000, "entry", "conn_refused", error_kind="connection_refused"),
                  probe(t0 + 5_000_000, "entry", "conn_refused", error_kind="connection_refused"),
                  probe(t0 + 6_000_000, "entry", "conn_refused", error_kind="connection_refused"),
                  probe(t0 + 7_000_000, "entry", "ok", 200, True),
                  probe(t0 + 8_000_000, "entry", "ok", 200, True),
                  probe(t0 + 9_000_000, "entry", "ok", 200, True)]
        incs = analyze(events, self.cfg)
        self.assertEqual(len(incs), 1)
        inc = incs[0]
        self.assertEqual(inc["opened_us"], t0 + 4_000_000)
        self.assertEqual(inc["detected_us"], t0 + 5_000_000)
        self.assertEqual(inc["resolved_us"], t0 + 9_000_000)
        self.assertEqual(inc["status"], "resolved")
        # single jitter alone should not open
        jitter = analyze(events[:4], self.cfg)
        self.assertEqual(jitter, [])


class EngineBoundaries(unittest.TestCase):
    def test_cross_boot_not_used_as_time_evidence(self):
        cfg = make_test_config(tempfile.mkdtemp())
        t0 = T0
        evs = [config_changed(t0, boot=BOOT), state_nginx_reload(t0 + 1_000_000, boot=BOOT),
               action_reload(t0 + 1_000_000, boot=BOOT)]
        evs += [probe(t0 + 2_000_000, "entry", "conn_refused", boot="other-boot"),
                probe(t0 + 3_000_000, "entry", "conn_refused", boot="other-boot")]
        incs = analyze(evs, cfg)
        # two boots analyzed separately; other boot has probe failures but no evidence candidates -> incident with no candidates
        self.assertEqual(len(incs), 1)
        self.assertEqual(incs[0]["candidates"], [])
        self.assertEqual(incs[0]["summary"]["classification"], "insufficient")

    def test_multiboot_failures_do_not_merge_business_incidents(self):
        cfg = make_test_config(tempfile.mkdtemp())
        t0 = T0
        events = [
            probe(t0, "entry", "conn_refused", error_kind="connection_refused", boot="boot-A"),
            probe(t0 + 1_000_000, "entry", "conn_refused", error_kind="connection_refused", boot="boot-A"),
            probe(t0 + 10_000_000, "entry", "conn_refused", error_kind="connection_refused", boot="boot-B"),
            probe(t0 + 11_000_000, "entry", "conn_refused", error_kind="connection_refused", boot="boot-B"),
        ]
        incs = analyze(events, cfg)
        self.assertEqual(len(incs), 2)
        self.assertEqual([i["opened_us"] for i in incs], [t0, t0 + 10_000_000])
        self.assertEqual([i["status"] for i in incs], ["open", "open"])
        self.assertTrue(all(i["candidates"] == [] for i in incs))
        replay = replay_events(events, cfg)
        self.assertEqual(replay["incident_count"], 2)
        self.assertEqual(len(replay["incidents"]), 2)

    def test_time_boundary(self):
        cfg = make_test_config(tempfile.mkdtemp())
        t0 = T0
        # config change 32s before first failure: outside the 30s time-proximity threshold but inside the 120s window
        evs = [config_changed(t0), audit_write(t0 + 1000), action_reload(t0 + 31_000_000),
               state_nginx_reload(t0 + 31_500_000), probe(t0 + 31_600_000, "candidate", "ok", 200, True),
               probe(t0 + 32_000_000, "entry", "conn_refused"), probe(t0 + 33_000_000, "entry", "conn_refused")]
        inc = _one(analyze(evs, cfg))
        top = _top(inc)
        self.assertNotIn("time_proximity", {r["rule_id"] for r in top["reasons"]})
        self.assertEqual(top["score"], 90)
        self.assertEqual(top["classification"], "strong")


if __name__ == "__main__":
    unittest.main()
