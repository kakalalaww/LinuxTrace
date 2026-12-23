#!/usr/bin/env python3
"""LinuxTrace lightweight real benchmark on the lab VM.

Groups: off (collector/web/bpf stopped) | collector (collector+web) | collector_bpf (collector+web+bpf).
Default scope: concurrency 8, warmup 3s, measure 12s, 3 repeats (reduced from the original plan's
30s+120s due course time; this is stated in docs/EXPERIMENTS.md and in the output metadata).
Records real throughput/latency/CPU/RSS/DB delta from /proc, /proc/stat and sqlite.
"""
import argparse
import csv
import http.client
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from linuxtrace.config import load_config, DEFAULT_CONFIG_PATH  # noqa: E402
from linuxtrace.timeutil import rand_suffix, now_us  # noqa: E402
from linuxtrace.lab.scenarios import reset_operational_state  # noqa: E402

ART = ROOT / "artifacts" / "bench"
TZ = datetime.now(timezone.utc).astimezone().tzinfo


def sh(argv, timeout=30):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:
        return ""


def is_active(unit):
    return sh(["systemctl", "is-active", unit]) == "active"


def main_pid(unit):
    try:
        return int(sh(["systemctl", "show", unit, "-p", "MainPID", "--value"]) or 0)
    except ValueError:
        return 0


def clk_tck():
    return os.sysconf("SC_CLK_TCK")


def proc_cpu_ticks(pid):
    try:
        raw = open(f"/proc/{pid}/stat", encoding="utf-8").read()
        parts = raw[raw.rindex(")") + 2:].split()
        return int(parts[11]) + int(parts[12])  # utime + stime
    except Exception:
        return 0


def proc_rss_mib(pid):
    try:
        for line in open(f"/proc/{pid}/status", encoding="utf-8"):
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024.0, 2)
    except Exception:
        pass
    return 0.0


def host_ticks():
    try:
        with open("/proc/stat", encoding="utf-8") as f:
            vals = [int(x) for x in f.readline().split()[1:]]
        return sum(vals)
    except Exception:
        return 0


def db_info(cfg):
    db = cfg["paths"]["db_path"]
    sizes = 0
    for p in (db, db + "-wal", db + "-shm"):
        try: sizes += os.path.getsize(p)
        except OSError: pass
    events = probes = incidents = 0
    try:
        import sqlite3
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        events = c.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        probes = c.execute("SELECT COUNT(*) FROM probes").fetchone()[0]
        incidents = c.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
        c.close()
    except Exception:
        pass
    return {"db_bytes": sizes, "events": events, "probes": probes, "incidents": incidents}


def snapshot(cfg):
    col_pid = main_pid("linuxtrace-collector.service")
    bpf_pid = main_pid("linuxtrace-bpf.service")
    s = {"mono": time.monotonic(), "host_ticks": host_ticks(),
         "collector_pid": col_pid, "collector_ticks": proc_cpu_ticks(col_pid) if col_pid else 0,
         "collector_rss_mib": proc_rss_mib(col_pid) if col_pid else 0.0,
         "bpf_pid": bpf_pid, "bpf_ticks": proc_cpu_ticks(bpf_pid) if bpf_pid else 0,
         "bpf_rss_mib": proc_rss_mib(bpf_pid) if bpf_pid else 0.0}
    s.update(db_info(cfg))
    return s


class LoadRunner:
    def __init__(self, url, concurrency, keepalive=True):
        self.url = url
        self.concurrency = concurrency
        self.keepalive = keepalive
        self.measuring = threading.Event()
        self.stop_evt = threading.Event()
        self.lock = threading.Lock()
        self.lat = []
        self.requests = 0
        self.errors = 0
        self.threads = []

    def _worker(self):
        host = "127.0.0.1"; port = 18080; path = "/health"
        conn = None
        hdr_conn = "keep-alive" if self.keepalive else "close"
        while not self.stop_evt.is_set():
            t0 = time.monotonic()
            ok = False
            try:
                if conn is None:
                    conn = http.client.HTTPConnection(host, port, timeout=2.0)
                conn.request("GET", path, headers={"Host": f"{host}:{port}", "Connection": hdr_conn, "User-Agent": "LinuxTrace-bench/1.0"})
                resp = conn.getresponse()
                body = resp.read(1024)
                ok = resp.status == 200 and body.strip() == b"linuxtrace-ok"
                if not self.keepalive or resp.will_close or not ok:
                    conn.close(); conn = None
            except Exception:
                ok = False
                try:
                    if conn is not None: conn.close()
                except Exception:
                    pass
                conn = None
            dt = (time.monotonic() - t0) * 1000.0
            if self.measuring.is_set():
                with self.lock:
                    self.lat.append(dt)
                    self.requests += 1
                    if not ok: self.errors += 1

    def start(self):
        self.threads = [threading.Thread(target=self._worker, daemon=True) for _ in range(self.concurrency)]
        for t in self.threads: t.start()

    def stop(self):
        self.stop_evt.set()
        for t in self.threads: t.join(timeout=3)


def pct(sorted_vals, q):
    if not sorted_vals: return 0.0
    i = int(round(q * (len(sorted_vals) - 1)))
    return round(sorted_vals[max(0, min(len(sorted_vals) - 1, i))], 2)


def set_group(group):
    # stop all trace services first (lab data plane stays up)
    for u in ("linuxtrace-web.service", "linuxtrace-collector.service", "linuxtrace-bpf.service"):
        subprocess.run(["systemctl", "stop", u], capture_output=True)
    if group in ("collector", "collector_bpf"):
        if group == "collector_bpf":
            subprocess.run(["systemctl", "start", "linuxtrace-bpf.service"], capture_output=True)
            time.sleep(0.6)
        subprocess.run(["systemctl", "start", "linuxtrace-collector.service"], capture_output=True)
        subprocess.run(["systemctl", "start", "linuxtrace-web.service"], capture_output=True)
        time.sleep(1.5)
    elif group != "off":
        raise ValueError(group)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--warmup", type=float, default=3.0)
    ap.add_argument("--duration", type=float, default=12.0)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--groups", default="off,collector,collector_bpf")
    ap.add_argument("--no-keepalive", action="store_true", help="reproduce v1 new-connection mode (more client churn)")
    args = ap.parse_args(argv)
    keepalive = not args.no_keepalive
    if os.geteuid() != 0:
        print("benchmark requires root (systemctl + state reset)", file=sys.stderr); return 2
    cfg = load_config(os.environ.get("LINUXTRACE_CONFIG") or DEFAULT_CONFIG_PATH)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_id = f"bench-{stamp}-{rand_suffix(4)}"
    ART.mkdir(parents=True, exist_ok=True)
    print(f"== LinuxTrace benchmark {run_id} warmup={args.warmup}s measure={args.duration}s repeats={args.repeat} concurrency={args.concurrency} conn={'keepalive' if keepalive else 'new'} ==", flush=True)
    # clean state, healthy baseline, all services running first
    reset_operational_state()
    for u in ("lt-backend.service", "lt-nginx.service", "linuxtrace-bpf.service", "linuxtrace-collector.service", "linuxtrace-web.service"):
        subprocess.run(["systemctl", "start", u], capture_output=True)
    time.sleep(2.0)
    groups = args.groups.split(",")
    rows = []
    for rep in range(1, args.repeat + 1):
        order = groups[rep % len(groups):] + groups[:rep % len(groups)]
        for group in order:
            set_group(group)
            # sanity: lab must serve health
            runner = LoadRunner("http://127.0.0.1:18080/health", args.concurrency, keepalive=keepalive)
            runner.start()
            time.sleep(args.warmup)
            s0 = snapshot(cfg)
            t0 = time.monotonic()
            runner.measuring.set()
            time.sleep(args.duration)
            t1 = time.monotonic()
            runner.measuring.clear()
            s1 = snapshot(cfg)
            runner.stop()
            elapsed = max(1e-6, t1 - t0)
            lat = sorted(runner.lat)
            n = len(lat); errs = runner.errors
            hz = clk_tck()
            host_cpu = round((s1["host_ticks"] - s0["host_ticks"]) / hz / elapsed * 100.0, 2)
            col_cpu = round((s1["collector_ticks"] - s0["collector_ticks"]) / hz / elapsed * 100.0, 2) if s1["collector_pid"] else 0.0
            bpf_cpu = round((s1["bpf_ticks"] - s0["bpf_ticks"]) / hz / elapsed * 100.0, 2) if s1["bpf_pid"] else 0.0
            row = {"run_id": run_id, "group": group, "repeat": rep, "concurrency": args.concurrency, "connection_mode": "keepalive" if keepalive else "new",
                   "warmup_s": args.warmup, "measure_s": args.duration,
                   "requests": n, "errors": errs, "rps": round(n / elapsed, 2),
                   "p50_ms": pct(lat, 0.50), "p95_ms": pct(lat, 0.95), "p99_ms": pct(lat, 0.99),
                   "mean_ms": round(statistics.mean(lat), 2) if lat else 0.0,
                   "host_cpu_pct": host_cpu, "collector_cpu_pct": col_cpu, "bpf_cpu_pct": bpf_cpu,
                   "collector_rss_mib": s1["collector_rss_mib"], "bpf_rss_mib": s1["bpf_rss_mib"],
                   "db_delta_bytes": s1["db_bytes"] - s0["db_bytes"], "events_delta": s1["events"] - s0["events"],
                   "probes_delta": s1["probes"] - s0["probes"], "incidents_delta": s1["incidents"] - s0["incidents"]}
            rows.append(row)
            print(f"  rep{rep} {group:13s} requests={n} err={errs} rps={row['rps']} p95={row['p95_ms']}ms host={host_cpu}% collector={col_cpu}% bpf={bpf_cpu}% rss={s1['collector_rss_mib']}/{s1['bpf_rss_mib']}MiB dbΔ={row['db_delta_bytes']}B", flush=True)
    # restore all services for normal use
    for u in ("linuxtrace-bpf.service", "linuxtrace-collector.service", "linuxtrace-web.service"):
        subprocess.run(["systemctl", "start", u], capture_output=True)
    time.sleep(1.5)
    csv_path = ART / f"bench_{stamp}.csv"
    fields = list(rows[0].keys())
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); [w.writerow(r) for r in rows]
    with open(ART / "bench.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); [w.writerow(r) for r in rows]
    summary = {"run_id": run_id, "warmup_s": args.warmup, "measure_s": args.duration, "repeat": args.repeat,
               "concurrency": args.concurrency, "connection_mode": "keepalive" if keepalive else "new", "groups": {}, "scope_note": "reduced from plan 30s+120s due course time; real VM measurements only; v2 uses persistent HTTP/1.1 keep-alive per worker to avoid ephemeral-port churn",
               "host": {"cpu_count": os.cpu_count(), "kernel": sh(["uname", "-r"]), "os": sh(["bash", "-lc", ". /etc/os-release; echo $PRETTY_NAME"])}}
    for g in groups:
        gr = [r for r in rows if r["group"] == g]
        summary["groups"][g] = {"rps_median": round(statistics.median([r["rps"] for r in gr]), 2),
                                 "p95_ms_median": round(statistics.median([r["p95_ms"] for r in gr]), 2),
                                 "host_cpu_pct_median": round(statistics.median([r["host_cpu_pct"] for r in gr]), 2),
                                 "collector_cpu_pct_median": round(statistics.median([r["collector_cpu_pct"] for r in gr]), 2),
                                 "bpf_cpu_pct_median": round(statistics.median([r["bpf_cpu_pct"] for r in gr]), 2),
                                 "collector_rss_mib_median": round(statistics.median([r["collector_rss_mib"] for r in gr]), 2),
                                 "bpf_rss_mib_median": round(statistics.median([r["bpf_rss_mib"] for r in gr]), 2),
                                 "db_delta_bytes_median": round(statistics.median([r["db_delta_bytes"] for r in gr]), 0),
                                 "errors_total": sum(r["errors"] for r in gr)}
    (ART / f"summary_{stamp}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (ART / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("summary:", json.dumps(summary["groups"], ensure_ascii=False))
    print("wrote", csv_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
