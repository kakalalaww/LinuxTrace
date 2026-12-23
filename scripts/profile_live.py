#!/usr/bin/env python3
"""Compare unbounded live analysis vs bounded lookback on the current VM DB.

Usage (VM, root or read access to state DB):
  sudo -E PYTHONPATH=/opt/linuxtrace/src .venv/bin/python scripts/profile_live.py --iterations 6
Writes artifacts/perf/lookback_profile_<UTC timestamp>.json and prints a compact table.
No data is modified.  Early measurement on 29,513-event DB (2026-12-23 17:05 CST):
full fetch+analyze ~0.33-0.42 s, 108 MiB; bounded 900 s lookback 3,484 events
~0.04-0.05 s total, 36-41 MiB (see docs/EXPERIMENTS.md upgrade section).
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from linuxtrace.config import load_config, DEFAULT_CONFIG_PATH  # noqa: E402
from linuxtrace.storage import Store  # noqa: E402
from linuxtrace.timeutil import boot_id, now_us  # noqa: E402
from linuxtrace.correlation.engine import analyze  # noqa: E402
from linuxtrace.correlation.service import analyze_live, load_live_events, live_window_bounds  # noqa: E402


def rss_kib():
    for line in open("/proc/self/status", encoding="utf-8"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iterations", type=int, default=4)
    args = ap.parse_args()
    cfg = load_config(os.environ.get("LINUXTRACE_CONFIG") or DEFAULT_CONFIG_PATH)
    st = Store(cfg["paths"]["db_path"], readonly=True)
    boot = boot_id()
    out = {"generated_at_us": now_us(), "boot_id": boot, "lookback_seconds": cfg["analysis"].get("live_lookback_seconds", 900),
           "total_events": int(st.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]), "modes": {}}
    for mode in ("full", "bounded"):
        recs = []
        for i in range(args.iterations):
            t0 = time.monotonic()
            if mode == "full":
                evs = st.fetch_events(boot_id=boot); t1 = time.monotonic()
                incs = analyze(evs, cfg, boot=boot); t2 = time.monotonic()
            else:
                evs = load_live_events(st, cfg, boot=boot); t1 = time.monotonic()
                incs = analyze(evs, cfg, boot=boot); t2 = time.monotonic()
            recs.append({"iteration": i, "events": len(evs), "incidents": len(incs),
                         "fetch_s": round(t1 - t0, 4), "analyze_s": round(t2 - t1, 4), "rss_kib": rss_kib()})
            del evs, incs
        out["modes"][mode] = recs
    st.close()
    out["summary"] = {m: {"events": recs[0]["events"],
                           "fetch_s_median": round(sorted(r["fetch_s"] for r in recs)[len(recs)//2], 4),
                           "analyze_s_median": round(sorted(r["analyze_s"] for r in recs)[len(recs)//2], 4),
                           "rss_kib_max": max(r["rss_kib"] for r in recs)} for m, recs in out["modes"].items()}
    dest = ROOT / "artifacts" / "perf"; dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = dest / f"lookback_profile_{stamp}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out["summary"], ensure_ascii=False))
    print("wrote", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
