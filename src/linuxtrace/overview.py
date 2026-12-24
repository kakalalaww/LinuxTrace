"""Derived, read-only overview for CLI/API: disk vs running, health, incidents."""
from __future__ import annotations

import json

from .correlation.service import analyze_live
from .storage import Store
from .timeutil import boot_id, iso_utc, local_time, now_us


def _first_config_snapshot(store: Store, path: str) -> dict | None:
    r = store.conn.execute("SELECT * FROM snapshots WHERE role='config' AND path=? ORDER BY ts_us ASC, snapshot_id ASC LIMIT 1", (path,)).fetchone()
    return dict(r) if r else None


def _snapshot_for_sha(store: Store, path: str, sha: str | None) -> dict | None:
    if not sha:
        return None
    r = store.conn.execute("SELECT * FROM snapshots WHERE role='config' AND path=? AND sha256=? ORDER BY ts_us DESC, snapshot_id DESC LIMIT 1", (path, sha)).fetchone()
    return dict(r) if r else None


def _actions_asc(store: Store, kinds: tuple[str, ...] = ("reload", "check", "restore")) -> list[dict]:
    q = "SELECT * FROM actions WHERE kind IN (%s) ORDER BY ts_us ASC, action_id ASC" % ",".join("?" * len(kinds))
    rows = store.conn.execute(q, kinds).fetchall()
    out = []
    for r in rows:
        d = dict(r); d["command"] = json.loads(d.pop("command_json") or "[]"); d["payload"] = json.loads(d.pop("payload_json") or "{}"); out.append(d)
    return out


def _latest_probe(store: Store, target: str) -> dict | None:
    r = store.conn.execute(
        "SELECT e.ts_us AS ts_us, e.service AS service, p.target, p.status_code, p.elapsed_ms, p.result, p.body_match, p.error_kind, p.detail "
        "FROM events e JOIN probes p ON p.event_id=e.event_id WHERE p.target=? ORDER BY e.ts_us DESC, e.event_id DESC LIMIT 1", (target,)).fetchone()
    return dict(r) if r else None


def _source_health(store: Store, cfg: dict, now: int) -> dict:
    hb = store.get_checkpoint("collector_heartbeat")
    cps = {c["source"]: c for c in store.list_checkpoints()}
    sample_ms = int(cfg["collection"]["sample_ms"])
    stale_after_ms = max(3000, sample_ms * 3)
    hb_age = None if not hb else max(0, round((now - int(hb["updated_us"])) / 1000.0, 1))
    ccur = hb.get("cursor", {}) if hb else {}
    if not isinstance(ccur, dict):
        ccur = {}
    hb_stale = (hb_age is None or hb_age > stale_after_ms)
    tails = ccur.get("tails", {}) if isinstance(ccur.get("tails", {}), dict) else {}
    gaps = store.conn.execute("SELECT COUNT(*), COALESCE(MAX(ts_us),0) FROM events WHERE kind='collector.gap'").fetchone()
    last_gap = store.conn.execute("SELECT ts_us,payload_json FROM events WHERE kind='collector.gap' ORDER BY ts_us DESC LIMIT 1").fetchone()
    enabled = {
        "audit": bool(cfg["collection"].get("enable_audit", True)),
        "nginx_error": True,
        "journal": bool(cfg["collection"].get("enable_journal", True)),
        "bpf": bool(cfg["collection"].get("enable_bpf", False)),
    }
    sources = {}
    for name in ("audit", "nginx_error", "journal", "bpf"):
        cp = cps.get(name)
        active = bool(tails.get(name, False)) if not hb_stale else False
        # last poll age: heartbeat age when the tail was polled in a live cycle; else cursor's last event time
        last_poll_age = hb_age if (active and hb_age is not None) else (None if not cp else max(0, round((now - int(cp["updated_us"])) / 1000.0, 1)))
        sources[name] = {
            "configured": enabled[name], "cursor_present": bool(cp),
            "healthy": bool(enabled[name] and active),
            "tail_active": active,
            "last_poll_us": (int(hb["updated_us"]) if active and hb else (cp["updated_us"] if cp else None)),
            "last_poll_age_ms": last_poll_age,
        }
    sources["inotify"] = {"configured": bool(cfg["collection"].get("enable_inotify", True)),
                          "active": bool(ccur.get("inotify", False)),
                          "healthy": bool(ccur.get("inotify", False) and not hb_stale)}
    return {
        "heartbeat": {"present": bool(hb), "age_ms": hb_age, "stale": hb_stale,
                      "stale_after_ms": stale_after_ms, "pid": ccur.get("collector_pid"), "cycles": ccur.get("cycles"),
                      "last_cycle_us": ccur.get("last_cycle_us"), "boot_id": ccur.get("boot_id"),
                      "inotify": bool(ccur.get("inotify", False)), "tails": tails},
        "sources": sources,
        "gaps": {"count": int(gaps[0]), "last_gap_us": int(gaps[1]) if gaps[1] else None,
                 "last_gap": json.loads(last_gap[1]) if last_gap else None},
    }

def derive_overview(store: Store, cfg: dict, incidents: list[dict] | None = None, now: int | None = None) -> dict:
    now = now or now_us()
    boot = boot_id()
    if incidents is None:
        incidents = analyze_live(store, cfg, boot=boot, now=now)
    path = cfg["paths"]["config_file"]
    latest = store.latest_snapshot(role="config", path=path)
    baseline = _first_config_snapshot(store, path)
    actions = _actions_asc(store)
    # Identify reload outcomes using state events from the *action's own boot*.
    # A successful reload remains part of the running-version history across a host
    # reboot even though the current boot has no state event for that old action.
    reloads = [a for a in actions if a["kind"] == "reload"]
    state_by_boot: dict[str, list[dict]] = {}
    action_boot = {r["event_id"]: r["boot_id"] for r in store.conn.execute(
        "SELECT event_id, boot_id FROM events WHERE kind='action.reload'"
    ).fetchall()}
    observe_us = int(cfg["analysis"]["publish_observe_seconds"]) * 1_000_000
    inc_by_id = {i["incident_id"]: i for i in incidents}
    last_applied = None
    last_reload = None
    reload_outcomes: list[dict] = []
    for a in reloads:
        iid = "pub-reload-" + a["event_id"]
        if iid in inc_by_id:
            outcome = "failed"
        else:
            action_boot_id = action_boot.get(a.get("event_id") or "", boot)
            if action_boot_id not in state_by_boot:
                state_by_boot[action_boot_id] = store.fetch_events(boot_id=action_boot_id, kind="service.state")
            state_events = state_by_boot[action_boot_id]
            try:
                cmd_start = min(int(a["ts_us"]), int(a["payload"].get("start_us", a["ts_us"])))
            except (TypeError, ValueError):
                cmd_start = int(a["ts_us"])
            g = next((e for e in state_events if e["service"] == cfg["service"]["id"]
                      and cmd_start <= e["ts_us"] <= a["ts_us"] + observe_us
                      and (e.get("payload") or {}).get("generation_changed")
                      and (e.get("payload") or {}).get("workers_added")), None)
            outcome = "applied" if g else "unknown"
            if outcome == "applied":
                last_applied = a
        last_reload = {"action_id": a["action_id"], "event_id": a["event_id"], "ts_us": a["ts_us"], "ok": bool(a["ok"]),
                       "outcome": outcome, "config_sha256": a["payload"].get("config_sha256")}
        reload_outcomes.append(last_reload)
    active_publish = [i for i in incidents if i.get("domain") == "publish" and i.get("status") == "open"]
    running_sha = None
    running_src = "unknown"
    if last_applied is not None:
        running_sha = last_applied["payload"].get("config_sha256")
        running_src = "applied_reload"
    elif baseline is not None:
        running_sha = baseline.get("sha256")
        running_src = "baseline"
    disk_sha = latest.get("sha256") if latest else None
    disk_state = latest.get("state") if latest else "missing"
    if active_publish:
        config_state = "publish_failed"
        label = "发布失败（旧配置/服务仍在运行）"
        if any("check" in i["incident_id"] for i in active_publish) and not any(i.get("kind") == "publish_failed" for i in active_publish):
            config_state = "check_failed"; label = "配置校验失败，未发布"
    elif disk_state != "present":
        config_state = "unreadable"; label = f"当前磁盘配置 {disk_state}"
    elif running_sha is not None and disk_sha == running_sha:
        config_state = "applied" if last_applied else "baseline"
        label = "磁盘配置与已生效运行版本一致" if last_applied else "基线配置运行中"
    elif running_sha is None:
        config_state = "unknown"; label = "未确认运行版本"
    else:
        config_state = "modified_unapplied"; label = "已修改，未观察到生效（旧运行版本仍在服务）"
    running_snap = _snapshot_for_sha(store, path, running_sha)
    probes = {t: _latest_probe(store, t) for t in ("entry", "static", "candidate", "backend")}
    for p in probes.values():
        if p:
            p["ts_iso"] = iso_utc(p["ts_us"]); p["ts_local"] = local_time(p["ts_us"], cfg["display"]["timezone"])
    open_incidents = [i for i in incidents if i.get("status") == "open"]
    business_open = [i for i in open_incidents if i.get("domain") == "business"]
    publish_open = [i for i in open_incidents if i.get("domain") == "publish"]
    health = _source_health(store, cfg, now)
    return {
        "generated_at_us": now, "generated_at_iso": iso_utc(now),
        "mode": cfg["mode"], "rule_version": cfg["analysis"].get("rule_version", "v3"),
        "timezone": cfg["display"]["timezone"],
        "service": {"id": cfg["service"]["id"], "unit": cfg["service"]["unit"], "backend_id": cfg["service"]["backend_id"],
                    "backend_unit": cfg["service"]["backend_unit"], "expected_port": cfg["service"]["expected_port"],
                    "candidate_port": cfg["service"]["candidate_port"], "backend_port": cfg["service"]["backend_port"]},
        "disk": None if not latest else {"snapshot_id": latest["snapshot_id"], "sha256": latest.get("sha256"),
                                          "short_sha": (latest.get("sha256") or "")[:12], "ts_us": latest["ts_us"],
                                          "ts_local": local_time(latest["ts_us"], cfg["display"]["timezone"]),
                                          "state": latest.get("state"), "mode": latest.get("mode"),
                                          "uid": latest.get("uid"), "gid": latest.get("gid"), "size_bytes": latest.get("size_bytes")},
        "running": {"sha256": running_sha, "short_sha": (running_sha or "")[:12] if running_sha else None,
                    "snapshot_id": running_snap["snapshot_id"] if running_snap else None, "source": running_src,
                    "reload": last_applied and {"action_id": last_applied["action_id"], "ts_us": last_applied["ts_us"], "ts_local": local_time(last_applied["ts_us"], cfg["display"]["timezone"])}},
        "config_state": config_state, "config_state_label": label,
        "last_reload": last_reload, "reload_outcomes": reload_outcomes,
        "probes": probes,
        "business": {"entry_ok": bool(probes["entry"] and probes["entry"]["result"] == "ok"),
                     "static_ok": bool(probes["static"] and probes["static"]["result"] == "ok"),
                     "backend_ok": bool(probes["backend"] and probes["backend"]["result"] == "ok"),
                     "candidate_ok": bool(probes["candidate"] and probes["candidate"]["result"] == "ok")},
        "incidents": {"open_total": len(open_incidents), "open_business": len(business_open), "open_publish": len(publish_open),
                      "open": [{"incident_id": i["incident_id"], "domain": i.get("domain"), "kind": i.get("kind"),
                                "target": i.get("target"), "title": i.get("title"), "opened_us": i.get("opened_us"),
                                "detected_us": i.get("detected_us"), "status": i.get("status"),
                                "summary": i.get("summary")} for i in open_incidents]},
        "collector": health,
        "counts": {"events": store.count_events(), "snapshots": int(store.conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]),
                   "incidents": int(store.conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0])},
    }
