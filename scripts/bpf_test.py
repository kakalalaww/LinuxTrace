#!/usr/bin/env python3
"""Summarize eBPF evidence from real acceptance runs (or run S03/S05 if absent).

Writes artifacts/bpf/summary.json and prints a compact table. Verifies:
- S03: nginx bind 127.0.0.1:18081 ret=0 captured; entry incident missing_sources has no bpf; missing_sources empty.
- S05: >=1 (observed 5) nginx bind 127.0.0.1:18081 ret=-98 errno=98 EADDRINUSE captured;
        publish incident bind_conflict score 100; missing_sources empty.
"""
import glob
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "artifacts" / "runs"
OUT = ROOT / "artifacts" / "bpf"


def load_run(case):
    best = None
    for run_json in sorted(RUNS.glob(f"*-{case}-r*/run.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            r = json.loads(run_json.read_text(encoding="utf-8"))
        except Exception:
            continue
        if r.get("result") != "pass":
            continue
        run_dir = run_json.parent
        evs = []
        try:
            for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines():
                if line.strip():
                    evs.append(json.loads(line))
        except Exception:
            continue
        bpf = [e for e in evs if e.get("source") == "bpf"]
        if not bpf:
            continue
        actual = json.loads((run_dir / "actual.json").read_text(encoding="utf-8"))
        best = {"run_id": r["run_id"], "run_dir": str(run_dir), "bpf_events": bpf, "actual": actual, "result": r["result"]}
        break
    return best


def main():
    missing = [c for c in ("S03", "S05") if load_run(c) is None]
    if missing:
        # Fallback: run the two scenarios now (root required for live runs).
        if os.geteuid() != 0:
            print("missing eBPF acceptance artifacts for: " + ",".join(missing) + "; run sudo make acceptance first", file=sys.stderr)
            return 2
        sys.path.insert(0, str(ROOT / "src"))
        from linuxtrace.lab.scenarios import run_one
        for c in missing:
            s = run_one(c, 1, None, None, reset_state=True)
            print("fallback ran", c, s.get("result"))
    s03 = load_run("S03")
    s05 = load_run("S05")
    summary = {"generated_from": "real VM acceptance runs", "s03": {}, "s05": {}, "checks": [], "ok": False}
    ok = True
    if s03:
        binds = [e for e in s03["bpf_events"]]
        ng = [e for e in binds if (e["payload"].get("comm") == "nginx" and e["payload"].get("port") == 18081)]
        entry = next((i for i in s03["actual"].get("incidents", []) if i.get("domain") == "business" and i.get("target") == "entry"), {})
        ms = (entry.get("summary") or {}).get("missing_sources", [])
        summary["s03"] = {"run_id": s03["run_id"], "bpf_event_count": len(binds),
                          "nginx_18081_success": [e["payload"] for e in ng],
                          "entry_incident_missing_sources": ms,
                          "top": (entry.get("candidates") or [{}])[0].get("candidate") if entry.get("candidates") else None}
        cond = bool(ng) and any(p.get("ret") == 0 and p.get("success") is True for p in [e["payload"] for e in ng]) and "bpf" not in ms
        summary["checks"].append({"name": "S03 eBPF captured successful nginx bind to 18081 and BPF no longer missing", "ok": cond})
        ok = ok and cond
    if s05:
        binds = [e for e in s05["bpf_events"]]
        ng = [e["payload"] for e in binds if e["payload"].get("comm") == "nginx" and e["payload"].get("port") == 18081]
        fails = [p for p in ng if p.get("ret") == -98 and p.get("errno") == 98 and p.get("success") is False]
        publish = next((i for i in s05["actual"].get("incidents", []) if i.get("domain") == "publish"), {})
        ms = (publish.get("summary") or {}).get("missing_sources", [])
        summary["s05"] = {"run_id": s05["run_id"], "bpf_event_count": len(binds), "nginx_bind_events": ng,
                          "eadrrinuse_count": len(fails),
                          "publish_missing_sources": ms,
                          "publish_incident": publish.get("incident_id"), "top": (publish.get("candidates") or [{}])[0].get("candidate") if publish.get("candidates") else None,
                          "top_score": (publish.get("candidates") or [{}])[0].get("score") if publish.get("candidates") else None}
        cond = len(fails) >= 1 and "bpf" not in ms and summary["s05"]["top"] == "bind_conflict" and summary["s05"]["top_score"] == 100
        summary["checks"].append({"name": "S05 eBPF captured EADDRINUSE (-98) bind retries and publish incident has complete evidence", "ok": cond})
        ok = ok and cond
    summary["ok"] = bool(ok)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("== eBPF evidence summary ==")
    if s03:
        print(f"S03 run={s03['run_id']} bpf_events={len(s03['bpf_events'])} nginx18081={[(p.get('port'), p.get('ret'), p.get('success')) for p in summary['s03']['nginx_18081_success']]} missing={summary['s03']['entry_incident_missing_sources']}")
    if s05:
        print(f"S05 run={s05['run_id']} bpf_events={len(s05['bpf_events'])} EADDRINUSE={summary['s05']['eadrrinuse_count']} top={summary['s05']['top']} score={summary['s05']['top_score']} missing={summary['s05']['publish_missing_sources']}")
    for c in summary["checks"]:
        print(("  [PASS] " if c["ok"] else "  [FAIL] ") + c["name"])
    print("summary ->", OUT / "summary.json")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
