'''Rule-v3 semantic regressions: causal cutoff, evidence horizon, no reused probe evidence.'''
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from linuxtrace.correlation.engine import analyze, persist_analysis
from linuxtrace.replay import replay_events
from linuxtrace.storage import Store
from tests.helpers import (
    T0,
    action_check,
    action_reload,
    cfg_for,
    config_changed,
    log_error,
    probe,
    state_backend_stopped,
    state_nginx_reload,
    static_changed,
)


class EvidenceHorizonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = cfg_for(Path(self.tmp.name))
        self.store = Store(self.cfg['paths']['db_path'])
        self.t = T0
        b = T0
        self.events = [
            config_changed(b, listen_before=(18080,), listen_after=(18080,),
                           up_before=('127.0.0.1:19090',), up_after=('127.0.0.1:19091',)),
            action_reload(b + 1_000_000), state_nginx_reload(b + 1_500_000),
            probe(b + 1_500_000, 'entry', 'http_error', 502, False, 'http_502'),
            probe(b + 2_500_000, 'entry', 'http_error', 502, False, 'http_502'),
        ]
        for e in self.events:
            with self.store.conn:
                self.store.add_event(e)
        persist_analysis(self.store, analyze(self.events, self.cfg), self.cfg)
        self.inc_id = self.store.list_incidents()[0]['incident_id']

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def test_late_upstream_log_after_detection_revises_candidate(self):
        before = self.store.get_incident_candidates(self.inc_id)[0]
        self.assertEqual(before['score'], 75)
        before_ev = self.store.get_incident_evidence(self.inc_id, 1)
        self.assertNotIn('independent_evidence', {r['rule_id'] for r in before_ev})
        late = log_error(T0 + 3_000_000, ['upstream_connect_failed'],
                         'connect() failed (111: Connection refused) while connecting to upstream', level='error')
        with self.store.conn:
            self.store.add_event(late)
        persist_analysis(self.store, analyze(self.events + [late], self.cfg), self.cfg)
        inc = self.store.get_incident(self.inc_id)
        self.assertEqual(inc['revision'], 2)
        after = self.store.get_incident_candidates(self.inc_id)[0]
        self.assertEqual(after['score'], 100)
        after_ev = self.store.get_incident_evidence(self.inc_id)
        indep = [r for r in after_ev if r['rule_id'] == 'independent_evidence' and r['candidate'] == 'upstream_changed']
        self.assertEqual([r['event_id'] for r in indep], [late['event_id']])


class CausalCutoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = cfg_for(Path(self.tmp.name))
        self.t = T0

    def tearDown(self):
        self.tmp.cleanup()

    def test_config_change_after_first_failure_is_not_a_candidate(self):
        b = T0
        evs = [
            probe(b, 'entry', 'conn_refused', error_kind='connection_refused'),
            config_changed(b + 500_000, listen_before=(18080,), listen_after=(18081,)),
            action_reload(b + 600_000), state_nginx_reload(b + 700_000),
            probe(b + 800_000, 'candidate', 'ok', 200, True),
            probe(b + 1_000_000, 'entry', 'conn_refused', error_kind='connection_refused'),
        ]
        inc = [i for i in analyze(evs, self.cfg) if i['domain'] == 'business'][0]
        names = [c['candidate'] for c in inc['candidates']]
        self.assertNotIn('listen_port_changed', names)
        self.assertNotIn('config_changed_unrelated', names)
        self.assertEqual(names, [])
        self.assertEqual(inc['summary']['classification'], 'insufficient')

    def test_listen_trigger_without_runtime_evidence_is_not_runtime_true(self):
        b = T0
        evs = [
            config_changed(b, listen_before=(18080,), listen_after=(18081,)),
            probe(b + 1_000_000, 'entry', 'conn_refused', error_kind='connection_refused'),
            probe(b + 2_000_000, 'entry', 'conn_refused', error_kind='connection_refused'),
        ]
        inc = [i for i in analyze(evs, self.cfg) if i['domain'] == 'business'][0]
        top = inc['candidates'][0]
        self.assertEqual(top['candidate'], 'listen_port_changed')
        self.assertEqual(top['score'], 55)
        self.assertFalse(top['runtime_evidence'])
        self.assertNotEqual(top['classification'], 'strong')

    def test_static_permission_fallback_does_not_reuse_the_static_failure_probe(self):
        b = T0
        sp = self.cfg['paths']['static_file']
        evs = [
            static_changed(b, mode=0o600, prev_mode=0o644, path=sp),
            probe(b + 1_000_000, 'static', 'http_error', 403, False, 'http_403'),
            probe(b + 2_000_000, 'static', 'http_error', 403, False, 'http_403'),
        ]
        inc = [i for i in analyze(evs, self.cfg) if i['domain'] == 'business'][0]
        top = inc['candidates'][0]
        self.assertEqual(top['candidate'], 'static_permission_changed')
        self.assertEqual(top['score'], 75)
        self.assertNotIn('independent_evidence', {r['rule_id'] for r in top['reasons']})
        self.assertTrue(top['missing_evidence'])

    def test_backend_stopped_uses_state_event_for_field_match_not_the_same_probe(self):
        b = T0
        stop = state_backend_stopped(b + 1_000_000)
        evs = [stop,
               probe(b + 1_500_000, 'entry', 'http_error', 502, False, 'http_502'),
               probe(b + 1_500_000, 'backend', 'conn_refused', error_kind='connection_refused'),
               probe(b + 1_500_000, 'static', 'ok', 200, True),
               probe(b + 2_500_000, 'entry', 'http_error', 502, False, 'http_502'),
               probe(b + 2_500_000, 'backend', 'conn_refused', error_kind='connection_refused')]
        inc = [i for i in analyze(evs, self.cfg) if i['domain'] == 'business'][0]
        top = inc['candidates'][0]
        field = next(r for r in top['reasons'] if r['rule_id'] == 'field_match')
        indep = next(r for r in top['reasons'] if r['rule_id'] == 'independent_evidence')
        self.assertEqual(top['score'], 100)
        self.assertEqual(field['event_id'], stop['event_id'])
        self.assertNotEqual(indep['event_id'], field['event_id'])

    def test_state_observed_during_reload_command_still_resolves_publish_incident(self):
        b = T0
        # systemctl reload returns at b+1.005s; collector already saw the new worker
        # generation at b+1.000s, inside the helper command's start_us..end_us window.
        evs = [action_check(b, ok=False),
               state_nginx_reload(b + 1_000_000),
               action_reload(b + 1_005_000)]
        incs = analyze(evs, self.cfg)
        pub = next(i for i in incs if i['domain'] == 'publish')
        self.assertEqual(pub['status'], 'resolved')
        self.assertIsNotNone(pub['resolved_us'])
        self.assertLess(pub['resolved_us'], evs[2]['ts_us'])


class TieTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = cfg_for(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_two_equally_strong_causes_are_reported_as_tie(self):
        b = T0
        evs = [
            config_changed(b, listen_before=(18080,), listen_after=(18080,),
                           up_before=('127.0.0.1:19090',), up_after=('127.0.0.1:19091',)),
            state_backend_stopped(b + 1_000_000), action_reload(b + 1_000_000),
            state_nginx_reload(b + 1_500_000),
            log_error(b + 1_600_000, ['upstream_connect_failed'], 'connect() failed', 'error'),
            probe(b + 1_500_000, 'entry', 'http_error', 502, False, 'http_502'),
            probe(b + 1_500_000, 'backend', 'conn_refused', error_kind='connection_refused'),
            probe(b + 2_500_000, 'entry', 'http_error', 502, False, 'http_502'),
            probe(b + 2_500_000, 'backend', 'conn_refused', error_kind='connection_refused'),
        ]
        inc = next(i for i in analyze(evs, self.cfg) if i['domain'] == 'business')
        ranked = [(c['candidate'], c['score'], c['classification']) for c in inc['candidates']]
        self.assertEqual(ranked, [('backend_stopped', 100, 'strong'), ('upstream_changed', 100, 'strong')])
        self.assertTrue(inc['summary']['top_tied'])
        self.assertEqual(inc['summary']['top_candidates'], ['backend_stopped', 'upstream_changed'])
        self.assertEqual(inc['summary']['top_candidate'], 'backend_stopped')
        replay = replay_events(evs, self.cfg)
        self.assertTrue(replay['incidents'][0]['top_tied'])
        self.assertEqual(len([c for c in replay['incidents'][0]['candidates'] if c['tied_top']]), 2)


if __name__ == "__main__":
    unittest.main()
