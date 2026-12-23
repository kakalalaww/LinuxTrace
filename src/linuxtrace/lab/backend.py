"""Independent lab backend: tiny stdlib HTTP server returning the contract body."""
from __future__ import annotations

import argparse
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BODY = b"linuxtrace-ok\n"


class Handler(BaseHTTPRequestHandler):
    server_version = "LinuxTraceBackend/1.0"

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/health":
            body = BODY
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            body = b"not found\n"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def log_message(self, fmt, *args):
        # avoid noisy stdout; systemd journal has service lifecycle
        return


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="LinuxTrace lab backend")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=19090)
    ap.add_argument("--body", default="linuxtrace-ok")
    args = ap.parse_args(argv)
    global BODY
    BODY = (args.body + "\n").encode("utf-8")
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    srv.daemon_threads = True
    print(f"[lt-backend] listening on {args.host}:{args.port}", flush=True)

    def _stop(signum, frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        srv.serve_forever(poll_interval=0.2)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
