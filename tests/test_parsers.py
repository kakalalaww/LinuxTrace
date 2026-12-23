from __future__ import annotations

import json
import os
import socket
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from tests.helpers import cfg_for
from linuxtrace.collectors.audit import _normalise_group, parse_audit_lines
from linuxtrace.collectors.logs import parse_error_line
from linuxtrace.collectors.probes import probe_once
from linuxtrace.collectors.state import parse_ss, ports_payload, state_payload
from linuxtrace.config import make_test_config

SAMPLE_SYSCALL = 'type=SYSCALL msg=audit(1798004314.909:101): arch=c000003e syscall=257 success=yes exit=3 a0=ffffff9c a1=7ffd0000 a2=0 a3=1b6 items=0 ppid=5000 pid=5555 auid=1000 uid=0 gid=0 euid=0 suid=0 fsuid=0 egid=0 sgid=0 fsgid=0 tty=pts0 ses=1 comm="python3" exe="/usr/bin/python3" subj=unconfined key="linuxtrace_lab"'
SAMPLE_CWD = 'type=CWD msg=audit(1798004314.909:101): cwd="/home/lh034"'
SAMPLE_PATH = 'type=PATH msg=audit(1798004314.909:101): item=0 name="/etc/linuxtrace-lab/nginx.conf" inode=12345 dev=fd:00 mode=0100644 ouid=0 ogid=0 rdev=00:00 nametype=NORMAL cap_fp=0 cap_fi=0 cap_fe=0 cap_fver=0 cap_frootid=0'
SAMPLE_PROCTITLE = 'type=PROCTITLE msg=audit(1798004314.909:101): proctitle=707974686F6E33006C696E75787472616365'
UNRELATED = 'type=SYSCALL msg=audit(1798004314.999:102): arch=c000003e syscall=1 success=yes exit=1 a0=1 a1=2 a2=3 a3=4 items=0 ppid=1 pid=2 auid=4294967295 uid=0 gid=0 euid=0 suid=0 fsuid=0 egid=0 sgid=0 fsgid=0 tty=(none) ses=4294967295 comm="cron" exe="/usr/bin/cron" key="other_key"'


class AuditParserTests(unittest.TestCase):
    def test_group_merge_and_identity(self):
        groups = parse_audit_lines([SAMPLE_SYSCALL, SAMPLE_CWD, SAMPLE_PATH, SAMPLE_PROCTITLE, UNRELATED])
        self.assertEqual(len(groups), 2)
        p = _normalise_group(groups[0], "linuxtrace_lab")
        self.assertIsNotNone(p)
        self.assertEqual(p["auid"], 1000)
        self.assertEqual(p["euid"], 0)
        self.assertEqual(p["syscall_name"], "openat")
        self.assertEqual(p["paths"][0]["name"], "/etc/linuxtrace-lab/nginx.conf")
        self.assertEqual(p["comm"], "python3")
        # unrelated key must be filtered out
        self.assertIsNone(_normalise_group(groups[1], "linuxtrace_lab"))

    def test_auid_unset_is_unknown_not_root(self):
        line = SAMPLE_SYSCALL.replace("auid=1000", "auid=4294967295").replace('key="linuxtrace_lab"', 'key="linuxtrace_lab"')
        g = parse_audit_lines([line, SAMPLE_PATH])[0]
        p = _normalise_group(g, "linuxtrace_lab")
        self.assertIsNone(p["auid"])
        self.assertTrue(p["auid_unset"])


class LogParserTests(unittest.TestCase):
    def test_bind_failure(self):
        line = "2026/12/23 06:00:01 [emerg] 123#0: bind() to 127.0.0.1:18081 failed (98: Address already in use)"
        p = parse_error_line(line)
        self.assertEqual(p["level"], "emerg")
        self.assertIn("bind_failed", p["tags"]); self.assertIn("address_in_use", p["tags"])
        self.assertEqual(p["errno"], 98)

    def test_permission_denied(self):
        line = '2026/12/23 06:00:02 [error] 456#456: *1 open() "/var/lib/linuxtrace-lab/www/static/check.txt" failed (13: Permission denied), client: 127.0.0.1, server: _, request: "GET /static/check.txt HTTP/1.1", host: "127.0.0.1:18080"'
        p = parse_error_line(line)
        self.assertIn("permission_denied", p["tags"])
        self.assertEqual(p["path"], "/var/lib/linuxtrace-lab/www/static/check.txt")
        self.assertEqual(p["errno"], 13)

    def test_upstream_connect_failed(self):
        line = '2026/12/23 06:00:03 [error] 456#456: *2 connect() failed (111: Connection refused) while connecting to upstream, client: 127.0.0.1, server: _, request: "GET /health HTTP/1.1", upstream: "http://127.0.0.1:19091/health", host: "127.0.0.1:18080"'
        p = parse_error_line(line)
        self.assertIn("upstream_connect_failed", p["tags"])
        self.assertEqual(p["upstream"], "http://127.0.0.1:19091/health")


class StateParserTests(unittest.TestCase):
    def test_parse_ss_and_diff(self):
        text = """LISTEN 0 511 127.0.0.1:18080 0.0.0.0:* users:(("nginx",pid=2100,fd=6),("nginx",pid=2101,fd=6))
LISTEN 0 16 127.0.0.1:18081 0.0.0.0:* users:(("python3",pid=777,fd=3))
LISTEN 0 511 127.0.0.1:19090 0.0.0.0:* users:(("python3",pid=3100,fd=3))
LISTEN 0 128 0.0.0.0:22 0.0.0.0:* users:(("sshd",pid=900,fd=3))
"""
        cur = parse_ss(text, [18080, 18081, 19090])
        self.assertEqual(cur["18080"][0]["comm"], "nginx")
        self.assertEqual(cur["18081"][0]["pid"], 777)
        self.assertEqual(len(cur["19090"]), 1)
        self.assertNotIn("22", cur)
        payload = ports_payload(cur, None)
        self.assertTrue(payload["initial"]); self.assertEqual(len(payload["opened"]), 4)
        prev = parse_ss("LISTEN 0 511 127.0.0.1:18080 0.0.0.0:* users:(('nginx',pid=2100,fd=6))".replace("'", '"'), [18080])
        p = ports_payload(cur, prev)
        self.assertTrue(p["changed"])
        self.assertIn(18081, [o["port"] for o in p["opened"]])
        self.assertEqual(p["closed"], [])

    def test_state_payload_generation(self):
        old = {"service": "lt-nginx", "unit": "lt-nginx.service", "active_state": "active", "sub_state": "running", "main_pid": 2100,
               "main_start_ticks": 100, "workers": [{"pid": 2101, "start_ticks": 1000}], "worker_count": 1}
        new = dict(old, workers=[{"pid": 2201, "start_ticks": 2000}], worker_count=1)
        p = state_payload(new, old)
        self.assertTrue(p["generation_changed"]); self.assertEqual(p["workers_added"][0]["pid"], 2201); self.assertIn("workers", p["changed_fields"])
        self.assertEqual(state_payload(new, new)["changed_fields"], [])
        init = state_payload(old, None)
        self.assertTrue(init["initial"]); self.assertFalse(init["generation_changed"])


class ProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/health":
                    body = b"linuxtrace-ok\n"; self.send_response(200)
                elif self.path == "/wrong":
                    body = b"ok\n"; self.send_response(200)
                else:
                    body = b"not found\n"; self.send_response(404)
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            def log_message(self, *a): pass
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.port = cls.srv.server_address[1]
        cls.th = Thread(target=cls.srv.serve_forever, daemon=True); cls.th.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()

    def test_ok_body_mismatch_http_error_refused(self):
        spec = {"target": "entry", "url": f"http://127.0.0.1:{self.port}/health", "expected_body": "linuxtrace-ok", "business": True}
        r = probe_once(spec, 1000)
        self.assertEqual(r["result"], "ok"); self.assertEqual(r["status_code"], 200); self.assertTrue(r["body_match"])
        r = probe_once(dict(spec, url=f"http://127.0.0.1:{self.port}/wrong"), 1000)
        self.assertEqual(r["result"], "body_mismatch"); self.assertEqual(r["status_code"], 200); self.assertFalse(r["body_match"])
        r = probe_once(dict(spec, url=f"http://127.0.0.1:{self.port}/missing"), 1000)
        self.assertEqual(r["result"], "http_error"); self.assertEqual(r["status_code"], 404); self.assertEqual(r["error_kind"], "http_404")
        # find a closed port
        s = socket.socket(); s.bind(("127.0.0.1", 0)); closed = s.getsockname()[1]; s.close()
        r = probe_once(dict(spec, url=f"http://127.0.0.1:{closed}/health"), 500)
        self.assertEqual(r["result"], "conn_refused"); self.assertEqual(r["status_code"], None)


if __name__ == "__main__":
    unittest.main()
