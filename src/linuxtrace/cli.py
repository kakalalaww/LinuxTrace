"""Command line interface for LinuxTrace (stdlib only)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

from . import __version__
from .config import DEFAULT_CONFIG_PATH, ConfigError, load_config
from .storage import Store
from .timeutil import iso_utc, local_time, now_us


def _cfg(args):
    path = getattr(args, "config", None) or os.environ.get("LINUXTRACE_CONFIG") or DEFAULT_CONFIG_PATH
    try:
        return load_config(path)
    except (ConfigError, OSError) as exc:
        print(f"[配置错误] {exc}", file=sys.stderr)
        raise SystemExit(2)


def _open_store(cfg, readonly=True) -> Store:
    try:
        return Store(cfg["paths"]["db_path"], readonly=readonly)
    except Exception as exc:
        if readonly:
            try:
                return Store(cfg["paths"]["db_path"], readonly=False)
            except Exception:
                pass
        print(f"[数据库不可用] {exc}", file=sys.stderr)
        raise SystemExit(2)


def _short_sha(s):
    return (s or "")[:12]


def event_summary(ev: dict) -> str:
    p = ev.get("payload") or {}
    k = ev.get("kind", "")
    if k == "probe.result":
        return f"target={p.get('target')} result={p.get('result')} status={p.get('status_code')} body_match={p.get('body_match')} elapsed={p.get('elapsed_ms')}ms"
    if k in ("snapshot.baseline", "config.changed", "static.changed"):
        sem = p.get("semantic_diff") or {}
        bits = []
        if p.get("previous_id"): bits.append(f"{p.get('previous_id')}→{p.get('snapshot_id')}")
        else: bits.append(f"baseline {p.get('snapshot_id')}")
        if sem.get("listen_changed"): bits.append(f"listen {sem.get('listen_before')}→{sem.get('listen_after')}")
        if sem.get("upstream_changed"): bits.append(f"upstream {sem.get('upstream_before')}→{sem.get('upstream_after')}")
        if p.get("metadata_changes"): bits.append("meta=" + ",".join(p.get("metadata_changes") or []))
        if p.get("gap"): bits.append("GAP")
        return " ".join(bits)
    if k == "service.state":
        return f"{p.get('service')}: {p.get('previous_active_state') or '(initial)'}→{p.get('active_state')} workers={p.get('worker_count')} gen_changed={p.get('generation_changed')} added={len(p.get('workers_added') or [])}"
    if k == "port.state":
        return f"open={[f"{x['port']}/{x.get('comm')}#{x.get('pid')}" for x in p.get('opened') or []]} closed={[f"{x['port']}/{x.get('comm')}#{x.get('pid')}" for x in p.get('closed') or []]}"
    if k == "nginx.error":
        return f"[{p.get('level')}] {p.get('message','')[:160]} tags={p.get('tags')}"
    if k == "audit.file_write":
        paths = ",".join(x.get("name", "") for x in p.get("paths") or [])
        return f"auid={p.get('auid')} euid={p.get('euid')} exe={p.get('exe')} syscall={p.get('syscall_name')} paths={paths}"
    if k.startswith("action."):
        return f"{p.get('kind')} rc={p.get('rc')} ok={p.get('ok')} cmd={' '.join(p.get('command') or [])}"
    if k == "journal.entry":
        return f"{p.get('unit')} [{p.get('priority')}] {p.get('message','')[:160]}"
    if k == "collector.gap":
        return f"gap {p.get('gap_ms')}ms ({p.get('gap_from_us')}→{p.get('gap_to_us')})"
    if k == "bpf.bind":
        return f"bind pid={p.get('pid')} tid={p.get('tid')} comm={p.get('comm')} addr={p.get('addr')}:{p.get('port')} ret={p.get('ret')} success={p.get('success')}"
    return str(p)[:200]


def cmd_status(args) -> int:
    cfg = _cfg(args)
    store = _open_store(cfg, readonly=True)
    try:
        from .correlation.service import analyze_live
        from .overview import derive_overview
        from .timeutil import boot_id
        boot = boot_id()
        incs = analyze_live(store, cfg, boot=boot)
        ov = derive_overview(store, cfg, incidents=incs)
    finally:
        store.close()
    if args.json:
        print(json.dumps(ov, ensure_ascii=False, indent=2)); return 0
    tz = cfg["display"]["timezone"]
    print("LinuxTrace 状态")
    print(f"  版本: {__version__}  模式: {cfg['mode']}  规则: {cfg['analysis']['rule_version']}  （时间显示时区 {tz}）")
    print(f"  业务入口 entry : {ov['probes']['entry'] and ov['probes']['entry']['result']}  ")
    for t in ("entry", "static", "backend", "candidate"):
        p = ov["probes"].get(t)
        if p:
            print(f"    {t:9s} {p['result']:14s} HTTP {p['status_code']}  {p['elapsed_ms']}ms  {local_time(p['ts_us'], tz)}  {p['error_kind'] or ''}")
        else:
            print(f"    {t:9s} (无探测)")
    disk = ov["disk"]; run = ov["running"]
    print(f"  磁盘配置: {disk['snapshot_id'] if disk else '(无)'} sha={_short_sha(disk['sha256']) if disk else '-'} state={disk['state'] if disk else '-'}")
    print(f"  运行版本: {run.get('snapshot_id') or '(未确认)'} sha={_short_sha(run.get('sha256'))} 来源={run.get('source')}")
    print(f"  配置状态: {ov['config_state']}  {ov['config_state_label']}")
    lr = ov.get("last_reload")
    if lr: print(f"  最近重载: {lr['action_id']} outcome={lr['outcome']} {local_time(lr['ts_us'], tz)}")
    col = ov["collector"]
    hb = col["heartbeat"]
    print(f"  采集器: {'存活' if hb['present'] and not hb['stale'] else '异常/停止'} pid={hb['pid']} age={hb['age_ms']}ms cycles={hb['cycles']} gaps={col['gaps']['count']}")
    print(f"  故障: {ov['incidents']['open_total']} 未关闭（业务 {ov['incidents']['open_business']} / 发布 {ov['incidents']['open_publish']}）  事件={ov['counts']['events']} 快照={ov['counts']['snapshots']} 故障总数={ov['counts']['incidents']}")
    for inc in ov["incidents"]["open"]:
        print(f"    [{inc['domain']}] {inc['incident_id']} {inc['title']} top={inc['summary'].get('top_candidate')} score={inc['summary'].get('top_score')}")
    return 0


def cmd_events(args) -> int:
    cfg = _cfg(args); store = _open_store(cfg, readonly=True)
    try:
        evs = store.fetch_events(service=args.service, source=args.source, kind=args.kind, limit=args.limit, ascending=False)
    finally:
        store.close()
    evs = list(reversed(evs))
    if args.json:
        print(json.dumps(evs, ensure_ascii=False, indent=2)); return 0
    tz = cfg["display"]["timezone"]
    for e in evs:
        print(f"{local_time(e['ts_us'], tz)}  {e['source']:12s} {e['kind']:20s} {event_summary(e)}")
    return 0


def _print_incident(inc: dict, evs: list[dict], tz: str) -> None:
    print(f"故障 {inc['incident_id']}")
    print(f"  domain={inc['domain']} kind={inc['kind']} status={inc['status']} service={inc['service']} target={inc['target']}")
    print(f"  opened={iso_utc(inc['opened_us'])} ({local_time(inc['opened_us'], tz)}) detected={iso_utc(inc.get('detected_us'))} resolved={iso_utc(inc.get('resolved_us'))}")
    print(f"  summary: {inc['summary'].get('top_candidate')} score={inc['summary'].get('top_score')} class={inc['summary'].get('classification')}")
    evmap = {e['event_id']: e for e in evs}
    for c in inc.get("candidates", []) or []:
        print(f"  ── #{c['rank']} {c['candidate']} score={c['score']}/{c['max_score']} {c['classification']} runtime_evidence={c['runtime_evidence']}")
        print(f"     {c['summary']}")
        for r in c.get("reasons", []) or []:
            ev = evmap.get(r["event_id"])
            evkind = r.get('event_kind') or (ev['kind'] if ev else '?')
            points = r.get('points', r.get('weight'))
            print(f"     +{points} [{r['rule_id']}] {r['reason']}  (event={r['event_id']} {evkind})")
        for ce in c.get("counter_evidence", []) or []:
            print(f"     -反证 [{ce.get('rule_id')}] {ce.get('reason')}")
        for me in c.get("missing_evidence", []) or []:
            print(f"     ?缺失 {me}")
    print(f"  missing_sources={inc.get('missing_sources')}")


def cmd_incidents(args) -> int:
    cfg = _cfg(args); store = _open_store(cfg, readonly=True)
    try:
        if args.incident_id:
            inc = store.get_incident(args.incident_id)
            if not inc:
                print("未找到故障", file=sys.stderr); return 2
            cands = store.get_incident_candidates(inc["incident_id"])
            rows = store.get_incident_evidence(inc["incident_id"])
            reasons_by_c: dict[str, list[dict]] = {}
            for r in rows:
                r["points"] = r.get("points", r.get("weight"))
                r["ts_us"] = r.get("ts_us", r.get("event_ts_us"))
                reasons_by_c.setdefault(r["candidate"], []).append(r)
            for c in cands:
                c["reasons"] = reasons_by_c.get(c["candidate"], [])
            inc["candidates"] = cands
            inc["summary"] = inc.get("summary") or {}
            inc["missing_sources"] = inc["summary"].get("missing_sources", [])
            if args.json:
                print(json.dumps(inc, ensure_ascii=False, indent=2)); return 0
            _print_incident(inc, [], cfg["display"]["timezone"])
            return 0
        incs = store.list_incidents(status=args.status, domain=args.domain)
    finally:
        store.close()
    if args.json:
        print(json.dumps(incs, ensure_ascii=False, indent=2)); return 0
    if not incs:
        print("（无故障）"); return 0
    tz = cfg["display"]["timezone"]
    for i in incs:
        s = i.get("summary") or {}
        print(f"{i['incident_id']}  [{i['domain']}] {i['status']:8s} {i['kind']:20s} opened={local_time(i['opened_us'], tz)} top={s.get('top_candidate')} score={s.get('top_score')} class={s.get('classification')}  {i.get('title','')}")
    return 0


def cmd_replay(args) -> int:
    cfg = _cfg(args)
    from .replay import load_events_jsonl, replay_events
    try:
        events = load_events_jsonl(args.input)
    except (OSError, ValueError) as exc:
        print(f"[回放读取失败] {exc}", file=sys.stderr); return 2
    res = replay_events(events, cfg)
    if args.json:
        print(json.dumps({k: v for k, v in res.items() if k != "incidents_full"}, ensure_ascii=False, indent=2)); return 0
    print(f"回放: {args.input}  事件={res['event_count']}  故障={res['incident_count']}  rule_version={res['rule_version']}")
    for inc in res["incidents"]:
        top = f"{inc['top_candidate']} ({inc['top_score']}, {inc['classification']})" if inc.get("top_candidate") else "(无候选)"
        print(f"  {inc['incident_id']} [{inc['domain']}] {inc['status']} opened={iso_utc(inc['opened_us'])} top={top} missing={inc.get('missing_sources')}")
        for c in inc["candidates"]:
            print(f"     #{c['rank']} {c['candidate']} score={c['score']} {c['classification']}  {c['summary']}")
            for ce in c["counter_evidence"]:
                print(f"       反证: {ce.get('reason')}")
        if inc.get("missing_sources"):
            print(f"     缺失来源: {inc['missing_sources']}")
    return 0


def cmd_restore(args) -> int:
    cfg = _cfg(args)
    from .restore import RestoreError, restore
    store = _open_store(cfg, readonly=False)
    try:
        res = restore(store, cfg, args.snapshot, dry_run=args.dry_run, confirm=args.confirm,
                      expected_current_sha=args.expected_current_sha, actor=args.actor or "")
    except RestoreError as exc:
        if args.json:
            print(json.dumps({"ok": False, "stage": "error", "code": exc.code, "message": exc.message, "details": exc.details}, ensure_ascii=False, indent=2))
        else:
            print(f"[恢复拒绝] {exc.code}: {exc.message}", file=sys.stderr)
        return 3
    finally:
        store.close()
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str)); return 0 if res.get("ok") else 1
    if res["stage"] == "preview":
        p = res["plan"]
        print(f"恢复预览（未修改任何文件）: snapshot={p['snapshot_id']} role={p.get('role')} → {p['target_path']}")
        print(f"  目标 sha={p['target_sha256']} mode={oct(p['target_mode']) if p['target_mode'] is not None else None} uid={p['target_uid']} gid={p['target_gid']}")
        print(f"  当前 state={p['current_state']} sha={p['current_sha256']} mode={oct(p['current_mode']) if p['current_mode'] is not None else None} latest_snapshot={p['latest_snapshot_id']}")
        print(f"  unchanged={p['unchanged']}")
        print("  --- diff (current → target) ---")
        for line in p["diff"]:
            print("  " + line)
        print("使用 --confirm 才会真正写入；config 角色会重载并验证新 worker 代际，static 角色仅原子替换并校验 sha/mode/uid/gid（无需重载）。")
        return 0
    print(f"恢复结果: stage={res['stage']} ok={res['ok']} action_id={res.get('action_id')} event_id={res.get('event_id')}")
    details = res.get("details") or {}
    for key in ("target_snapshot_id", "target_sha256", "candidate_check", "reload_rc", "reload_action_id",
                "applied_verified", "new_generation", "result", "backup"):
        if key in details:
            print(f"  {key}: {details[key]}")
    if not res.get("ok"):
        print("恢复未生效/被拦截；详情见 action.restore 事件与 /var/lib/linuxtrace/restore-backups。", file=sys.stderr)
    return 0 if res.get("ok") else 1


def cmd_action(args) -> int:
    cfg = _cfg(args)
    if os.geteuid() != 0:
        print("[权限] check/reload 需要 root（sudo）；请用 sudo 运行。", file=sys.stderr); return 2
    store = _open_store(cfg, readonly=False)
    from .actions import check_nginx, reload_nginx
    try:
        if args.kind == "check":
            res = check_nginx(store, cfg, actor=args.actor or "")
        elif args.kind == "reload":
            res = reload_nginx(store, cfg, actor=args.actor or "")
        else:
            print("unknown action", file=sys.stderr); return 2
    finally:
        store.close()
    p = res["event"]["payload"]
    print(f"action {p['kind']} rc={p['rc']} ok={p['ok']} action_id={p['action_id']} event_id={res['event_id']} duration={p['duration_ms']}ms")
    if p.get("stderr_tail"): print("stderr:", p["stderr_tail"][:1000])
    if p.get("stdout_tail"): print("stdout:", p["stdout_tail"][:600])
    return 0 if p["ok"] else 1


def cmd_web(args) -> int:
    cfg = _cfg(args)
    from .web.server import serve
    return serve(cfg, verbose=not args.quiet)


def cmd_collector(args) -> int:
    cfg = _cfg(args)
    from .collectors.collector import run_collector
    return run_collector(cfg, once=args.once, max_seconds=args.max_seconds)


def cmd_doctor(args) -> int:
    cfg = _cfg(args)
    ok = True
    print(f"LinuxTrace doctor  version={__version__} mode={cfg['mode']}")
    checks = []
    for p in (cfg["paths"]["config_file"], cfg["paths"]["static_file"], cfg["paths"]["error_log"], cfg["paths"]["audit_log"], cfg["service"]["nginx_binary"]):
        checks.append((f"path {p}", os.path.exists(p), "exists" if os.path.exists(p) else "missing"))
    for label, path in (("db", cfg["paths"]["db_path"]),):
        checks.append((f"{label} {path}", os.path.exists(path), "exists" if os.path.exists(path) else "missing"))
    for name, cmd in (("nginx", [cfg["service"]["nginx_binary"], "-v"]), ("auditctl", ["auditctl", "-s"]), ("systemctl", ["systemctl", "--version"])):
        try:
            import subprocess
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            checks.append((name, r.returncode == 0, (r.stderr or r.stdout).strip().splitlines()[0] if (r.stderr or r.stdout) else ""))
        except Exception as exc:
            checks.append((name, False, str(exc)))
    try:
        r = __import__("subprocess").run(["systemctl", "is-active", cfg["service"]["unit"]], capture_output=True, text=True, timeout=5)
        checks.append((f"unit {cfg['service']['unit']}", r.stdout.strip() == "active", r.stdout.strip()))
        r = __import__("subprocess").run(["systemctl", "is-active", cfg["service"]["backend_unit"]], capture_output=True, text=True, timeout=5)
        checks.append((f"unit {cfg['service']['backend_unit']}", r.stdout.strip() == "active", r.stdout.strip()))
    except Exception as exc:
        checks.append(("systemctl units", False, str(exc)))
    for label, good, detail in checks:
        print(f"  [{'OK' if good else 'FAIL'}] {label}: {detail}")
        ok = ok and good
    return 0 if ok else 1


def cmd_prune(args) -> int:
    """Plan/perform retention pruning of old probe.result events only.

    Old probe events referenced by incident evidence are never deleted (FK and
    explicit NOT EXISTS guard).  --confirm writes a consistent backup first,
    then prunes; --vacuum optionally compacts the SQLite file.
    """
    cfg = _cfg(args)
    days = float(args.older_than_days)
    if days < 0:
        print("--older-than-days 必须 >= 0", file=sys.stderr); return 2
    if args.dry_run and args.confirm:
        print("--dry-run 与 --confirm 不能同时使用", file=sys.stderr); return 2
    if not args.dry_run and not args.confirm:
        print("[prune] 需要显式 --dry-run 预览或 --confirm 执行（默认预览、确认后删除）", file=sys.stderr); return 2
    if args.confirm and os.geteuid() != 0:
        print("[prune] --confirm 需要 root 权限（sudo）；Web 无权执行", file=sys.stderr); return 3
    cutoff = now_us() - int(days * 86400 * 1_000_000)
    store = _open_store(cfg, readonly=False)
    backup_path = None
    try:
        if args.confirm:
            bdir = os.path.join(cfg["paths"]["exports_dir"], "prune-backups")
            os.makedirs(bdir, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            backup_path = os.path.join(bdir, f"linuxtrace-pre-prune-{stamp}.sqlite3")
            store.backup_to(backup_path)
        res = store.prune_probe_history(cutoff, dry_run=bool(args.dry_run), vacuum=bool(args.vacuum and args.confirm))
    finally:
        store.close()
    res["backup_path"] = backup_path
    res["older_than_days"] = days
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2)); return 0
    print(f"[prune] {'预览（未修改）' if args.dry_run else '已执行'}"
          f"  older_than={days:g}d  cutoff={local_time(cutoff, cfg['display']['timezone'])}")
    print(f"  旧 probe 事件={res['old_probe_events']}；受证据保护={res['protected_evidence_probe_events']}；可删除={res['deletable_probe_events']}")
    if not args.dry_run:
        print(f"  已删除 probe 事件={res['deleted_probe_events']}、probe 行={res['deleted_probe_rows']}；事件 total {res['events_before']}→{res['events_after']}；incidents {res['incidents_before']}→{res['incidents_after']}")
        print(f"  DB 字节 {res['db_bytes_before']}→{res['db_bytes_after']}（vacuum={res['vacuum']}）；备份={backup_path}")
    else:
        print("  使用 --confirm 才会写备份并删除；可加 --vacuum 回收空间。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="linuxtrace", description="LinuxTrace — 配置变更追踪与故障关联分析")
    ap.add_argument("--config", default=None, help="配置文件路径（默认 /etc/linuxtrace/config.json 或 LINUXTRACE_CONFIG）")
    ap.add_argument("--version", action="version", version=f"LinuxTrace {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("status", help="总览状态"); p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_status)
    p = sub.add_parser("events", help="事件时间线"); p.add_argument("--service"); p.add_argument("--source"); p.add_argument("--kind"); p.add_argument("--limit", type=int, default=30); p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_events)
    p = sub.add_parser("incidents", help="故障列表/详情"); p.add_argument("incident_id", nargs="?"); p.add_argument("--status"); p.add_argument("--domain"); p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_incidents)
    p = sub.add_parser("replay", help="离线回放 JSONL"); p.add_argument("--input", required=True); p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_replay)
    p = sub.add_parser("restore", help="恢复配置（仅 CLI）"); p.add_argument("--snapshot", required=True); p.add_argument("--dry-run", action="store_true"); p.add_argument("--confirm", action="store_true"); p.add_argument("--expected-current-sha", default=None); p.add_argument("--actor", default=None); p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_restore)
    p = sub.add_parser("action", help="记录式 check/reload"); p.add_argument("kind", choices=["check", "reload"]); p.add_argument("--actor", default=None); p.set_defaults(func=cmd_action)
    p = sub.add_parser("web", help="只读 Web 服务"); p.add_argument("--quiet", action="store_true"); p.set_defaults(func=cmd_web)
    p = sub.add_parser("collector", help="采集"); sp = p.add_subparsers(dest="collector_cmd", required=True); cp = sp.add_parser("run"); cp.add_argument("--once", action="store_true"); cp.add_argument("--max-seconds", type=float, default=None); cp.set_defaults(func=cmd_collector)
    p = sub.add_parser("prune", help="清理超过保留期的 probe 历史（保护 incident 证据；默认预览需 --confirm）"); p.add_argument("--older-than-days", type=float, default=7.0); p.add_argument("--dry-run", action="store_true"); p.add_argument("--confirm", action="store_true"); p.add_argument("--vacuum", action="store_true"); p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_prune)
    p = sub.add_parser("doctor", help="环境自检"); p.set_defaults(func=cmd_doctor)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
