"""Fault-injection tests for guarded restore rollback and action evidence."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from linuxtrace.lab.nginx_config import render_nginx_config
from linuxtrace.restore import restore
from linuxtrace.snapshots import SnapshotManager
from linuxtrace.storage import Store
from tests.helpers import cfg_for


class RestoreRollbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = cfg_for(self.root)
        for p in ('etc', 'www/static', 'log', 'run', 'state'):
            (self.root / 'root' / p).mkdir(parents=True, exist_ok=True)
        self.store = Store(self.cfg['paths']['db_path'])
        self.mgr = SnapshotManager(self.cfg, self.store, boot='b1')
        self.cfg_path = Path(self.cfg['paths']['config_file'])
        self.base = render_nginx_config(self.cfg)
        self.cfg_path.write_text(self.base, encoding='utf-8')
        os.chmod(self.cfg_path, 0o644)
        self.mgr.observe('init', now=1000, roles=['config'])
        self.v2 = self.base.replace('127.0.0.1:18080', '127.0.0.1:18081')
        self.cfg_path.write_text(self.v2, encoding='utf-8')
        self.mgr.observe('inotify', now=2000, roles=['config'])

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    @staticmethod
    def _state(pid, ticks=1):
        return {'service': 'lt-nginx', 'active_state': 'active', 'workers': [{'pid': pid, 'start_ticks': ticks}],
                'main_pid': pid, 'main_start_ticks': ticks}

    @staticmethod
    def _reloads(rcs):
        it = iter(rcs)
        def fake(store, cfg, actor='', timeout=20.0):
            rc = next(it)
            return {'action_id': 'fake-reload', 'event_id': 'fake-reload-evt',
                    'action': {'rc': rc, 'command': ['systemctl', 'reload']}}
        return fake

    def _call(self, *, reloads, waits, atomic=None, backup=None):
        patches = [
            patch('linuxtrace.restore.os.geteuid', return_value=0),
            patch('linuxtrace.restore._run_candidate_check', return_value=(0, '', '')),
            patch('linuxtrace.restore.collect_service_state', return_value=self._state(9)),
            patch('linuxtrace.restore.reload_nginx', side_effect=self._reloads(reloads)),
            patch('linuxtrace.restore._wait_for_new_generation', side_effect=waits),
        ]
        if atomic is not None:
            patches.append(patch('linuxtrace.restore._atomic_install', side_effect=atomic))
        if backup is not None:
            patches.append(patch('linuxtrace.restore._backup_current', side_effect=backup))
        for p in patches:
            p.start(); self.addCleanup(p.stop)
        return restore(self.store, self.cfg, 'config-0001', confirm=True, actor='rollback-test', apply_timeout=0.01)

    def _restore_event_payload(self):
        row = self.store.conn.execute("SELECT payload_json FROM events WHERE kind='action.restore' ORDER BY ts_us DESC LIMIT 1").fetchone()
        return json.loads(row[0])

    def test_failed_apply_rolls_back_content_metadata_and_generation(self):
        res = self._call(reloads=[0, 0], waits=[(False, self._state(2)), (True, self._state(3))])
        self.assertEqual(res['stage'], 'rolled_back')
        self.assertFalse(res['ok'])
        self.assertEqual(res['details']['result'], 'rolled_back')
        self.assertTrue(res['details']['rollback']['content_ok'])
        self.assertEqual(self.cfg_path.read_text(encoding='utf-8'), self.v2)
        self.assertEqual(self._restore_event_payload()['result'], 'rolled_back')

    def test_rollback_install_exception_is_recorded_not_raised(self):
        res = self._call(reloads=[0], waits=[(False, self._state(2))],
                         atomic=OSError('simulated disk full during rollback'))
        self.assertEqual(res['stage'], 'rollback_failed')
        self.assertNotIn('content_ok', res['details']['rollback'])
        self.assertIn('simulated disk full', res['details']['rollback']['error'])
        self.assertEqual(self._restore_event_payload()['result'], 'rollback_failed')
        self.assertEqual(self.cfg_path.read_text(encoding='utf-8'), self.base)

    def test_rollback_reload_nonzero_is_not_reported_success(self):
        res = self._call(reloads=[0, 1], waits=[(False, self._state(2))])
        self.assertEqual(res['stage'], 'rollback_failed')
        self.assertTrue(res['details']['rollback']['content_ok'])
        self.assertEqual(res['details']['rollback']['reload_rc'], 1)
        self.assertEqual(self.cfg_path.read_text(encoding='utf-8'), self.v2)

    def test_rollback_hash_mismatch_is_not_reported_success(self):
        def corrupt(target, data, mode, uid, gid, tag):
            Path(target).write_text('WRONG ROLLBACK CONTENT', encoding='utf-8')
            return target
        res = self._call(reloads=[0], waits=[(False, self._state(2))], atomic=corrupt)
        self.assertEqual(res['stage'], 'rollback_failed')
        self.assertFalse(res['details']['rollback']['content_ok'])
        self.assertNotIn('reload_rc', res['details']['rollback'])

    def test_backup_failure_blocks_before_install_and_is_recorded(self):
        res = self._call(reloads=[], waits=[], backup=OSError('simulated backup no space'))
        self.assertEqual(res['stage'], 'blocked')
        self.assertEqual(res['details']['result'], 'backup_failed')
        self.assertEqual(self.cfg_path.read_text(encoding='utf-8'), self.v2)
        self.assertEqual(self._restore_event_payload()['result'], 'backup_failed')


if __name__ == '__main__':
    unittest.main()

