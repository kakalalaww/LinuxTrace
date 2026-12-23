from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from linuxtrace.collectors.inotify import InotifyWatcher
from tests.helpers import cfg_for


class InotifyTests(unittest.TestCase):
    def test_watcher_filters_whitelist(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "root"
            (root / "etc").mkdir(parents=True); (root / "www/static").mkdir(parents=True)
            cfg = cfg_for(Path(d))
            w = InotifyWatcher(cfg)
            if not w.available:
                self.skipTest("inotify unavailable: " + w.error)
            try:
                config_path = Path(cfg["paths"]["config_file"])
                (root / "etc" / "unrelated.txt").write_text("x", encoding="utf-8")
                time.sleep(0.05); ev1 = w.poll()
                self.assertTrue(all(e["name"] in ("nginx.conf", "check.txt") or e["name"] == "" for e in ev1), ev1)
                config_path.write_text("hello", encoding="utf-8")
                time.sleep(0.1)
                evs = w.poll()
                names = [e["name"] for e in evs]
                self.assertIn("nginx.conf", names)
                # rename replacement is observed as moved_to
                tmp = root / "etc" / "nginx.conf.tmp"
                tmp.write_text("v2", encoding="utf-8")
                os.replace(tmp, config_path)
                time.sleep(0.1)
                evs = w.poll()
                self.assertIn("nginx.conf", [e["name"] for e in evs])
            finally:
                w.close()


if __name__ == "__main__":
    unittest.main()
