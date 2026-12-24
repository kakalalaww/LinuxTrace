'''Overview running-version history regression tests.'''
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from linuxtrace.overview import derive_overview
from linuxtrace.storage import Store
from tests.helpers import T0, action_reload, cfg_for, state_nginx_reload


class OverviewAcrossBootTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = cfg_for(Path(self.tmp.name))
        self.store = Store(self.cfg['paths']['db_path'])
        self.path = self.cfg['paths']['config_file']

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def _snapshot(self, sid, sha, ts):
        with self.store.conn:
            self.store.add_snapshot({
                'snapshot_id': sid, 'event_id': None, 'path': self.path, 'role': 'config', 'previous_id': None,
                'ts_us': ts, 'sha256': sha, 'object_ref': sha, 'uid': 0, 'gid': 0, 'mode': 0o644,
                'size_bytes': 1, 'mtime_us': ts, 'state': 'present', 'gap': 0, 'detected_us': ts,
            })

    def _reload(self, ts, boot, sha, include_state=True):
        ev = action_reload(ts, config_sha=sha, boot=boot)
        events = [ev] + ([state_nginx_reload(ts + 500_000, boot=boot)] if include_state else [])
        for e in events:
            with self.store.conn:
                self.store.add_event(e)
        p = ev['payload']
        with self.store.conn:
            self.store.add_action({
                'action_id': p['action_id'], 'event_id': ev['event_id'], 'ts_us': ts, 'ingest_mono_ns': 0,
                'service': 'lt-nginx', 'kind': 'reload', 'command': p['command'], 'rc': 0,
                'duration_ms': p['duration_ms'], 'ok': True, 'stdout_tail': '', 'stderr_tail': '',
                'payload': p, 'actor': 'test',
            })

    def test_successful_reload_in_previous_boot_keeps_running_sha_after_reboot(self):
        a, b = 'a' * 64, 'b' * 64
        self._snapshot('config-0001', a, T0)
        self._snapshot('config-0002', b, T0 + 1_000_000)
        self._reload(T0 + 2_000_000, 'old-boot', b)
        ov = derive_overview(self.store, self.cfg, incidents=[], now=T0 + 100_000_000)
        self.assertEqual(ov['disk']['sha256'], b)
        self.assertEqual(ov['running']['sha256'], b)
        self.assertEqual(ov['running']['source'], 'applied_reload')
        self.assertEqual(ov['config_state'], 'applied')
        self.assertEqual(ov['last_reload']['outcome'], 'applied')

    def test_reload_without_generation_state_evidence_is_not_marked_applied(self):
        a, b = 'a' * 64, 'b' * 64
        self._snapshot('config-0001', a, T0)
        self._snapshot('config-0002', b, T0 + 1_000_000)
        self._reload(T0 + 2_000_000, 'old-boot', b, include_state=False)
        ov = derive_overview(self.store, self.cfg, incidents=[], now=T0 + 100_000_000)
        self.assertEqual(ov['running']['sha256'], a)
        self.assertEqual(ov['config_state'], 'modified_unapplied')
        self.assertEqual(ov['last_reload']['outcome'], 'unknown')


if __name__ == '__main__':
    unittest.main()
