#!/usr/bin/env python3
"""CI gate: re-run the deterministic rule engine over all committed formal run event logs.

This brings real acceptance evidence into offline CI without needing the lab VM:
- loads each artifacts/runs/<run_id>/events.jsonl (real VM events from formal acceptance);
- replays twice with the same rule engine and asserts deterministic summary output;
- extracts every candidate/score pair recorded in actual.json (S03/S06/S07/S08/S09/S12/S14/S15/S16)
  and requires the replayed incidents to contain the same candidate, score and classification.

It does NOT prove live collection/recovery; those remain the VM acceptance suite
(and the P0 self-hosted-runner roadmap item).  It proves the rules still reproduce
the recorded real-run conclusions after pure-code refactors/CI changes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from linuxtrace.config import load_config  # noqa: E402
from linuxtrace.replay import load_events_jsonl, replay_events  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def collect_expected(obj, path: str = "", out: list | None = None) -> list:
    if out is None:
        out = []
    if isinstance(obj, dict):
        if "candidate" in obj and "score" in obj and isinstance(obj.get("score"), (int, float)):
            out.append((path, str(obj["candidate"]), int(obj["score"]), obj.get("classification")))
        for k, v in obj.items():
            collect_expected(v, path + "." + str(k), out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            collect_expected(v, path + "[" + str(i) + "]", out)
    return out


def audit_evidence(incidents: list[dict], by_id: dict[str, dict]) -> list[str]:
    """Audit the evidence contract on the full replay objects (not just top pairs)."""
    issues: list[str] = []
    for inc in incidents:
        opened = int(inc["opened_us"])
        for cand in inc.get("candidates", []):
            name = cand.get("candidate")
            reasons = cand.get("reasons", [])
            if int(cand.get("score", 0)) != min(100, sum(int(r.get("points", 0)) for r in reasons)):
                issues.append(f"{inc['incident_id']}/{name}: score != sum(reason points)")
            score = int(cand.get("score", 0)); runtime = bool(cand.get("runtime_evidence"))
            expected = "strong" if (score >= 75 and runtime) else ("moderate" if score >= 50 else "insufficient")
            if cand.get("classification") != expected:
                issues.append(f"{inc['incident_id']}/{name}: classification {cand.get('classification')} != {expected}")
            for r in reasons:
                if r.get("event_id") not in by_id:
                    issues.append(f"{inc['incident_id']}/{name}: missing reason event {r.get('event_id')}")
            for c in cand.get("counter_evidence", []):
                if c.get("event_id") not in by_id:
                    issues.append(f"{inc['incident_id']}/{name}: missing counter event {c.get('event_id')}")
            fields = [r for r in reasons if r.get("rule_id") == "field_match"]
            indep = [r for r in reasons if r.get("rule_id") == "independent_evidence"]
            if fields and indep and fields[-1].get("event_id") == indep[-1].get("event_id"):
                issues.append(f"{inc['incident_id']}/{name}: field_match and independent_evidence reuse one event")
            if inc.get("domain") == "business" and fields:
                ev = by_id.get(fields[-1].get("event_id"), {})
                if int(ev.get("ts_us", 0)) > opened:
                    issues.append(f"{inc['incident_id']}/{name}: field_match event postdates opened_us")
    return issues


def _comparable(incidents: list[dict]) -> list:
    """Rule conclusions that must survive order/time/source ablations (no IDs/evidence)."""
    return sorted((
        (i.get("domain"), i.get("target"), i.get("kind"), i.get("status"),
         i.get("top_candidate"), int(i.get("top_score") or 0), i.get("classification"),
         tuple(sorted((c.get("candidate"), int(c.get("score") or 0), c.get("classification"),
                        bool(c.get("runtime_evidence"))) for c in i.get("candidates", []))))
        for i in incidents
    ))


def shifted_events(events: list[dict]) -> list[dict]:
    """Shift every timestamp the engine reads, including action payload bounds."""
    delta = 86400_000_000
    out = []
    for e in events:
        payload = dict(e.get("payload") or {})
        for key in ("start_us", "end_us", "ts_us", "audit_ts_us"):
            if isinstance(payload.get(key), (int, float)):
                payload[key] = int(payload[key]) + delta
        out.append(dict(e, ts_us=int(e["ts_us"]) + delta, boot_id="meta-" + e["boot_id"], payload=payload))
    return out


def main() -> int:
    cfg = load_config(str(ROOT / "configs" / "config.json"))
    runs_dir = ROOT / "artifacts" / "runs"
    runs = sorted(p for p in runs_dir.iterdir() if p.is_dir() and (p / "events.jsonl").exists())
    if not runs:
        print("verify_runs: no run directories with events.jsonl found")
        return 2
    failures: list[str] = []
    total_events = 0
    total_pairs = 0
    total_audited = 0
    total_metamorphic = 0
    pairs_by_case: dict[str, int] = {}
    fixture_runs = 0
    for r in runs:
        rid = r.name
        try:
            case = rid.split("-")[2] if len(rid.split("-")) > 2 else "?"
            # S12 is an offline-replay scenario: its recorded replay_incident comes from this fixture,
            # not from the run's live event log.  Replay the same fixture to reproduce that observation.
            replay_source = (FIXTURES / "port-change-no-audit.jsonl") if case == "S12" else (r / "events.jsonl")
            if case == "S12":
                fixture_runs += 1
            events = load_events_jsonl(str(replay_source))
            a = replay_events(events, cfg)
            b = replay_events(events, cfg)
            sa = json.dumps(a["incidents"], ensure_ascii=False, sort_keys=True)
            sb = json.dumps(b["incidents"], ensure_ascii=False, sort_keys=True)
            if sa != sb:
                failures.append(rid + ": non-deterministic replay output")
            base_sig = _comparable(a["incidents"])
            variants = {
                "reversed-input": list(reversed(events)),
                "time-shifted": shifted_events(events),
                "without-bpf": [e for e in events if e.get("source") != "bpf"],
                "without-audit": [e for e in events if e.get("source") != "audit"],
            }
            for variant_name, variant_events in variants.items():
                vres = replay_events(variant_events, cfg)
                if _comparable(vres["incidents"]) != base_sig:
                    failures.append(rid + f": metamorphic violation ({variant_name})")
                else:
                    total_metamorphic += 1
            by_id = {e["event_id"]: e for e in events}
            violations = audit_evidence(a.get("incidents_full", []), by_id)
            total_audited += sum(len(i.get("candidates", [])) for i in a.get("incidents_full", []))
            for v in violations:
                failures.append(rid + ": evidence contract: " + v)
            replay_c = {}
            for inc in a["incidents"]:
                for c in inc.get("candidates", []):
                    replay_c[(c["candidate"], int(c["score"]))] = c.get("classification")
            actual = json.loads((r / "actual.json").read_text(encoding="utf-8"))
            expected = collect_expected(actual.get("observations", {}))
            matched = 0
            for path, cand, score, cls in expected:
                got = replay_c.get((cand, score))
                if got is None:
                    failures.append(f"{rid}: expected candidate {cand}/{score} ({path}) not reproduced; replay={sorted(replay_c)}")
                    continue
                if cls is not None and got != cls:
                    failures.append(f"{rid}: candidate {cand}/{score} classification {got!r} != recorded {cls!r}")
                    continue
                matched += 1
            total_pairs += matched
            total_events += len(events)
            pairs_by_case[case] = pairs_by_case.get(case, 0) + matched
            print(f"PASS  {rid}  events={len(events)}  replayed_incidents={a['incident_count']}  recorded_tops={len(expected)}  matched={matched}" + ("  [S12 fixture]" if case == "S12" else ""))
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{rid}: {type(exc).__name__}: {exc}")
            print(f"FAIL  {rid}: {type(exc).__name__}: {exc}")
    print()
    print(f"verify_runs: runs={len(runs)} events_replayed={total_events} recorded_candidate_pairs={total_pairs} audited_candidates={total_audited} metamorphic_checks={total_metamorphic} cases_with_pairs={dict(sorted(pairs_by_case.items()))} failures={len(failures)}")
    if failures:
        for f in failures[:20]:
            print("  - " + f)
        return 1
    print(f"verify_runs: OK — {len(runs)} formal runs replay deterministically ({len(runs) - fixture_runs} live event logs + {fixture_runs} S12 fixture replays) and reproduce {total_pairs} recorded candidate/score conclusions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
