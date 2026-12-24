"""Pure, deterministic evidence correlation engine for LinuxTrace.

The engine consumes a list of normalised events (dicts with parsed payload) and
returns incident objects with ranked candidates and per-reason evidence.

Design principles
-----------------
- Disk config, publish action, observed activation and business result are
  tracked separately.  A config change, a reload action or a single probe
  failure never opens an incident by itself.
- Business incident: >= fail_count consecutive failed probes for a monitored
  business target; resolved after >= recover_count consecutive successes.
- Candidates are generated only from explicit triggers (semantic config
  fields, dependency state transitions, static metadata changes), then scored
  with the published rule weights.  Scores are ranking weights, not
  probabilities.  A candidate without runtime evidence cannot be "strong".
- Replay uses original event timestamps; same input + same rule_version gives
  the same ranking.
- Publish failures are stored as separate incidents with domain='publish';
  they never count as business interruption.
"""
from __future__ import annotations

import hashlib
from typing import Any, Iterable
from urllib.parse import urlsplit

BUSINESS_TARGETS = {"entry": "entry_unavailable", "static": "static_unavailable"}
BUSINESS_TARGET_LABEL = {"entry": "固定入口 /health", "static": "静态页 /static/check.txt"}
RULES_VERSION_FALLBACK = "v3"


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------
def _sort(events: Iterable[dict]) -> list[dict]:
    return sorted(events, key=lambda e: (int(e["ts_us"]), e["event_id"]))


def _latest(events: list[dict], **cond: Any) -> dict | None:
    for e in reversed(events):
        if all(e.get(k) == v for k, v in cond.items()):
            return e
    return None


def _tags(ev: dict) -> list[str]:
    return list((ev.get("payload") or {}).get("tags") or [])


def _reason(rule_id: str, points: int, ev: dict, reason: str) -> dict:
    return {"rule_id": rule_id, "points": int(points), "event_id": ev["event_id"], "reason": reason}


def _build_candidate(name: str, reasons: list[dict], runtime: bool, summary: str,
                     counter: list[dict] | None = None, missing: list[str] | None = None) -> dict:
    score = min(100, sum(r["points"] for r in reasons))
    if score >= 75 and runtime:
        cls = "strong"
    elif score >= 50:
        cls = "moderate"
    else:
        cls = "insufficient"
    return {
        "candidate": name, "score": score, "max_score": 100, "classification": cls,
        "runtime_evidence": bool(runtime), "summary": summary, "reasons": reasons,
        "counter_evidence": counter or [], "missing_evidence": missing or [],
    }


def _classify_rank(candidates: list[dict]) -> list[dict]:
    # deterministic order: score desc, then candidate name asc
    ordered = sorted(candidates, key=lambda c: (-c["score"], c["candidate"]))
    for i, c in enumerate(ordered, 1):
        c["rank"] = i
    return ordered


def _top_tie_info(candidates: list[dict]) -> tuple[bool, list[str]]:
    """Return (is_tied, candidate names) for all candidates at the top score."""
    if not candidates:
        return False, []
    top = max(int(c.get("score", 0)) for c in candidates)
    names = [c["candidate"] for c in candidates if int(c.get("score", 0)) == top]
    return len(names) > 1, names


def _expected_backend(cfg: dict) -> str:
    u = urlsplit(cfg["service"]["backend_probe"]["url"])
    return f"{u.hostname}:{u.port or 80}"


def _expected_port(cfg: dict) -> int:
    return int(cfg["service"]["expected_port"])


def _same_boot_window(events: list[dict], boot: str, lo: int, hi: int) -> list[dict]:
    return [e for e in events if e["boot_id"] == boot and lo <= int(e["ts_us"]) <= hi]


def _in_incident_window(ev: dict, incident_boot: str, lo: int, hi: int) -> bool:
    return ev["boot_id"] == incident_boot and lo <= int(ev["ts_us"]) <= hi


def _in_cause_window(ev: dict, incident_boot: str, lo: int, opened_us: int) -> bool:
    """Deterministic change/state triggers must not postdate the first failure."""
    return ev["boot_id"] == incident_boot and lo <= int(ev["ts_us"]) <= opened_us


def _bind_failed_logs(events: list[dict], start_us: int, end_us: int) -> list[dict]:
    out = []
    for e in events:
        if e.get("kind") != "nginx.error":
            continue
        if not (start_us <= int(e["ts_us"]) <= end_us):
            continue
        tags = _tags(e)
        if "bind_failed" in tags or "address_in_use" in tags:
            out.append(e)
        elif (e.get("payload") or {}).get("level") in ("emerg", "alert", "crit") and "bind" in (e["payload"].get("message") or "").lower():
            out.append(e)
    return _sort(out)


def _reload_after(events: list[dict], config_ts: int, hi: int, service: str = "lt-nginx") -> list[dict]:
    return _sort([e for e in events if e.get("kind") == "action.reload" and e.get("service") == service
                  and config_ts <= int(e["ts_us"]) <= hi])


def _reload_start_us(act: dict) -> int:
    """Earliest time at which a reload command could have changed generation.

    action events carry both start_us/end_us; systemctl reload can return (thus end_us)
    a few ms after the collector already observed the new worker generation."""
    end = int(act["ts_us"])
    raw = (act.get("payload") or {}).get("start_us")
    try:
        start = int(raw) if raw is not None else end
    except (TypeError, ValueError):
        start = end
    return min(end, start)


def _applied_after_reload(evs: list[dict], act: dict, hi: int | None = None,
                          observe_us: int | None = None) -> dict | None:
    """Find first service.state event after *act* evidencing a new worker generation.

    If a bind-failure log exists just after the reload, it is not an application.
    """
    a_ts = int(act["ts_us"])
    start_ts = _reload_start_us(act)
    end = hi if hi is not None else a_ts + (observe_us or 0)
    if _bind_failed_logs(evs, start_ts - 1_000_000, min(end, a_ts + (observe_us or 10_000_000))):
        return None
    states = _sort([e for e in evs if e.get("kind") == "service.state" and e.get("service") == "lt-nginx"
                    and start_ts <= int(e["ts_us"]) <= end
                    and bool((e.get("payload") or {}).get("generation_changed"))
                    and bool((e.get("payload") or {}).get("workers_added"))])
    if states:
        return states[0]
    # fallback: a new nginx-owned port opened after a reload
    port_evs = _sort([e for e in evs if e.get("kind") == "port.state" and start_ts <= int(e["ts_us"]) <= end
                      and any(str(o.get("comm", "")).startswith("nginx") for o in (e.get("payload") or {}).get("opened", []))])
    return port_evs[0] if port_evs else None


# ---------------------------------------------------------------------------
# business incident candidate builders
# ---------------------------------------------------------------------------
def _candidate_listen(evs: list[dict], inc: dict, cfg: dict) -> dict | None:
    lo, hi = inc["_lo"], inc["_hi"]
    boot = inc["_boot"]
    opened = inc["_opened"]
    expected = _expected_port(cfg)
    changes = _sort([e for e in evs if e.get("kind") == "config.changed" and e.get("service") == inc["service"]
                     and _in_cause_window(e, boot, lo, opened) and bool((e.get("payload") or {}).get("semantic_diff", {}).get("listen_changed"))])
    if not changes:
        return None
    change = changes[-1]
    sem: dict = change["payload"]["semantic_diff"]
    after = sem.get("listen_after", [])
    if expected in after:
        return None  # expected port still configured; listen change cannot explain loss of expected port
    before = sem.get("listen_before", [])
    reasons = []
    reasons.append(_reason("service_match", 20, change, "配置变更属于受影响服务 lt-nginx（显式服务匹配）"))
    reasons.append(_reason("field_match", 25, change, f"listen 字段由 {before} 变为 {after}，固定入口端口 {expected} 被移除，与入口连接失败一致"))
    # activation: the reload itself must predate the first failure; the resulting
    # generation/port evidence may be observed later in the evidence horizon.
    for act in _reload_after(evs, int(change["ts_us"]), opened):
        gen = _applied_after_reload(evs, act, hi)
        if gen is not None:
            reasons.append(_reason("activation", 20, gen, f"重载后观察到新 Nginx 工作进程代际（workers_added={len((gen.get('payload') or {}).get('workers_added', []))}）"))
            break
    # independent: candidate port served expected body (and entry failed)
    cand_ok = _latest([e for e in _sort([e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, int(change["ts_us"]), hi)])
                       if (e.get("payload") or {}).get("target") == "candidate" and (e.get("payload") or {}).get("result") == "ok"])
    if cand_ok is not None:
        reasons.append(_reason("independent_evidence", 25, cand_ok, f"候选入口 {cfg['service']['candidate_port']} 返回 200 且正文匹配，入口 {expected} 同时失败"))
    # time proximity: change before first failure within recent_seconds
    recent = int(cfg["analysis"]["recent_seconds"]) * 1_000_000
    delta = inc["opened_us"] - int(change["ts_us"])
    if 0 <= delta <= recent:
        reasons.append(_reason("time_proximity", 10, change, f"配置变更早于首次失败 {delta / 1_000_000:.2f}s（同一启动周期，阈值 {recent // 1_000_000}s）"))
    counter = []
    bind_logs = _bind_failed_logs(evs, int(change["ts_us"]), hi)
    if bind_logs:
        counter.append({"rule_id": "reload_failed", "event_id": bind_logs[0]["event_id"], "reason": "同一窗口存在 bind 失败/重载失败日志，新配置可能未生效，需降低该假设"})
    if not any(r["rule_id"] == "activation" for r in reasons):
        missing_act = "未观察到重载后的新工作进程代际或端口迁移（activation 证据缺失）"
    else:
        missing_act = None
    missing = [missing_act] if missing_act else []
    summary = f"listen {before} → {after}；固定入口端口 {expected} 从监听集合移除，与入口不可用一致"
    runtime = any(r["rule_id"] in ("activation", "independent_evidence") for r in reasons)
    return _build_candidate("listen_port_changed", reasons, runtime, summary, counter, missing)


def _candidate_upstream(evs: list[dict], inc: dict, cfg: dict) -> dict | None:
    lo, hi = inc["_lo"], inc["_hi"]
    boot = inc["_boot"]
    opened = inc["_opened"]
    expected_up = _expected_backend(cfg)
    changes = _sort([e for e in evs if e.get("kind") == "config.changed" and e.get("service") == inc["service"]
                     and _in_cause_window(e, boot, lo, opened) and bool((e.get("payload") or {}).get("semantic_diff", {}).get("upstream_changed"))])
    if not changes:
        return None
    change = changes[-1]
    sem: dict = change["payload"]["semantic_diff"]
    before, after = sem.get("upstream_before", []), sem.get("upstream_after", [])
    if expected_up not in before or expected_up in after:
        return None
    reasons = [
        _reason("service_match", 20, change, "配置变更属于受影响服务 lt-nginx（显式服务匹配）"),
        _reason("field_match", 25, change, f"proxy_pass 上游由 {before} 变为 {after}，原后端 {expected_up} 被替换，与入口 502 症状一致"),
    ]
    for act in _reload_after(evs, int(change["ts_us"]), opened):
        gen = _applied_after_reload(evs, act, hi)
        if gen is not None:
            reasons.append(_reason("activation", 20, gen, "上游配置修改后重载生效，观察到新工作进程代际"))
            break
    logs = _sort([e for e in evs if e.get("kind") == "nginx.error" and _in_incident_window(e, boot, int(change["ts_us"]), hi)
                  and "upstream_connect_failed" in _tags(e)])
    if logs:
        log = logs[0]
        reasons.append(_reason("independent_evidence", 25, log, "Nginx 错误日志记录 upstream connect failed，且上游目标与新配置一致"))
    else:
        backend_ok = _latest([e for e in _sort([e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, int(change["ts_us"]), hi)])
                              if (e.get("payload") or {}).get("target") == "backend" and (e.get("payload") or {}).get("result") == "ok"])
        if backend_ok is not None:
            reasons.append(_reason("independent_evidence", 25, backend_ok, "原后端直连仍返回预期正文，说明后端存活、入口 502 与新上游配置一致"))
    recent = int(cfg["analysis"]["recent_seconds"]) * 1_000_000
    delta = inc["opened_us"] - int(change["ts_us"])
    if 0 <= delta <= recent:
        reasons.append(_reason("time_proximity", 10, change, f"上游修改早于首次失败 {delta / 1_000_000:.2f}s（同启动周期）"))
    counter = []
    failed_backend = [e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, int(change["ts_us"]), hi)
                      and (e.get("payload") or {}).get("target") == "backend" and (e.get("payload") or {}).get("result") != "ok"]
    if failed_backend:
        counter.append({"rule_id": "backend_unhealthy", "event_id": failed_backend[-1]["event_id"], "reason": "后端直连探测也失败，应同时考虑后端停止或后端自身故障"})
    missing = [] if any(r["rule_id"] == "activation" for r in reasons) else ["未观察到重载后的新工作进程代际（activation 证据缺失）"]
    runtime = any(r["rule_id"] in ("activation", "independent_evidence") for r in reasons)
    return _build_candidate("upstream_changed", reasons, runtime,
                            f"上游 {before} → {after}；入口代理失败，而后端原地址可正常直连", counter, missing)


def _candidate_backend_stopped(evs: list[dict], inc: dict, cfg: dict) -> dict | None:
    lo, hi = inc["_lo"], inc["_hi"]
    boot = inc["_boot"]
    opened = inc["_opened"]
    dep_id = cfg["service"]["backend_id"]
    states = _sort([e for e in evs if e.get("kind") == "service.state" and e.get("service") == dep_id
                    and _in_cause_window(e, boot, lo, opened)
                    and (e.get("payload") or {}).get("previous_active_state") in ("active", "reloading", "activating")
                    and (e.get("payload") or {}).get("active_state") in ("inactive", "failed", "deactivating")])
    if not states:
        return None
    stop_ev = states[-1]
    sp = stop_ev["payload"]
    backend_fails = [e for e in _sort([e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, int(stop_ev["ts_us"]), hi)])
                     if (e.get("payload") or {}).get("target") == "backend" and (e.get("payload") or {}).get("result") != "ok"]
    if not backend_fails:
        return None
    fail_ev = backend_fails[0]
    reasons = [
        _reason("service_match", 20, stop_ev, f"显式依赖表：lt-nginx 依赖后端 {dep_id}；变化主体是 {dep_id}"),
        _reason("field_match", 25, stop_ev, f"后端状态 {sp.get('previous_active_state')}→{sp.get('active_state')} 且直连探测 {fail_ev['payload'].get('result')}，与代理入口失败一致"),
    ]
    runtime = True
    reasons.append(_reason("activation", 20, stop_ev, f"观察到 {dep_id} 服务状态转换（{sp.get('previous_active_state')}→{sp.get('active_state')}）"))
    logs = _sort([e for e in evs if e.get("kind") == "nginx.error" and _in_incident_window(e, boot, int(stop_ev["ts_us"]), hi)
                  and "upstream_connect_failed" in _tags(e)])
    if logs:
        reasons.append(_reason("independent_evidence", 25, logs[0], "Nginx 错误日志同时记录 upstream connect failed，与后端停止相互印证"))
    else:
        reasons.append(_reason("independent_evidence", 25, fail_ev, "独立后端直连探测失败（代理与直连双路异常）"))
    recent = int(cfg["analysis"]["recent_seconds"]) * 1_000_000
    delta = inc["opened_us"] - int(stop_ev["ts_us"])
    if 0 <= delta <= recent:
        reasons.append(_reason("time_proximity", 10, stop_ev, f"后端状态变化早于首次失败 {delta / 1_000_000:.2f}s（同启动周期）"))
    counter = []
    config_changes = [e for e in evs if e.get("kind") == "config.changed" and _in_cause_window(e, boot, lo, opened)
                      and bool((e.get("payload") or {}).get("semantic_diff", {}).get("semantic_changed"))]
    if config_changes:
        counter.append({"rule_id": "config_change_present", "event_id": config_changes[-1]["event_id"], "reason": "窗口内还有语义性配置修改，需与配置假设并列比较"})
    return _build_candidate("backend_stopped", reasons, runtime,
                            f"后端 {dep_id} 由 {sp.get('previous_active_state')} 变为 {sp.get('active_state')}；直连与代理均失败，配置未涉及上游变更",
                            counter)


def _candidate_static_permission(evs: list[dict], inc: dict, cfg: dict) -> dict | None:
    lo, hi = inc["_lo"], inc["_hi"]
    boot = inc["_boot"]
    opened = inc["_opened"]
    static_path = cfg["paths"]["static_file"]
    changes = _sort([e for e in evs if e.get("kind") == "static.changed" and e.get("service") == inc["service"]
                     and _in_cause_window(e, boot, lo, opened)
                     and (e.get("payload") or {}).get("path") == static_path
                     and any(m in ((e.get("payload") or {}).get("metadata_changes") or []) for m in ("mode", "uid", "gid"))])
    if not changes:
        return None
    change = changes[-1]
    cp = change["payload"]
    fails = _sort([e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, int(change["ts_us"]), hi)
                   and (e.get("payload") or {}).get("target") == "static" and (e.get("payload") or {}).get("result") != "ok"])
    if not fails:
        return None
    fail_ev = fails[0]
    prev_mode = cp.get("previous_mode"); cur_mode = cp.get("mode")
    reasons = [
        _reason("service_match", 20, change, "静态测试路径属于 lt-nginx 服务（显式依赖）"),
        _reason("field_match", 25, change, f"静态文件元数据变化：mode {oct(prev_mode) if prev_mode is not None else '?'} → {oct(cur_mode) if cur_mode is not None else '?'} / uid {cp.get('previous_uid')} → {cp.get('uid')} / gid {cp.get('previous_gid')} → {cp.get('gid')}，与访问被拒绝一致"),
        _reason("activation", 20, fail_ev, "权限修改立即生效（无需重载）：静态页探测由正常变为 HTTP 错误/拒绝"),
    ]
    logs = _sort([e for e in evs if e.get("kind") == "nginx.error" and _in_incident_window(e, boot, int(change["ts_us"]) - 1_000_000, hi)
                  and "permission_denied" in _tags(e)])
    missing: list[str] = []
    entry_ok = None
    if logs:
        reasons.append(_reason("independent_evidence", 25, logs[0], "Nginx 错误日志出现 Permission denied，与权限修改一致"))
    else:
        entry_ok = _latest([e for e in _sort([e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, int(change["ts_us"]), hi)])
                            if (e.get("payload") or {}).get("target") == "entry" and (e.get("payload") or {}).get("result") == "ok"])
        if entry_ok is not None:
            reasons.append(_reason("independent_evidence", 25, entry_ok, "固定入口 /health 仍返回 200 且正文匹配，异常仅在静态资源（独立于 static 失败探针）"))
        else:
            missing.append("独立证据缺失：无 permission-denied 日志或健康入口反证")
    recent = int(cfg["analysis"]["recent_seconds"]) * 1_000_000
    delta = inc["opened_us"] - int(change["ts_us"])
    if 0 <= delta <= recent:
        reasons.append(_reason("time_proximity", 10, change, f"权限修改早于首次失败 {delta / 1_000_000:.2f}s（同启动周期）"))
    runtime = any(r["rule_id"] in ("activation", "independent_evidence") for r in reasons)
    return _build_candidate("static_permission_changed", reasons, runtime,
                            f"静态文件 mode {oct(prev_mode) if prev_mode is not None else '?'} → {oct(cur_mode) if cur_mode is not None else '?'}；无需重载即导致 403" + ("，入口 /health 仍正常" if entry_ok is not None or logs else ""),
                            missing=missing)


def _candidate_nginx_stopped(evs: list[dict], inc: dict, cfg: dict) -> dict | None:
    """Web server (lt-nginx) itself stopped: state active->inactive, expected port closed,
    business target fails while the backend direct probe remains healthy."""
    lo, hi = inc["_lo"], inc["_hi"]
    boot = inc["_boot"]
    opened = inc["_opened"]
    svc = cfg["service"]["id"]
    expected = _expected_port(cfg)
    states = _sort([e for e in evs if e.get("kind") == "service.state" and e.get("service") == svc
                    and _in_cause_window(e, boot, lo, opened)
                    and (e.get("payload") or {}).get("previous_active_state") in ("active", "reloading", "activating")
                    and (e.get("payload") or {}).get("active_state") in ("inactive", "failed", "deactivating")])
    if not states:
        return None
    stop_ev = states[-1]
    sp = stop_ev["payload"]
    stop_ts = int(stop_ev["ts_us"])
    closed_events = _sort([e for e in evs if e.get("kind") == "port.state" and _in_incident_window(e, boot, stop_ts, hi)])
    port_ev = None
    for e in closed_events:
        if any(int(x.get("port", -1)) == expected for x in ((e.get("payload") or {}).get("closed") or [])):
            port_ev = e
            break
    if port_ev is None:
        return None
    target = inc.get("target")
    fails = _sort([e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, stop_ts, hi)
                   and (e.get("payload") or {}).get("target") == target and (e.get("payload") or {}).get("result") != "ok"])
    if not fails:
        return None
    fail_ev = fails[0]
    backend_ok = _latest([e for e in _sort([e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, stop_ts, hi)])
                           if (e.get("payload") or {}).get("target") == "backend" and (e.get("payload") or {}).get("result") == "ok"])
    reasons = [
        _reason("service_match", 20, stop_ev, f"观察对象是受影响服务本身 {svc}（lt-nginx.service），非其依赖组件"),
        _reason("field_match", 25, port_ev, f"服务状态 {sp.get('previous_active_state')}→{sp.get('active_state')} 且固定入口端口 {expected} 从监听集合关闭（closed），与入口连接失败一致"),
        _reason("activation", 20, stop_ev, f"观察到 {svc} 服务状态转换 {sp.get('previous_active_state')}→{sp.get('active_state')}（旧 worker 退出）"),
    ]
    if backend_ok is not None:
        reasons.append(_reason("independent_evidence", 25, backend_ok, f"后端直连 {cfg['service']['backend_id']} 仍返回 200 且正文匹配，说明故障在 Web 服务本身而非上游/配置"))
    else:
        reasons.append(_reason("independent_evidence", 25, fail_ev, f"独立业务探针 {target} 失败，且同窗口出现服务 inactive/端口关闭"))
    recent = int(cfg["analysis"]["recent_seconds"]) * 1_000_000
    delta = inc["opened_us"] - stop_ts
    if 0 <= delta <= recent:
        reasons.append(_reason("time_proximity", 10, stop_ev, f"服务停止早于首次失败 {delta / 1_000_000:.2f}s（同启动周期，阈值 {recent // 1_000_000}s）"))
    counter = []
    config_changes = [e for e in evs if e.get("kind") == "config.changed" and _in_cause_window(e, boot, lo, opened)
                      and bool((e.get("payload") or {}).get("semantic_diff", {}).get("semantic_changed"))]
    if config_changes:
        counter.append({"rule_id": "config_change_present", "event_id": config_changes[-1]["event_id"], "reason": "窗口内还有语义性配置修改，需与配置假设并列比较"})
    backend_fails = [e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, stop_ts, hi)
                     and (e.get("payload") or {}).get("target") == "backend" and (e.get("payload") or {}).get("result") != "ok"]
    if backend_fails:
        counter.append({"rule_id": "backend_unhealthy", "event_id": backend_fails[-1]["event_id"], "reason": "后端直连探测也失败，可能同时存在后端故障，不宜只归因于 Web 服务停止"})
    return _build_candidate("nginx_stopped", reasons, True,
                            f"{svc} 服务由 {sp.get('previous_active_state')} 变为 {sp.get('active_state')}；固定入口端口 {expected} 已关闭、{target} 探测失败，后端直连仍正常（Web 服务本身停止）",
                            counter)


def _candidate_static_content(evs: list[dict], inc: dict, cfg: dict) -> dict | None:
    """Static page content changed (sha/state) without a reload; body mismatch or missing file."""
    if inc.get("target") != "static":
        return None
    lo, hi = inc["_lo"], inc["_hi"]
    boot = inc["_boot"]
    opened = inc["_opened"]
    static_path = cfg["paths"]["static_file"]
    changes = _sort([e for e in evs if e.get("kind") == "static.changed" and e.get("service") == inc["service"]
                     and _in_cause_window(e, boot, lo, opened)
                     and (e.get("payload") or {}).get("path") == static_path
                     and ((e.get("payload") or {}).get("content_changed") is True
                          or (e.get("payload") or {}).get("state") == "deleted")])
    if not changes:
        return None
    change = changes[-1]
    cp = change["payload"]
    change_ts = int(change["ts_us"])
    fails = _sort([e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, change_ts, hi)
                   and (e.get("payload") or {}).get("target") == "static" and (e.get("payload") or {}).get("result") != "ok"])
    if not fails:
        return None
    fail_ev = fails[0]
    fp = fail_ev["payload"]
    deleted = cp.get("state") == "deleted"
    prev_sha = cp.get("previous_sha256") or ""
    cur_sha = cp.get("sha256") or ""
    entry_ok = _latest([e for e in _sort([e for e in evs if e.get("kind") == "probe.result" and _in_incident_window(e, boot, change_ts, hi)])
                         if (e.get("payload") or {}).get("target") == "entry" and (e.get("payload") or {}).get("result") == "ok"])
    if deleted:
        field_reason = f"静态文件被删除（state {cp.get('previous_state')}→deleted），与静态页探测 {fp.get('result')} 一致"
        summary = f"静态文件被删除（{prev_sha[:12]}…）；无需重载即导致 static 404/失败，入口 /health 仍正常"
    else:
        field_reason = f"静态文件内容 SHA-256 由 {prev_sha[:12]}… 变为 {cur_sha[:12]}…（content_changed=true），与静态页探测 {fp.get('result')} 一致"
        summary = f"静态文件内容 {prev_sha[:12]}… → {cur_sha[:12]}…；无需重载即导致正文不匹配，入口 /health 仍正常"
    reasons = [
        _reason("service_match", 20, change, "静态测试路径属于 lt-nginx 服务（显式依赖）"),
        _reason("field_match", 25, change, field_reason),
        _reason("activation", 20, fail_ev, f"静态文件内容修改立即生效（无需重载）：静态页探测转为 {fp.get('result')}（status={fp.get('status_code')}）"),
    ]
    if entry_ok is not None:
        reasons.append(_reason("independent_evidence", 25, entry_ok, "同一窗口固定入口 /health 仍返回 200 且正文匹配，说明 Nginx 与上游存活，异常只落在静态资源"))
    missing: list[str] = [] if entry_ok is not None else ["独立证据缺失：无健康的固定入口反证"]
    recent = int(cfg["analysis"]["recent_seconds"]) * 1_000_000
    delta = inc["opened_us"] - change_ts
    if 0 <= delta <= recent:
        reasons.append(_reason("time_proximity", 10, change, f"静态文件内容变更早于首次失败 {delta / 1_000_000:.2f}s（同启动周期）"))
    counter = []
    meta = cp.get("metadata_changes") or []
    if any(m in meta for m in ("mode", "uid", "gid")):
        counter.append({"rule_id": "metadata_change_present", "event_id": change["event_id"], "reason": "同窗口静态文件元数据也发生变化，可能叠加权限因素，需与 static_permission_changed 并列比较"})
    runtime = any(r["rule_id"] in ("activation", "independent_evidence") for r in reasons)
    return _build_candidate("static_content_changed", reasons, runtime, summary, counter, missing)


def _candidate_unrelated_config(evs: list[dict], inc: dict, cfg: dict, specific_exists: bool) -> dict | None:
    if specific_exists:
        return None
    lo = inc["_lo"]
    boot = inc["_boot"]
    opened = inc["_opened"]
    changes = _sort([e for e in evs if e.get("kind") == "config.changed" and e.get("service") == inc["service"]
                     and _in_cause_window(e, boot, lo, opened)])
    if not changes:
        return None
    change = changes[-1]
    reasons = [_reason("service_match", 20, change, "配置变更对象属于受影响服务，但仅作弱关联候选")]
    recent = int(cfg["analysis"]["recent_seconds"]) * 1_000_000
    delta = inc["opened_us"] - int(change["ts_us"])
    if 0 <= delta <= recent:
        reasons.append(_reason("time_proximity", 10, change, f"配置变更早于首次失败 {delta / 1_000_000:.2f}s（仅时间接近，不构成字段/运行证据）"))
    counter = [{"rule_id": "non_semantic_change", "event_id": change["event_id"],
                "reason": "listen/upstream 语义字段未变化（或未改运行相关字段），无运行证据支持其为故障原因；仅时间接近"}]
    return _build_candidate("config_changed_unrelated", reasons, False,
                            "最近配置改动仅涉及注释/非语义字段，未改变 listen/upstream，不能解释服务异常", counter,
                            ["缺少字段一致性与运行证据"])


# ---------------------------------------------------------------------------
# business incident detection
# ---------------------------------------------------------------------------
def _detect_business_from_probes(evs: list[dict], cfg: dict) -> dict[str, dict]:
    inc_cfg = cfg["analysis"]
    fail_count = int(inc_cfg["fail_count"])
    recover_count = int(inc_cfg["recover_count"])
    incidents: dict[str, dict] = {}
    for target, kind in BUSINESS_TARGETS.items():
        probes = _sort([e for e in evs if e.get("kind") == "probe.result" and (e.get("payload") or {}).get("target") == target])
        streak = 0
        ok_streak = 0
        first_fail: int | None = None
        active_id: str | None = None
        for ev in probes:
            p = ev.get("payload") or {}
            if p.get("result") == "skipped":
                continue
            ok = p.get("result") == "ok"
            ts = int(ev["ts_us"])
            if not ok:
                ok_streak = 0
                if active_id is None:
                    streak += 1
                    if streak == 1:
                        first_fail = ts
                    if streak >= fail_count and first_fail is not None:
                        iid = f"inc-{target}-{first_fail}"
                        incidents[iid] = {
                            "incident_id": iid, "service": "lt-nginx", "domain": "business", "target": target,
                            "kind": kind, "title": BUSINESS_TARGET_LABEL[target] + " 连续不可用",
                            "opened_us": first_fail, "detected_us": ts, "resolved_us": None, "status": "open",
                            "rule_version": inc_cfg.get("rule_version", RULES_VERSION_FALLBACK),
                            "boot": ev["boot_id"], "missing_sources": [],
                        }
                        active_id = iid
                else:
                    incidents[active_id]["last_failure_us"] = ts
            else:
                streak = 0
                first_fail = None
                if active_id is not None:
                    ok_streak += 1
                    if ok_streak >= recover_count:
                        incidents[active_id]["resolved_us"] = ts
                        incidents[active_id]["status"] = "resolved"
                        active_id = None
                        ok_streak = 0
                else:
                    ok_streak = 0
    return incidents


def _missing_sources_for(evs: list[dict], boot: str, lo: int, hi: int, has_change_evidence: bool,
                         has_config_change: bool) -> list[str]:
    missing: list[str] = []
    win = [e for e in evs if e["boot_id"] == boot and lo <= int(e["ts_us"]) <= hi]
    # A static-only change never triggers a bind(), so eBPF is not an expected source for it.
    # Audit identity is still expected for both config and static writes.
    if has_change_evidence:
        if not [e for e in win if e.get("source") == "audit"]:
            missing.append("audit")
        if has_config_change and not [e for e in win if e.get("source") == "bpf"]:
            missing.append("bpf")
    return missing


def _business_evidence_horizon(inc: dict, evs: list[dict], boot: str, cfg: dict) -> int:
    """Latest evidence timestamp allowed for a business incident.

    While an incident is open the horizon advances to the newest event of its boot,
    so delayed logs / state / probes can revise candidates.  After resolution it
    is capped at resolved_us + late_event_seconds to absorb late-arriving evidence
    without consuming unrelated future history."""
    detected_us = int(inc["detected_us"])
    latest_us = max((int(e["ts_us"]) for e in evs if e["boot_id"] == boot), default=detected_us)
    grace = int(cfg["analysis"].get("late_event_seconds", 0)) * 1_000_000
    resolved_us = inc.get("resolved_us")
    if inc.get("status") == "resolved" and resolved_us is not None:
        return max(detected_us, min(latest_us, int(resolved_us) + grace))
    return max(detected_us, latest_us)


def _evaluate_business_incident(inc: dict, evs: list[dict], cfg: dict) -> dict:
    """Populate candidates, evidence, summary for one incident."""
    opened = int(inc["opened_us"])
    lo = opened - int(cfg["analysis"]["window_seconds"]) * 1_000_000
    boot = inc["boot"]
    hi = _business_evidence_horizon(inc, evs, boot, cfg)
    inc["_lo"], inc["_hi"], inc["_boot"], inc["_opened"] = lo, hi, boot, opened
    cands: list[dict] = []
    c = _candidate_listen(evs, inc, cfg)
    if c: cands.append(c)
    c = _candidate_upstream(evs, inc, cfg)
    if c: cands.append(c)
    c = _candidate_nginx_stopped(evs, inc, cfg)
    if c: cands.append(c)
    c = _candidate_backend_stopped(evs, inc, cfg)
    if c: cands.append(c)
    c = _candidate_static_permission(evs, inc, cfg)
    if c: cands.append(c)
    c = _candidate_static_content(evs, inc, cfg)
    if c: cands.append(c)
    has_specific_config = any(c["candidate"] in ("listen_port_changed", "upstream_changed", "static_permission_changed", "static_content_changed") for c in cands)
    c = _candidate_unrelated_config(evs, inc, cfg, has_specific_config)
    if c: cands.append(c)
    cands = _classify_rank(cands)
    causal_changes = [e for e in evs if e.get("kind") in ("config.changed", "static.changed")
                      and _in_cause_window(e, boot, lo, opened)]
    has_change_evidence = bool(causal_changes)
    has_config_change = any(e.get("kind") == "config.changed" for e in causal_changes)
    missing_sources = _missing_sources_for(evs, boot, lo, hi, has_change_evidence, has_config_change)
    for cand in cands:
        me = list(cand.get("missing_evidence") or [])
        if missing_sources:
            me.append("未采集来源：" + ", ".join(missing_sources))
        cand["missing_evidence"] = sorted(set(me), key=me.index)
    top = cands[0] if cands else None
    inc["candidates"] = cands
    inc["evidence"] = []
    for cand in cands:
        for r in cand.get("reasons", []):
            inc["evidence"].append({"candidate": cand["candidate"], **r})
    inc["missing_sources"] = missing_sources
    inc["summary"] = {
        "top_candidate": top["candidate"] if top else None,
        "top_score": top["score"] if top else 0,
        "classification": top["classification"] if top else "insufficient",
        "candidate_count": len(cands),
        "top_tied": _top_tie_info(cands)[0],
        "top_candidates": _top_tie_info(cands)[1],
        "missing_sources": missing_sources,
        "first_failure_us": inc["opened_us"],
        "detected_us": inc["detected_us"],
        "detection_delay_ms": round((inc["detected_us"] - inc["opened_us"]) / 1000.0, 3),
        "target_label": BUSINESS_TARGET_LABEL.get(inc["target"], inc["target"]),
    }
    return inc


# ---------------------------------------------------------------------------
# publish (deployment) incident detection
# ---------------------------------------------------------------------------
def _reload_outcome(act: dict, evs: list[dict], cfg: dict) -> tuple[str, dict | None, list[dict]]:
    """Return (outcome, evidence_event, bind_logs). outcome in applied/failed_bind/failed_command/unknown."""
    a_ts = int(act["ts_us"])
    start_ts = _reload_start_us(act)
    p = act.get("payload") or {}
    if not p.get("ok", p.get("rc") == 0):
        return "failed_command", act, []
    obs = int(cfg["analysis"]["publish_observe_seconds"]) * 1_000_000
    end = a_ts + obs
    binds = _bind_failed_logs(evs, start_ts - 1_000_000, end)
    if binds:
        return "failed_bind", binds[0], binds
    gens = _sort([e for e in evs if e.get("kind") == "service.state" and e.get("service") == "lt-nginx"
                  and start_ts <= int(e["ts_us"]) <= end
                  and bool((e.get("payload") or {}).get("generation_changed"))
                  and bool((e.get("payload") or {}).get("workers_added"))])
    if gens:
        return "applied", gens[0], []
    ports = _sort([e for e in evs if e.get("kind") == "port.state" and start_ts <= int(e["ts_us"]) <= end
                   and any(str(o.get("comm", "")).startswith("nginx") for o in (e.get("payload") or {}).get("opened", []))])
    if ports:
        return "applied", ports[0], []
    return "unknown", None, []


def _evaluate_publish(evs: list[dict], cfg: dict) -> dict[str, dict]:
    """Scan actions in chronological order, opening/resolving publish incidents."""
    service = "lt-nginx"
    actions = _sort([e for e in evs if e.get("kind") in ("action.check", "action.reload")])
    out: dict[str, dict] = {}
    active: list[str] = []

    def make_check_inc(val: dict, act: dict) -> dict:
        p = act.get("payload") or {}
        iid = "pub-check-" + act["event_id"]
        excerpt = (p.get("stderr_tail") or p.get("stdout_tail") or "").strip()
        reasons = [_reason("check_failed", 70, act, f"配置检查命令返回非零 rc={p.get('rc')}，校验失败被拦截")]
        if excerpt:
            reasons.append(_reason("error_excerpt", 30, act, "错误输出: " + excerpt[:280]))
        cand = _build_candidate("invalid_configuration", reasons, True,
                                "配置校验失败，未发布；旧运行实例保持健康", [], ["未观察重载（按保护策略未执行）"])
        inc = {
            "incident_id": iid, "service": service, "domain": "publish", "target": "deploy",
            "kind": "config_check_failed", "title": "发布被拦截：配置校验失败",
            "opened_us": int(act["ts_us"]), "detected_us": int(act["ts_us"]), "resolved_us": None,
            "status": "open", "rule_version": cfg["analysis"].get("rule_version", RULES_VERSION_FALLBACK),
            "boot": act["boot_id"], "candidates": _classify_rank([cand]), "missing_sources": [],
        }
        inc["evidence"] = [{"candidate": c["candidate"], **r} for c in inc["candidates"] for r in c["reasons"]]
        inc["summary"] = {"top_candidate": inc["candidates"][0]["candidate"], "top_score": inc["candidates"][0]["score"],
                          "classification": inc["candidates"][0]["classification"], "candidate_count": 1,
                          "top_tied": False, "top_candidates": [inc["candidates"][0]["candidate"]],
                          "missing_sources": [], "first_failure_us": inc["opened_us"], "detected_us": inc["detected_us"],
                          "detection_delay_ms": 0.0, "target_label": "配置发布"}
        return inc

    def make_reload_inc(val: str, act: dict, ev: dict | None, binds: list[dict]) -> dict:
        p = act.get("payload") or {}
        iid = "pub-reload-" + act["event_id"]
        a_ts = int(act["ts_us"])
        observe = int(cfg["analysis"]["publish_observe_seconds"]) * 1_000_000
        reasons = [_reason("reload_requested", 20, act, "检测到重载请求（systemctl reload / HUP），信号已发送")]
        counter: list[dict] = []
        missing: list[str] = []
        if val == "failed_bind":
            log = ev or (binds[0] if binds else act)
            tags = _tags(log)
            tagtxt = "bind失败/Address already in use" if ("address_in_use" in tags or "bind_failed" in tags) else "配置应用错误"
            reasons.append(_reason("bind_failed", 50, log, f"Nginx 错误日志出现 {tagtxt}（{log['payload'].get('message', '')[:180]}）"))
            # old entry still healthy after reload attempt?
            ok_probes = _sort([e for e in evs if e.get("kind") == "probe.result"
                               and (e.get("payload") or {}).get("target") == "entry"
                               and a_ts <= int(e["ts_us"]) <= a_ts + observe + 5_000_000
                               and (e.get("payload") or {}).get("result") == "ok"])
            ok_probe = ok_probes[0] if ok_probes else None
            if ok_probe is not None:
                reasons.append(_reason("old_service_alive", 30, ok_probe, "重载失败后固定入口仍连续返回预期正文，旧配置/旧工作进程仍在服务"))
            else:
                missing.append("未观察到重载失败后旧入口仍健康的独立探测")
            cname, summary = "bind_conflict", "端口绑定失败（EADDRINUSE）：新配置未生效，旧配置继续服务，属发布失败"
        elif val == "failed_command":
            reasons.append(_reason("reload_command_failed", 50, act, f"重载命令失败 rc={p.get('rc')}"))
            cname, summary = "reload_command_failed", "重载命令执行失败，无法确认新配置生效"
        else:
            reasons.append(_reason("config_apply_error", 50, ev or act, "重载后出现错误日志，新配置未成功应用"))
            cname, summary = "config_apply_failed", "重载应用失败，错误日志显示配置未成功装入"
        cand = _build_candidate(cname, reasons, True, summary, counter, missing)
        inc = {
            "incident_id": iid, "service": service, "domain": "publish", "target": "deploy",
            "kind": "publish_failed" if val != "failed_command" else "reload_command_failed",
            "title": "重载失败：" + ("端口绑定冲突，旧配置仍运行" if val == "failed_bind" else "命令/配置应用失败"),
            "opened_us": a_ts, "detected_us": max(a_ts, int((ev or act)["ts_us"])), "resolved_us": None,
            "status": "open", "rule_version": cfg["analysis"].get("rule_version", RULES_VERSION_FALLBACK),
            "boot": act["boot_id"], "candidates": _classify_rank([cand]), "missing_sources": [],
        }
        inc["evidence"] = [{"candidate": c["candidate"], **r} for c in inc["candidates"] for r in c["reasons"]]
        inc["summary"] = {"top_candidate": inc["candidates"][0]["candidate"], "top_score": inc["candidates"][0]["score"],
                          "classification": inc["candidates"][0]["classification"], "candidate_count": 1,
                          "top_tied": False, "top_candidates": [inc["candidates"][0]["candidate"]],
                          "missing_sources": [], "first_failure_us": inc["opened_us"], "detected_us": inc["detected_us"],
                          "detection_delay_ms": round((inc["detected_us"] - inc["opened_us"]) / 1000.0, 3),
                          "target_label": "配置发布"}
        return inc

    for act in actions:
        p = act.get("payload") or {}
        if act.get("kind") == "action.check":
            if p.get("ok", p.get("rc") == 0):
                # a successful check resolves prior check-failed incidents
                for iid in list(active):
                    if out[iid]["kind"] == "config_check_failed":
                        out[iid]["resolved_us"] = int(act["ts_us"]); out[iid]["status"] = "resolved"; active.remove(iid)
            else:
                if p.get("service", service) != service:
                    continue
                inc = make_check_inc(p, act); out[inc["incident_id"]] = inc; active.append(inc["incident_id"])
        elif act.get("kind") == "action.reload":
            if p.get("service", service) != service:
                continue
            val, ev, binds = _reload_outcome(act, evs, cfg)
            if val == "applied":
                for iid in list(active):
                    out[iid]["resolved_us"] = int(ev["ts_us"]) if ev else int(act["ts_us"])
                    out[iid]["status"] = "resolved"; active.remove(iid)
            elif val in ("failed_bind", "failed_command"):
                inc = make_reload_inc(val, act, ev, binds); out[inc["incident_id"]] = inc; active.append(inc["incident_id"])
            # unknown: pending, no incident yet
    # attach missing sources to publish incidents where configured bpf/audit absent in window
    for iid, inc in out.items():
        lo = inc["opened_us"] - int(cfg["analysis"]["window_seconds"]) * 1_000_000
        # publish evidence can arrive asynchronously (e.g. BPF exit event after the reload action);
        # consider missing sources across the observation period so late-arriving kernel evidence is not called missing.
        obs = int(cfg["analysis"]["publish_observe_seconds"]) * 1_000_000
        hi = max(inc.get("detected_us") or inc["opened_us"], inc["opened_us"] + obs)
        win = [e for e in evs if e["boot_id"] == inc["boot"] and lo <= int(e["ts_us"]) <= hi]
        ms = []
        if not any(e.get("source") == "bpf" for e in win):
            ms.append("bpf")
        inc["missing_sources"] = ms
        inc["summary"]["missing_sources"] = ms
        for c in inc["candidates"]:
            for me in c.get("missing_evidence", []):
                if me not in inc["summary"].get("missing_evidence", []):
                    inc["summary"].setdefault("missing_evidence", []).append(me)
        # also attach into candidate missing list
        for c in inc["candidates"]:
            if ms:
                c["missing_evidence"] = sorted(set(list(c.get("missing_evidence") or []) + ["未采集来源：" + ", ".join(ms)]))
    return out


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def analyze(events: list[dict], cfg: dict, boot: str | None = None) -> list[dict]:
    """Analyze events deterministically. Returns all incidents sorted by opened_us.

    If *boot* is given, only that boot's events are analyzed.  Otherwise each
    boot is analyzed independently and the results are combined; incident
    lifecycles must never span a host reboot (offline replay).
    """
    if boot is None:
        boots = sorted({e["boot_id"] for e in events})
        if len(boots) > 1:
            combined: list[dict] = []
            for value in boots:
                combined.extend(analyze([e for e in events if e["boot_id"] == value], cfg, boot=value))
            return sorted(combined, key=lambda x: (int(x["opened_us"]), x["incident_id"]))
    if boot is not None:
        events = [e for e in events if e["boot_id"] == boot]
    evs = _sort(events)
    business_raw = _detect_business_from_probes(evs, cfg)
    business: dict[str, dict] = {}
    for iid, inc in business_raw.items():
        business[iid] = _evaluate_business_incident(inc, evs, cfg)
    publish = _evaluate_publish(evs, cfg)
    all_inc = list(business.values()) + list(publish.values())
    for inc in all_inc:
        # drop internal helper keys
        for k in ("_lo", "_hi", "_boot", "boot"):
            inc.pop(k, None)
        inc["rule_version"] = cfg["analysis"].get("rule_version", RULES_VERSION_FALLBACK)
    return sorted(all_inc, key=lambda x: (int(x["opened_us"]), x["incident_id"]))


def incident_fingerprint(inc: dict) -> str:
    """Stable fingerprint of the analysis result for revision detection."""
    payload = {
        "service": inc.get("service"), "domain": inc.get("domain"), "target": inc.get("target"), "kind": inc.get("kind"),
        "status": inc.get("status"), "opened_us": inc.get("opened_us"), "detected_us": inc.get("detected_us"),
        "resolved_us": inc.get("resolved_us"),
        "candidates": [
            {k: c.get(k) for k in ("candidate", "rank", "score", "classification", "runtime_evidence", "summary",
                                   "counter_evidence", "missing_evidence")}
            for c in inc.get("candidates", [])
        ],
        "evidence": sorted([(e["candidate"], e["rule_id"], e["event_id"], e["points"], e["reason"]) for e in inc.get("evidence", [])]),
        "missing_sources": inc.get("missing_sources", []),
    }
    return hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()


def persist_analysis(store, incidents: list[dict], cfg: dict) -> None:
    """Persist analysis results, creating a new revision only when evidence changes.

    Existing revisions are retained (first conclusion is never overwritten).
    """
    for inc in incidents:
        existing = store.get_incident(inc["incident_id"])
        fp = incident_fingerprint(inc)
        inc2 = dict(inc)
        inc2["summary"] = dict(inc.get("summary") or {})
        inc2["summary"]["fingerprint"] = fp
        if existing is None:
            rev = 1
            with store.conn:
                store.insert_incident_revision(inc2, inc["candidates"], inc["evidence"], rev)
        else:
            prev_fp = (existing.get("summary") or {}).get("fingerprint")
            if prev_fp == fp:
                continue
            rev = int(existing["revision"]) + 1
            with store.conn:
                store.insert_incident_revision(inc2, inc["candidates"], inc["evidence"], rev)


def _json_dumps(obj: object) -> str:
    from .timeutil import json_dumps
    return json_dumps(obj)
