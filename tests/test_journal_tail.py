"""Journald tail tests: cursor init/resume, filtering, payload normalisation, errors.

Runs entirely offline by replacing only tail._run (the subprocess boundary); the
sqlite checkpoints/events are real Store rows in a temp directory.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from linuxtrace.collectors.journal import JournalTail
from linuxtrace.storage import Store
from tests.helpers import cfg_for


class JournalTailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = cfg_for(self.root)
        for p in ("etc", "www/static", "log", "run", "state"):
            (self.root / "root" / p).mkdir(parents=True, exist_ok=True)
        self.store = Store(self.cfg["paths"]["db_path"])

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _tail(self):
        return JournalTail(self.cfg, self.store, boot="b-journal")

    def test_run_handles_spawn_error_nonzero_exit_and_bad_json_lines(self):
        tail = self._tail()
        self.assertEqual(tail._unit_args(), ["-u", "lt-nginx.service", "-u", "lt-backend.service"])
        with mock.patch("linuxtrace.collectors.journal.subprocess.run", side_effect=OSError("spawn failed")) as run:
            self.assertEqual(tail._run(["x"]), [])
            self.assertIn("OSError", tail.error)
            self.assertEqual(run.call_args.args[0][0], tail.journalctl)
        bad = mock.Mock(returncode=2, stdout="", stderr="journalctl: bad option\n")
        with mock.patch("linuxtrace.collectors.journal.subprocess.run", return_value=bad):
            self.assertEqual(tail._run(["x"]), [])
            self.assertEqual(tail.error, "journalctl: bad option")
        mixed = mock.Mock(returncode=0, stdout='not json\n\n{"__CURSOR":"c1"}\n[1,2]\n{"__CURSOR":"c2","MESSAGE":"hi"}\n', stderr="ignored")
        with mock.patch("linuxtrace.collectors.journal.subprocess.run", return_value=mixed):
            recs = tail._run(["x"])
            self.assertEqual(recs, [{"__CURSOR": "c1"}, [1, 2], {"__CURSOR": "c2", "MESSAGE": "hi"}])
            self.assertEqual(tail.error, "")
        with mock.patch("linuxtrace.collectors.journal.subprocess.run", side_effect=TimeoutError("slow")):
            self.assertEqual(tail._run(["x"]), [])
            self.assertIn("TimeoutError", tail.error)

    def test_first_poll_initialises_cursor_at_tail_without_replay(self):
        tail = self._tail()
        self.assertIsNone(tail.checkpoint)
        calls = []
        def fake_run(args, timeout=8.0):
            calls.append((list(args), timeout))
            return [{"__CURSOR": "cur0", "MESSAGE": "historic entry"}]
        tail._run = fake_run  # type: ignore[method-assign]
        self.assertEqual(tail.poll(now=1000), [])
        self.assertEqual(tail.checkpoint, {"cursor": "cur0"})
        self.assertIn("cur0", self.store.get_checkpoint("journal")["cursor"]["cursor"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0][-2:], ["-n", "1"])
        self.assertEqual(calls[0][1], 6.0)
        self.assertEqual(self.store.count_events(), 0)

    def test_first_poll_with_empty_journal_keeps_no_checkpoint(self):
        tail = self._tail()
        tail._run = lambda args, timeout=8.0: []  # type: ignore[method-assign]
        self.assertEqual(tail.poll(now=1000), [])
        self.assertIsNone(tail.checkpoint)
        self.assertIsNone(self.store.get_checkpoint("journal"))

    def test_poll_emits_valid_events_filters_units_and_persists_cursor(self):
        self.store.set_checkpoint("journal", {"cursor": "cur0"}, 100)
        tail = self._tail()
        self.assertEqual(tail.checkpoint, {"cursor": "cur0"})
        seen_args = []
        records = [
            {"__CURSOR": "c1", "_SYSTEMD_UNIT": "lt-nginx.service", "MESSAGE": "reload ok", "__REALTIME_TIMESTAMP": "1700000000000000", "PRIORITY": "4", "_PID": "123", "_COMM": "nginx", "SYSLOG_IDENTIFIER": "nginx"},
            {"__CURSOR": "c2", "_SYSTEMD_UNIT": "unrelated.service", "MESSAGE": "ignore me"},
            {"__CURSOR": "c3", "_SYSTEMD_UNIT": "lt-backend.service", "MESSAGE": [108, 105, 110, 117, 120], "__REALTIME_TIMESTAMP": "bad", "PRIORITY": "bad"},
            {"MESSAGE": "no cursor -> skip"},
            {"__CURSOR": "c5", "_SYSTEMD_UNIT": "lt-backend.service", "MESSAGE": "x" * 5000, "__REALTIME_TIMESTAMP": None, "PRIORITY": None},
        ]
        def fake_run(args, timeout=8.0):
            seen_args.append(list(args))
            return records
        tail._run = fake_run  # type: ignore[method-assign]
        evs = tail.poll(now=2000)
        self.assertEqual(len(evs), 3)
        self.assertIn("--after-cursor=cur0", seen_args[0])
        self.assertEqual(seen_args[0][-2:], ["-n", "300"])
        by_unit = {}
        for e in evs:
            self.assertEqual(e["source"], "journal"); self.assertEqual(e["kind"], "journal.entry")
            self.assertEqual(e["boot_id"], "b-journal"); self.assertTrue(e["event_id"].startswith("evt-"))
            self.assertTrue(e["source_id"].startswith("journal:"))
            by_unit.setdefault(e["payload"]["unit"], []).append(e)
        nginx = by_unit["lt-nginx.service"][0]
        self.assertEqual(nginx["service"], "lt-nginx")
        self.assertEqual(nginx["ts_us"], 1_700_000_000_000_000)
        self.assertEqual(nginx["payload"]["priority"], 4)
        self.assertEqual(nginx["payload"]["message"], "reload ok")
        self.assertEqual(nginx["payload"]["identifier"], "nginx")
        self.assertEqual(nginx["payload"]["pid"], "123")
        self.assertEqual(len(nginx["payload"]["cursor_hash"]), 24)
        backend = by_unit["lt-backend.service"]
        self.assertEqual([e["service"] for e in backend], ["lt-backend", "lt-backend"])
        self.assertEqual(backend[0]["payload"]["message"], "linux")
        self.assertEqual(backend[0]["ts_us"], 2000)
        self.assertEqual(backend[0]["payload"]["priority"], 6)
        self.assertEqual(len(backend[1]["payload"]["message"]), 4000)
        self.assertEqual(tail.checkpoint, {"cursor": "c5"})
        cp = self.store.get_checkpoint("journal")
        self.assertEqual(cp["cursor"], {"cursor": "c5"})
        self.assertEqual(cp["updated_us"], 2000)
        self.assertEqual(self.store.count_events(), 3)

    def test_empty_poll_keeps_checkpoint_and_new_instance_resumes(self):
        self.store.set_checkpoint("journal", {"cursor": "cur0"}, 100)
        tail = self._tail()
        tail._run = lambda args, timeout=8.0: []  # type: ignore[method-assign]
        self.assertEqual(tail.poll(now=3000), [])
        self.assertEqual(tail.checkpoint, {"cursor": "cur0"})
        cp = self.store.get_checkpoint("journal")
        self.assertEqual(cp["cursor"], {"cursor": "cur0"})
        self.assertEqual(cp["updated_us"], 3000)
        tail2 = JournalTail(self.cfg, self.store, boot="b-journal2")
        self.assertEqual(tail2.checkpoint, {"cursor": "cur0"})
        self.assertEqual(tail2.poll(now=4000), [])
        self.assertEqual(tail2.checkpoint, {"cursor": "cur0"})


if __name__ == "__main__":
    unittest.main()
