from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from linuxtrace.lab.nginx_config import render_nginx_config
from linuxtrace.restore import RestoreError, plan_restore, restore
from linuxtrace.snapshots import SnapshotManager
from linuxtrace.storage import Store
from tests.helpers import cfg_for


class RestoreGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = cfg_for(self.root)
        for p in ("etc", "www/static", "log", "run", "state"):
            (self.root / "root" / p).mkdir(parents=True, exist_ok=True)
        self.store = Store(self.cfg["paths"]["db_path"])
        self.mgr = SnapshotManager(self.cfg, self.store, boot="b1")
        self.cfg_path = self.cfg["paths"]["config_file"]
        self.base = render_nginx_config(self.cfg)
        Path(self.cfg_path).write_text(self.base, encoding="utf-8")
        os.chmod(self.cfg_path, 0o644)
        self.mgr.observe("init", now=1000, roles=["config"])
        self.v2 = self.base.replace("127.0.0.1:18080", "127.0.0.1:18081")
        Path(self.cfg_path).write_text(self.v2, encoding="utf-8")
        self.mgr.observe("inotify", now=2000, roles=["config"])

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def _plan(self, sid="config-0001", **kw):
        return plan_restore(self.store, self.cfg, sid, **kw)

    def test_valid_dry_run_plan_and_no_mutation(self):
        before = Path(self.cfg_path).read_bytes()
        res = restore(self.store, self.cfg, "config-0001", dry_run=True)
        self.assertEqual(res["stage"], "preview"); self.assertTrue(res["ok"])
        self.assertEqual(res["plan"]["target_sha256"], self.store.get_snapshot("config-0001")["sha256"])
        self.assertEqual(res["plan"]["current_sha256"], self.store.get_snapshot("config-0002")["sha256"])
        self.assertTrue(any("-" in line and "18081" in line for line in res["plan"]["diff"]))
        self.assertEqual(Path(self.cfg_path).read_bytes(), before)

    def test_confirm_requires_explicit_flag(self):
        with self.assertRaises(RestoreError) as cm:
            restore(self.store, self.cfg, "config-0001", dry_run=False, confirm=False)
        self.assertEqual(cm.exception.code, "confirmation_required")

    def test_tampered_object_rejected(self):
        snap = self.store.get_snapshot("config-0001")
        obj = os.path.join(self.cfg["paths"]["objects_dir"], snap["object_ref"])
        with open(obj, "ab") as f: f.write(b"TAMPER")
        with self.assertRaises(RestoreError) as cm:
            self._plan("config-0001")
        self.assertEqual(cm.exception.code, "target_hash_mismatch")

    def test_static_plan_allowed_and_unknown_rejected(self):
        sp = Path(self.cfg["paths"]["static_file"])
        sp.write_text("linuxtrace-static-ok\n", encoding="utf-8")
        os.chmod(sp, 0o644)
        self.mgr.observe("init", now=1000, roles=["static"])
        static_snap = self.store.latest_snapshot(role="static")
        self.assertIsNotNone(static_snap)
        plan = self._plan(static_snap["snapshot_id"])
        self.assertEqual(plan["role"], "static")
        self.assertEqual(plan["target_path"], str(sp))
        self.assertEqual(plan["target_mode"], 0o644)
        # dry-run preview for static must not mutate
        before = sp.read_bytes()
        res = restore(self.store, self.cfg, static_snap["snapshot_id"], dry_run=True)
        self.assertEqual(res["stage"], "preview"); self.assertEqual(res["plan"]["role"], "static")
        self.assertEqual(sp.read_bytes(), before)
        with self.assertRaises(RestoreError) as cm:
            self._plan("does-not-exist")
        self.assertEqual(cm.exception.code, "not_found")

    @unittest.skipIf(os.geteuid() != 0, "static restore apply requires root (runs on VM root)")
    def test_static_restore_applies_content_and_metadata(self):
        sp = Path(self.cfg["paths"]["static_file"])
        sp.write_text("linuxtrace-static-ok\n", encoding="utf-8")
        os.chmod(sp, 0o644)
        self.mgr.observe("init", now=1000, roles=["static"])
        base = self.store.latest_snapshot(role="static")
        # change mode only, observe as a new static snapshot
        os.chmod(sp, 0o600)
        self.mgr.observe("inotify", now=2000, roles=["static"])
        changed = self.store.latest_snapshot(role="static")
        self.assertEqual(changed["mode"], 0o600); self.assertEqual(changed["sha256"], base["sha256"])
        res = restore(self.store, self.cfg, base["snapshot_id"], confirm=True, actor="unit-test")
        self.assertEqual(res["stage"], "applied"); self.assertTrue(res["ok"])
        d = res["details"]
        self.assertEqual(d["role"], "static"); self.assertTrue(d["applied_verified"])
        self.assertEqual(d["candidate_check"].get("skipped"), True)
        self.assertEqual(os.stat(sp).st_mode & 0o7777, 0o644)
        self.assertEqual(sp.read_text(encoding="utf-8"), "linuxtrace-static-ok\n")
        # static restore must not emit reload action; should record action.restore
        self.assertNotIn("reload_action_id", d)
        acts = self.store.conn.execute("SELECT COUNT(*) FROM actions WHERE kind='restore'").fetchone()[0]
        self.assertGreaterEqual(acts, 1)

    def test_current_symlink_rejected(self):
        os.unlink(self.cfg_path)
        os.symlink("/etc/hostname", self.cfg_path)
        with self.assertRaises(RestoreError) as cm:
            self._plan("config-0001")
        self.assertEqual(cm.exception.code, "current_symlink")

    def test_concurrent_current_mismatch(self):
        with self.assertRaises(RestoreError) as cm:
            self._plan("config-0001", expected_current_sha="0" * 64)
        self.assertEqual(cm.exception.code, "current_mismatch")
        # current file changed without snapshot -> default latest snapshot check must refuse
        Path(self.cfg_path).write_text(self.base + "# concurrent edit\n", encoding="utf-8")
        with self.assertRaises(RestoreError) as cm:
            self._plan("config-0001")
        self.assertEqual(cm.exception.code, "current_mismatch")

    def test_deleted_target_rejected(self):
        os.unlink(self.cfg_path)
        self.mgr.observe("inotify", now=3000, roles=["config"])
        delid = self.store.latest_snapshot(role="config")["snapshot_id"]
        self.assertEqual(self.store.get_snapshot(delid)["state"], "deleted")
        with self.assertRaises(RestoreError) as cm:
            self._plan(delid, expected_current_sha=None)
        self.assertEqual(cm.exception.code, "target_not_present")

    def test_target_object_missing_rejected(self):
        snap = self.store.get_snapshot("config-0001")
        os.unlink(os.path.join(self.cfg["paths"]["objects_dir"], snap["object_ref"]))
        with self.assertRaises(RestoreError) as cm:
            self._plan("config-0001")
        self.assertEqual(cm.exception.code, "object_missing")

    def test_blocked_candidate_does_not_touch_file(self):
        # A snapshot with invalid nginx syntax: candidate check must fail *before* install.
        Path(self.cfg_path).write_text(self.base.replace("worker_processes 1;", "worker_processes 1;\nthis_directive_is_not_valid;"), encoding="utf-8")
        self.mgr.observe("inotify", now=3000, roles=["config"])
        bad_id = self.store.latest_snapshot(role="config")["snapshot_id"]
        # fake nginx: exits 1 for -t, never touches ports
        fake = self.root / "fake-nginx.sh"
        fake.write_text("#!/bin/sh\n[ \"$1\" = \"-t\" ] && { echo 'nginx: [emerg] unknown directive' >&2; exit 1; }\nexit 0\n")
        os.chmod(fake, 0o755)
        self.cfg["service"]["nginx_binary"] = str(fake)
        before = Path(self.cfg_path).read_bytes()
        # root check: only run when current euid is root; otherwise verify plan only
        if os.geteuid() != 0:
            self.skipTest("must be root to exercise confirm path")
        res = restore(self.store, self.cfg, bad_id, confirm=True)
        self.assertEqual(res["stage"], "blocked"); self.assertFalse(res["ok"])
        self.assertEqual(Path(self.cfg_path).read_bytes(), before)
        act = self.store.get_action(res["action_id"])
        self.assertEqual(act["kind"], "restore")
        self.assertEqual(act["payload"]["result"], "blocked_candidate_invalid")
        ev = self.store.get_event(res["event_id"])
        self.assertEqual(ev["kind"], "action.restore")


if __name__ == "__main__":
    unittest.main()
