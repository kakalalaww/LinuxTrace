"""Web security/contract tests: allowlisted static files, methods, headers and request limits."""
from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from linuxtrace import __version__
from linuxtrace.storage import Store
from linuxtrace.web.server import STATIC_DIR, Handler
from tests.helpers import cfg_for


class WebSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cfg = cfg_for(Path(cls.tmp.name))
        for p in ("etc", "www/static", "log", "run", "state"):
            (Path(cls.tmp.name) / "root" / p).mkdir(parents=True, exist_ok=True)
        cls.store = Store(cls.cfg["paths"]["db_path"]); cls.store.close()
        handler = type("SecHandler", (Handler,), {"cfg": cls.cfg, "static_dir": STATIC_DIR})
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True); cls.th.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); cls.th.join(timeout=3); cls.tmp.cleanup()

    def _req(self, method, path, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            c.request(method, path, headers={"Host": host} if host is not None else {})
            r = c.getresponse(); body = r.read(); return r.status, dict(r.getheaders()), body
        finally:
            c.close()

    def test_static_allowlist_and_traversal_rejected(self):
        for path in ("/", "/index.html", "/static/app.js", "/static/style.css"):
            code, hdr, body = self._req("GET", path)
            self.assertEqual(code, 200, path); self.assertGreater(len(body), 100)
        for path in ("/static/../web/server.py", "/static/..%2f..%2fserver.py", "/static/%2e%2e/secret",
                     "/static/../config.py", "/static/", "/static/unknown.js", "/api/unknown", "/etc/passwd"):
            code, hdr, body = self._req("GET", path)
            self.assertEqual(code, 404, path)
            self.assertIn(b"error", body)

    def test_security_headers_present_on_html_and_api(self):
        for path in ("/", "/api/health", "/api/events?limit=1"):
            code, hdr, body = self._req("GET", path)
            self.assertEqual(code, 200, path)
            low = {k.lower(): v for k, v in hdr.items()}
            self.assertIn("content-security-policy", low)
            self.assertEqual(low.get("x-content-type-options"), "nosniff")
            self.assertEqual(low.get("x-frame-options"), "DENY")
            self.assertEqual(low.get("referrer-policy"), "no-referrer")
            self.assertEqual(low.get("cache-control"), "no-store")
            self.assertIn("permissions-policy", low)
            self.assertEqual(low.get("cross-origin-resource-policy"), "same-origin")

    def test_head_no_body_and_write_methods_blocked(self):
        code, hdr, body = self._req("HEAD", "/")
        self.assertEqual(code, 200); self.assertEqual(body, b"")
        low = {k.lower(): v for k, v in hdr.items()}; self.assertGreater(int(low.get("content-length", "0")), 100)
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            code, hdr, body = self._req(method, "/api/events")
            self.assertEqual(code, 405, method)
            low = {k.lower(): v for k, v in hdr.items()}
            self.assertIn("application/json", low.get("content-type", ""))
            self.assertIn(b"method_not_allowed", body)

    def test_overview_exposes_package_version(self):
        code, hdr, body = self._req("GET", "/api/overview")
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertEqual(data.get("version"), __version__)
        self.assertIn("collector", data); self.assertIn("config_state", data)

    def test_long_uri_rejected(self):
        code, hdr, body = self._req("GET", "/api/events?limit=1&x=" + ("a" * 5000))
        self.assertEqual(code, 414)
        self.assertIn(b"uri_too_long", body)

    def test_host_header_allowlist_blocks_dns_rebinding(self):
        code, hdr, body = self._req("GET", "/api/health", host="attacker.example")
        self.assertEqual(code, 403)
        self.assertIn(b"forbidden_host", body)
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            code, hdr, body = self._req("GET", "/api/health", host=host)
            self.assertEqual(code, 200, host)


if __name__ == "__main__":
    unittest.main()
