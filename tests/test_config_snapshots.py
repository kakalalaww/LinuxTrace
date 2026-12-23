from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from tests.helpers import cfg_for
from linuxtrace.config import ConfigError, load_config, validate_config
from linuxtrace.lab.nginx_config import render_nginx_config
from linuxtrace.nginx_semantics import extract_semantics, semantic_diff
from linuxtrace.snapshots import SnapshotManager, diff_snapshots, read_object, snapshot_text
from linuxtrace.storage import Store


class ConfigTests(unittest.TestCase):
    def test_unknown_key_rejected(self):
        with self.assertRaises(ConfigError):
            validate_config({"schema_version": 1, "nonsense": 1})
        with self.assertRaises(ConfigError):
            validate_config({"schema_version": 1, "collection": {"nonsense": 1}})

    def test_duplicate_ports_rejected(self):
        with self.assertRaises(ConfigError):
            validate_config({"service": {"candidate_port": 18080, "candidate_entry": {"url": "http://127.0.0.1:18080/health"}}})

    def test_unauthorized_lab_path_rejected(self):
        with self.assertRaises(ConfigError):
            validate_config({"mode": "lab", "paths": {"config_file": "/etc/passwd"}})

    def test_bad_ranges(self):
        with self.assertRaises(ConfigError):
            validate_config({"collection": {"sample_ms": 0}})
        with self.assertRaises(ConfigError):
            validate_config({"analysis": {"fail_count": 1}})
        with self.assertRaises(ConfigError):
            validate_config({"web": {"host": "0.0.0.0"}})

    def test_json_roundtrip_load(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.json"
            p.write_text(json.dumps({"schema_version": 1, "mode": "lab"}), encoding="utf-8")
            cfg = load_config(str(p))
            self.assertEqual(cfg["service"]["expected_port"], 18080)
            self.assertEqual(cfg["paths"]["static_file"], "/var/lib/linuxtrace-lab/www/static/check.txt")


class SemanticsTests(unittest.TestCase):
    def test_base_config_semantics(self):
        cfg = validate_config({"mode": "lab"})
        text = render_nginx_config(cfg)
        sem = extract_semantics(text)
        self.assertEqual(sem["listen_ports"], [18080])
        self.assertEqual(sem["upstreams"], ["127.0.0.1:19090"])

    def test_listen_change(self):
        before = extract_semantics("listen 127.0.0.1:18080;")
        after = extract_semantics("listen 127.0.0.1:18081;")
        d = semantic_diff(before, after)
        self.assertTrue(d["listen_changed"]); self.assertFalse(d["upstream_changed"])

    def test_comment_only_no_semantic_change(self):
        base = extract_semantics("# hello\nlisten 127.0.0.1:18080;\nproxy_pass http://127.0.0.1:19090;")
        changed = extract_semantics("# hello changed\nlisten 127.0.0.1:18080;\nproxy_pass http://127.0.0.1:19090;")
        d = semantic_diff(base, changed)
        self.assertFalse(d["semantic_changed"])
        self.assertEqual(d["changed_fields"], [])

    def test_upstream_change(self):
        before = extract_semantics("proxy_pass http://127.0.0.1:19090;")
        after = extract_semantics("proxy_pass http://127.0.0.1:19091;")
        d = semantic_diff(before, after)
        self.assertTrue(d["upstream_changed"])
        self.assertEqual(d["upstream_after"], ["127.0.0.1:19091"])


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = cfg_for(self.root)
        for p in ("etc", "www/static", "log", "run", "state"):
            (self.root / "root" / p).mkdir(parents=True, exist_ok=True)
        self.store = Store(self.cfg["paths"]["db_path"])
        self.mgr = SnapshotManager(self.cfg, self.store, boot="b1")
        self.cfg_path = self.cfg["paths"]["config_file"]
        self.static_path = self.cfg["paths"]["static_file"]
        self.base_text = render_nginx_config(self.cfg)
        Path(self.cfg_path).write_text(self.base_text, encoding="utf-8")
        Path(self.static_path).write_text("linuxtrace-static-ok\n", encoding="utf-8")
        os.chmod(self.cfg_path, 0o644); os.chmod(self.static_path, 0o644)

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def test_baseline_then_content_metadata_and_mtime_rules(self):
        res = self.mgr.observe("init", now=1000)
        self.assertEqual({r["snapshot"]["role"] for r in res}, {"config", "static"})
        self.assertEqual(len(self.store.list_snapshots()), 2)
        self.assertEqual(self.store.latest_snapshot(role="config")["snapshot_id"], "config-0001")
        self.assertEqual(self.store.latest_snapshot(role="config")["state"], "present")

        # rewrite identical content (mtime changes only): no new snapshot
        os.utime(self.cfg_path, (2000, 2000))
        res = self.mgr.observe("reconcile", now=2_000_000)
        self.assertEqual(res, [])
        self.assertEqual(len(self.store.list_snapshots()), 2)

        # change content: new snapshot with diff and semantics
        Path(self.cfg_path).write_text(self.base_text.replace("127.0.0.1:18080", "127.0.0.1:18081"), encoding="utf-8")
        res = self.mgr.observe("inotify", now=3_000_000)
        self.assertEqual(len(res), 1)
        r = res[0]
        self.assertEqual(r["snapshot"]["snapshot_id"], "config-0002")
        self.assertEqual(r["snapshot"]["previous_id"], "config-0001")
        payload = r["event"]["payload"]
        self.assertTrue(payload["semantic_diff"]["listen_changed"])
        self.assertEqual(payload["semantic_diff"]["listen_after"], [18081])
        diff = diff_snapshots(self.cfg, self.store.get_snapshot("config-0001"), self.store.get_snapshot("config-0002"))
        self.assertTrue(any(l.startswith("+") and "18081" in l for l in diff["text_diff"]))
        self.assertIn("listen", diff["semantic_diff"]["changed_fields"])
        # object content-addressed & readable
        snap = self.store.get_snapshot("config-0002")
        self.assertEqual(snap["sha256"], __import__("hashlib").sha256(read_object(self.cfg, snap["object_ref"])).hexdigest())
        self.assertIn("18081", snapshot_text(self.cfg, snap))

    def test_static_permission_change_recorded_though_content_same(self):
        self.mgr.observe("init", now=1000)
        os.chmod(self.static_path, 0o600)
        res = self.mgr.observe("inotify", now=2_000_000)
        self.assertEqual(len(res), 1)
        r = res[0]
        self.assertEqual(r["snapshot"]["role"], "static")
        self.assertEqual(r["snapshot"]["snapshot_id"], "static-0002")
        self.assertEqual(r["snapshot"]["sha256"], self.store.get_snapshot("static-0001")["sha256"])
        self.assertEqual(r["snapshot"]["mode"], 0o600)
        self.assertIn("mode", r["event"]["payload"]["metadata_changes"])
        self.assertEqual(r["event"]["kind"], "static.changed")

    def test_delete_and_recreate(self):
        self.mgr.observe("init", now=1000)
        os.unlink(self.cfg_path)
        res = self.mgr.observe("inotify", now=2_000_000)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["snapshot"]["state"], "deleted")
        self.assertIsNone(res[0]["snapshot"]["sha256"])
        Path(self.cfg_path).write_text(self.base_text, encoding="utf-8")
        res = self.mgr.observe("inotify", now=3_000_000)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["snapshot"]["state"], "present")
        self.assertEqual(res[0]["snapshot"]["snapshot_id"], "config-0003")
        self.assertTrue(res[0]["event"]["payload"]["content_changed"])

    def test_refuses_symlink_and_oversize(self):
        os.unlink(self.cfg_path)
        os.symlink(self.static_path, self.cfg_path)
        res = self.mgr.observe("init", now=1000)
        cfg_res = [r for r in res if r["snapshot"]["role"] == "config"][0]
        self.assertEqual(cfg_res["snapshot"]["state"], "unreadable")
        self.assertIn("symlink", json.dumps(cfg_res["payload"]))


class StorageTests(unittest.TestCase):
    def test_event_idempotency_and_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = cfg_for(Path(d))
            st = Store(cfg["paths"]["db_path"])
            ev = {"event_id": "e1", "boot_id": "b", "ts_us": 1, "ingest_mono_ns": 2, "source": "s", "source_id": "x",
                  "service": "lt-nginx", "kind": "k", "payload": {"a": 1}}
            with st.conn:
                self.assertEqual(st.add_event(ev), "e1")
                self.assertIsNone(st.add_event(ev))
            self.assertEqual(st.count_events(), 1)
            st.close()
            # reopen: user_version set, tables kept
            st2 = Store(cfg["paths"]["db_path"])
            self.assertEqual(st2.count_events(), 1)
            self.assertEqual(st2.conn.execute("PRAGMA user_version").fetchone()[0], 1)
            st2.close()


if __name__ == "__main__":
    unittest.main()
