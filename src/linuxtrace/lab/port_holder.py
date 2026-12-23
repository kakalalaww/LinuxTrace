"""Helper process that occupies a loopback TCP port for S05.

It binds + listens on 127.0.0.1:PORT, writes a JSON ready file with pid and
/proc start_ticks identity, and closes connections without replying so an HTTP
probe sees a non-ok result.  Cleaned up by PID + start_ticks identity only.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import sys
import time


def _start_ticks(pid: int) -> int | None:
    try:
        raw = open(f"/proc/{pid}/stat", encoding="utf-8").read()
        return int(raw[raw.rindex(")") + 2:].split()[19])
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18081)
    ap.add_argument("--pidfile", default=None)
    ap.add_argument("--readyfile", default=None)
    ap.add_argument("--identity-file", default=None)
    args = ap.parse_args(argv)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((args.host, args.port))
        sock.listen(16)
    except OSError as exc:
        print(f"[port-holder] bind failed: {exc}", file=sys.stderr, flush=True)
        return 100
    sock.settimeout(0.25)
    info = {"pid": os.getpid(), "start_ticks": _start_ticks(os.getpid()), "host": args.host, "port": args.port,
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if args.pidfile:
        with open(args.pidfile, "w") as f: f.write(str(os.getpid()) + "\n")
    if args.identity_file:
        with open(args.identity_file, "w") as f: json.dump(info, f)
    if args.readyfile:
        with open(args.readyfile, "w") as f: json.dump(info, f)
    print(f"[port-holder] occupied {args.host}:{args.port} pid={os.getpid()}", flush=True)
    stop = {"flag": False}

    def _stop(signum, frame):
        stop["flag"] = True
    signal.signal(signal.SIGTERM, _stop); signal.signal(signal.SIGINT, _stop)
    try:
        while not stop["flag"]:
            try:
                conn, _ = sock.accept()
                conn.close()  # deliberately no HTTP response
            except socket.timeout:
                continue
            except OSError:
                break
    finally:
        try: sock.close()
        except OSError: pass
        for p in (args.readyfile, args.pidfile):
            if p:
                try: os.unlink(p)
                except OSError: pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
