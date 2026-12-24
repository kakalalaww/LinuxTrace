"""Offline JSONL replay with the same deterministic engine as live analysis."""
from __future__ import annotations

import json
from pathlib import Path

from .correlation.engine import analyze
from .timeutil import stable_event_id

_REQUIRED = ("boot_id", "ts_us", "source", "source_id", "service", "kind", "payload")


def load_events_jsonl(path: str) -> list[dict]:
    events: list[dict] = []
    for i, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{i}: invalid JSON: {exc}") from exc
        if "payload" not in obj and "payload_json" in obj:
            obj["payload"] = json.loads(obj.pop("payload_json") or "{}")
        for k in _REQUIRED:
            if k not in obj:
                raise ValueError(f"{path}:{i}: missing field {k}")
        obj.setdefault("event_id", stable_event_id(obj["boot_id"], obj["source"], str(obj["source_id"])))
        obj.setdefault("ingest_mono_ns", 0)
        events.append(obj)
    return sorted(events, key=lambda e: (int(e["ts_us"]), e["event_id"]))


def replay_events(events: list[dict], cfg: dict, boot: str | None = None) -> dict:
    """Return deterministic analysis summary + incidents."""
    if boot is None and events:
        boots = {e["boot_id"] for e in events}
        boot = next(iter(boots)) if len(boots) == 1 else None
    incidents = analyze(events, cfg, boot=boot) if boot else analyze(events, cfg)
    summary = []
    for inc in incidents:
        top = inc["candidates"][0] if inc.get("candidates") else None
        inc_summary = inc.get("summary") or {}
        top_tied = bool(inc_summary.get("top_tied", False))
        top_candidates = inc_summary.get("top_candidates") or ([top["candidate"]] if top else [])
        summary.append({
            "incident_id": inc["incident_id"], "domain": inc.get("domain"), "service": inc["service"],
            "target": inc.get("target"), "kind": inc["kind"], "status": inc["status"],
            "opened_us": inc["opened_us"], "detected_us": inc.get("detected_us"), "resolved_us": inc.get("resolved_us"),
            "top_candidate": top["candidate"] if top else None, "top_score": top["score"] if top else 0,
            "classification": top["classification"] if top else "insufficient",
            "top_tied": top_tied, "top_candidates": top_candidates,
            "candidates": [{"candidate": c["candidate"], "rank": c["rank"], "score": c["score"],
                            "classification": c["classification"], "runtime_evidence": c["runtime_evidence"],
                            "tied_top": top_tied and c["score"] == (top["score"] if top else -1),
                            "summary": c["summary"], "counter_evidence": c["counter_evidence"],
                            "missing_evidence": c["missing_evidence"],
                            "reasons": [{k: r.get(k) for k in ("rule_id", "points", "event_id", "reason")} for r in c.get("reasons", [])]} for c in inc.get("candidates", [])],
            "evidence": inc.get("evidence", []),
            "missing_sources": inc.get("missing_sources", []),
        })
    return {"mode": "replay", "rule_version": cfg["analysis"].get("rule_version", "v3"),
            "event_count": len(events), "incident_count": len(incidents), "incidents": summary,
            "incidents_full": incidents}


def replay_file(path: str, cfg: dict) -> dict:
    return replay_events(load_events_jsonl(path), cfg)
