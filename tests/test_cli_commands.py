"""CLI command coverage: status/events/incidents/replay/prune/guards on a real DB snapshot copy."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from linuxtrace import __version__, cli
from tests.helpers import cfg_for

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DB = ROOT / "artifacts" / "upgrade3" / "reboot_after.sqlite3"
REPLAY_FIXTURE = ROOT / "tests" / "fixtures" / "port-change-no-audit.jsonl"


class CliCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "fixture.sqlite3"
        shutil.copy2(FIXTURE_DB, self.db)
        cfg = cfg_for(self.root)
        self.db = Path(cfg["paths"]["db_path"])
        self.db.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURE_DB, self.db)
        self.cfg_path = self.root / "config.json"
        self.cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args: str):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["--config", str(self.cfg_path), *args])
        return rc, out.getvalue(), err.getvalue()

    def test_version_and_status_human_and_json(self):
        rc, out, err = self.run_cli("status", "--json")
        self.assertEqual(rc, 0, err)
        ov = json.loads(out)
        self.assertEqual(ov["mode"], "test"); self.assertEqual(ov["rule_version"], "v3")
        self.assertIn("collector", ov); self.assertIn("counts", ov)
        self.assertGreaterEqual(ov["counts"]["events"], 500)
        rc, out, _ = self.run_cli("status")
        self.assertEqual(rc, 0)
        self.assertIn("LinuxTrace 状态", out); self.assertIn(__version__, out)
        self.assertIn("配置状态", out); self.assertIn("故障:", out)
        self.assertIn("采集器:", out); self.assertIn("磁盘配置:", out)

    def test_events_json_filters_and_human_timeline(self):
        rc, out, _ = self.run_cli("events", "--limit", "5", "--json")
        self.assertEqual(rc, 0); evs = json.loads(out)
        self.assertEqual(len(evs), 5); self.assertIn("payload", evs[0])
        rc, out, _ = self.run_cli("events", "--source", "probe", "--kind", "probe.result", "--limit", "4", "--json")
        evs = json.loads(out); self.assertEqual(len(evs), 4)
        self.assertTrue(all(e["source"] == "probe" and e["kind"] == "probe.result" for e in evs))
        rc, out, _ = self.run_cli("events", "--limit", "6")
        self.assertEqual(rc, 0); self.assertGreaterEqual(len(out.strip().splitlines()), 6)
        self.assertIn("probe", out)

    def test_incidents_list_filter_detail_and_missing(self):
        rc, out, _ = self.run_cli("incidents", "--json")
        self.assertEqual(rc, 0); incs = json.loads(out); self.assertEqual(len(incs), 2)
        rc, out, _ = self.run_cli("incidents", "--status", "resolved", "--domain", "business", "--json")
        self.assertEqual(len(json.loads(out)), 2)
        rc, out, _ = self.run_cli("incidents", "--status", "open", "--json")
        self.assertEqual(json.loads(out), [])
        rc, out, _ = self.run_cli("incidents")
        self.assertIn("resolved", out); self.assertIn("top=", out)
        target = "inc-static-1798028408573803"
        rc, out, _ = self.run_cli("incidents", target, "--json")
        self.assertEqual(rc, 0); d = json.loads(out)
        self.assertEqual(d["candidates"][0]["candidate"], "static_content_changed")
        self.assertIn("reasons", d["candidates"][0])
        rc, out, _ = self.run_cli("incidents", target)
        self.assertEqual(rc, 0); self.assertIn("static_content_changed", out); self.assertIn("missing_sources=", out)
        rc, out, err = self.run_cli("incidents", "no-such-incident")
        self.assertEqual(rc, 2); self.assertIn("未找到故障", err)
        rc, out, err = self.run_cli("incidents", "--status", "bogus-status")
        self.assertEqual(rc, 0)  # database filters to none; CLI tolerates unknown filter

    def test_replay_cli_json_human_and_bad_input(self):
        rc, out, _ = self.run_cli("replay", "--input", str(REPLAY_FIXTURE), "--json")
        self.assertEqual(rc, 0); res = json.loads(out)
        self.assertEqual(res["rule_version"], "v3"); self.assertGreaterEqual(res["incident_count"], 1)
        self.assertNotIn("incidents_full", res)
        rc, out, _ = self.run_cli("replay", "--input", str(REPLAY_FIXTURE))
        self.assertEqual(rc, 0); self.assertIn("listen_port_changed", out); self.assertIn("回放:", out)
        rc, out, err = self.run_cli("replay", "--input", str(self.root / "nope.jsonl"))
        self.assertEqual(rc, 2); self.assertIn("回放读取失败", err)

    def test_prune_preview_guards_and_non_root_confirm(self):
        rc, out, _ = self.run_cli("prune", "--older-than-days", "0", "--dry-run", "--json")
        self.assertEqual(rc, 0); d = json.loads(out)
        self.assertTrue(d["dry_run"]); self.assertGreater(d["old_probe_events"], 0)
        self.assertEqual(d["deleted_probe_events"], 0); self.assertGreater(d["protected_evidence_probe_events"], 0)
        rc, out, _ = self.run_cli("prune", "--older-than-days", "0", "--dry-run")
        self.assertEqual(rc, 0); self.assertIn("预览（未修改）", out); self.assertIn("受证据保护", out)
        rc, _, err = self.run_cli("prune")
        self.assertEqual(rc, 2); self.assertIn("--dry-run", err)
        rc, _, err = self.run_cli("prune", "--dry-run", "--confirm")
        self.assertEqual(rc, 2); self.assertIn("不能同时使用", err)
        rc, _, err = self.run_cli("prune", "--older-than-days", "-1", "--dry-run")
        self.assertEqual(rc, 2); self.assertIn(">= 0", err)
        with mock.patch("os.geteuid", return_value=1000):
            rc, _, err = self.run_cli("prune", "--confirm")
        self.assertEqual(rc, 3); self.assertIn("root", err)

    def test_restore_and_action_guards(self):
        rc, out, _ = self.run_cli("restore", "--snapshot", "no-such-snapshot", "--json")
        self.assertEqual(rc, 3); d = json.loads(out)
        self.assertFalse(d["ok"]); self.assertEqual(d["code"], "not_found")
        rc, _, err = self.run_cli("restore", "--snapshot", "no-such-snapshot")
        self.assertEqual(rc, 3); self.assertIn("恢复拒绝", err)
        with mock.patch("os.geteuid", return_value=1000):
            rc, _, err = self.run_cli("action", "check")
        self.assertEqual(rc, 2); self.assertIn("root", err)

    def test_unknown_config_is_reported(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                cli.main(["--config", str(self.root / "missing-config.json"), "status"])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("配置错误", err.getvalue())


if __name__ == "__main__":
    unittest.main()
