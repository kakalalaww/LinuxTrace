"""LinuxTrace collector daemon.

One process runs the collection + correlation loop:
  inotify trigger -> stable snapshot/diff -> Audit/log/journal tails ->
  service/process generation -> port state -> HTTP probes -> analysis.

Runs as root in production (audit.log, systemctl, ss -p), never accepts
arbitrary paths/commands; all external commands are array argv with timeouts.
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import time
import traceback

from ..config import load_config
from ..correlation.engine import persist_analysis
from ..correlation.service import analyze_live
from ..snapshots import SnapshotManager
from ..storage import Store
from ..timeutil import boot_id, mono_ns, now_us, stable_event_id
from .audit import AuditTail
from .bpf_tail import BpfEventTail
from .inotify import InotifyWatcher
from .journal import JournalTail
from .logs import NginxErrorTail
from .probes import run_cycle
from .state import collect_ports, collect_service_state, ports_payload, state_payload


def _emit_state(store: Store, cfg: dict, service_id: str, payload: dict, wall_us: int, boot: str) -> dict:
    source_id = f"state:{service_id}:{wall_us}"
    ev = {
        "event_id": stable_event_id(boot, "state", source_id),
        "boot_id": boot, "ts_us": wall_us, "ingest_mono_ns": mono_ns(),
        "source": "state", "source_id": source_id, "service": service_id,
        "kind": "service.state", "payload": payload, "raw_ref": None,
    }
    with store.conn:
        store.add_event(ev)
    return ev


def _emit_ports(store: Store, cfg: dict, payload: dict, wall_us: int, boot: str) -> dict:
    source_id = f"port:{wall_us}"
    ev = {
        "event_id": stable_event_id(boot, "port", source_id),
        "boot_id": boot, "ts_us": wall_us, "ingest_mono_ns": mono_ns(),
        "source": "port", "source_id": source_id, "service": cfg["service"]["id"],
        "kind": "port.state", "payload": payload, "raw_ref": None,
    }
    with store.conn:
        store.add_event(ev)
    return ev


def _emit_collector(store: Store, cfg: dict, kind: str, payload: dict, wall_us: int, boot: str) -> dict:
    source_id = f"{kind}:{wall_us}"
    ev = {
        "event_id": stable_event_id(boot, "collector", source_id),
        "boot_id": boot, "ts_us": wall_us, "ingest_mono_ns": mono_ns(),
        "source": "collector", "source_id": source_id, "service": "linuxtrace",
        "kind": kind, "payload": payload, "raw_ref": None,
    }
    with store.conn:
        store.add_event(ev)
    return ev



def _handle_boot_change(store: Store, cfg: dict, start_us: int, boot: str, prev_hb: dict | None) -> tuple[bool, list[str]]:
    """Detect host reboot / boot_id change; close old-boot open incidents as unconfirmed."""
    prev_boot = ((prev_hb or {}).get("cursor") or {}).get("boot_id")
    if not prev_boot or prev_boot == boot:
        return False, []
    reason = f"host reboot or boot id changed ({str(prev_boot)[:8]} -> {str(boot)[:8]}); prior open incidents closed as unconfirmed (no recover_count confirmation)"
    closed = store.close_stale_open_incidents(start_us, reason)
    _emit_collector(store, cfg, "collector.boot_changed", {
        "previous_boot_id": str(prev_boot), "boot_id": str(boot),
        "closed_open_incident_ids": closed,
        "reason": "boot_id changed; prior open incidents are closed as unconfirmed, not as recovered",
    }, start_us, boot)
    return True, closed


def _file_fresh(path: str, max_age_s: float = 2.5) -> bool:
    try:
        return (time.time() - os.path.getmtime(path)) <= max_age_s
    except OSError:
        return False


def run_collector(cfg: dict, once: bool = False, max_seconds: float | None = None, verbose: bool = True) -> int:
    store = Store(cfg["paths"]["db_path"])
    boot = boot_id()
    sample_s = cfg["collection"]["sample_ms"] / 1000.0
    debounce_s = cfg["collection"]["debounce_ms"] / 1000.0
    reconcile_s = float(cfg["collection"]["reconcile_seconds"])
    gap_ms = int(cfg["collection"]["heartbeat_gap_ms"])
    _stop = {"flag": False}

    def _sig(signum, frame):
        _stop["flag"] = True
    try:
        signal.signal(signal.SIGTERM, _sig); signal.signal(signal.SIGINT, _sig)
    except Exception:
        pass

    # --- startup: heartbeat gap detection + snapshot catch-up/baseline
    start_us = now_us()
    prev_hb = store.get_checkpoint("collector_heartbeat")
    gap = bool(prev_hb and prev_hb.get("updated_us") and (start_us - int(prev_hb["updated_us"])) > gap_ms * 1000)
    boot_changed, closed_prev = _handle_boot_change(store, cfg, start_us, boot, prev_hb)
    gap = gap or boot_changed
    if gap:
        _emit_collector(store, cfg, "collector.gap", {
            "gap_from_us": int(prev_hb["updated_us"]) if prev_hb and prev_hb.get("updated_us") else None,
            "gap_to_us": start_us,
            "gap_ms": round((start_us - int(prev_hb["updated_us"])) / 1000.0, 1) if prev_hb and prev_hb.get("updated_us") else None,
            "threshold_ms": gap_ms, "prev_pid": (prev_hb.get("cursor") or {}).get("collector_pid") if prev_hb else None,
            "boot_changed": boot_changed,
            "reason": ("system reboot / boot_id changed; reconcile detects changes" if boot_changed else "collector restart after downtime; reconcile detects changes; change time unknown unless audit/log provides it"),
        }, start_us, boot)
    mgr = SnapshotManager(cfg, store, boot)
    if any(mgr.last_snapshot(role) is None for role in ("config", "static")):
        mgr.observe("init", now=start_us, gap=False)
    else:
        mgr.observe("reconcile", now=start_us, gap=gap)

    watcher = InotifyWatcher(cfg) if cfg["collection"].get("enable_inotify", True) else None
    if watcher is not None and not watcher.available:
        _emit_collector(store, cfg, "collector.warning", {"warning": "inotify_unavailable", "detail": watcher.error}, now_us(), boot)
    audit_tail = AuditTail(cfg, store, boot) if cfg["collection"].get("enable_audit", True) else None
    log_tail = NginxErrorTail(cfg, store, boot)
    journal_tail = JournalTail(cfg, store, boot) if cfg["collection"].get("enable_journal", True) else None
    bpf_tail = BpfEventTail(cfg, store, boot) if cfg["collection"].get("enable_bpf", False) else None
    if cfg["collection"].get("enable_bpf", False) and not os.path.exists(cfg["paths"]["bpf_events"]):
        # optional source absent: record once, do not fail
        _emit_collector(store, cfg, "collector.warning", {"warning": "bpf_source_missing", "path": cfg["paths"]["bpf_events"]}, now_us(), boot)

    watched_ports = [int(cfg["service"]["expected_port"]), int(cfg["service"]["candidate_port"]), int(cfg["service"]["backend_port"])]
    last_state: dict[str, dict] = {}
    last_ports: dict | None = None
    last_full_mono = 0.0
    last_analysis_mono = 0.0
    last_hb_mono = 0.0
    last_observe_mono = time.monotonic()
    dirty = False
    last_dirty_mono = 0.0
    t_start = time.monotonic()
    last_collect_wall = start_us
    cycles = 0

    if verbose:
        print(f"[collector] start pid={os.getpid()} boot={boot[:8]} gap={gap} db={cfg['paths']['db_path']} inotify={bool(watcher and watcher.available)}", flush=True)
    try:
        while not _stop["flag"]:
            loop_mono = time.monotonic()
            new_any = False
            # 1) inotify trigger + debounced snapshot
            if watcher is not None and watcher.available:
                try:
                    evs = watcher.poll()
                except Exception:
                    evs = []
                if evs:
                    dirty = True
                    last_dirty_mono = loop_mono
            if dirty and (loop_mono - last_dirty_mono) >= debounce_s:
                res = mgr.observe("inotify", now=now_us())
                dirty = False; last_observe_mono = loop_mono
                new_any = new_any or bool(res)
                if verbose and res:
                    for r in res:
                        print(f"[collector] snapshot {r['snapshot']['snapshot_id']} {r['snapshot']['state']} kind={r['event']['kind']}", flush=True)
            elif (loop_mono - last_observe_mono) >= reconcile_s:
                res = mgr.observe("reconcile", now=now_us())
                last_observe_mono = loop_mono
                new_any = new_any or bool(res)

            # 2) log/audit tails every loop (cheap incremental reads)
            for tail in (log_tail, audit_tail, bpf_tail):
                if tail is not None:
                    try:
                        got = tail.poll(now=now_us())
                    except Exception:
                        got = []
                        traceback.print_exc()
                    new_any = new_any or bool(got)

            # 3) sample cycle: state -> ports -> journal -> probes (fixed order)
            if (loop_mono - last_full_mono) >= sample_s:
                last_full_mono = loop_mono
                wall = now_us()
                last_collect_wall = wall
                for sid, unit in ((cfg["service"]["id"], cfg["service"]["unit"]), (cfg["service"]["backend_id"], cfg["service"]["backend_unit"])):
                    cur = collect_service_state(unit, sid)
                    if cur.get("available"):
                        prev = last_state.get(sid)
                        payload = state_payload(cur, prev)
                        if prev is None or payload["changed_fields"]:
                            _emit_state(store, cfg, sid, payload, wall, boot)
                            new_any = True
                        last_state[sid] = cur
                cur_ports = collect_ports(watched_ports)
                pp = ports_payload(cur_ports, last_ports)
                if last_ports is None or pp["changed"]:
                    _emit_ports(store, cfg, pp, wall, boot)
                    new_any = True
                last_ports = cur_ports
                if journal_tail is not None:
                    try:
                        gotj = journal_tail.poll(now=wall)
                    except Exception:
                        gotj = []
                        traceback.print_exc()
                    new_any = new_any or bool(gotj)
                # probes: all targets in one cycle share wall timestamp
                gotp = run_cycle(cfg, store, cycle_us=wall, boot=boot)
                new_any = new_any or bool(gotp)
                cycles += 1

            # 4) analyze after new evidence or at least once per second
            if new_any or (loop_mono - last_analysis_mono) >= 1.0:
                try:
                    incs = analyze_live(store, cfg, boot=boot)
                    persist_analysis(store, incs, cfg)
                except Exception:
                    traceback.print_exc()
                last_analysis_mono = loop_mono

            # 5) heartbeat (checkpoint) ~4 times/sec
            if (loop_mono - last_hb_mono) >= 0.25 or once:
                with store.conn:
                    store.set_checkpoint("collector_heartbeat", {
                        "collector_pid": os.getpid(), "boot_id": boot,
                        "last_cycle_us": last_collect_wall, "cycles": cycles,
                        "inotify": bool(watcher and watcher.available),
                        "tails": {
                            "audit": bool(audit_tail) and os.path.exists(cfg["paths"]["audit_log"]),
                            "nginx_error": os.path.exists(cfg["paths"]["error_log"]),
                            "journal": bool(journal_tail),
                            "bpf": bool(bpf_tail) and os.path.exists(cfg["paths"]["bpf_events"]) and _file_fresh(cfg["paths"]["bpf_events"] + ".heartbeat"),
                        },
                    }, now_us())
                last_hb_mono = loop_mono

            if once:
                break
            if max_seconds is not None and (time.monotonic() - t_start) >= max_seconds:
                break
            # gentle sleep: quicker when inotify dirty to meet debounce
            time.sleep(0.05 if dirty else 0.08)
    finally:
        if watcher is not None:
            watcher.close()
        store.close()
        if verbose:
            print(f"[collector] stop pid={os.getpid()} cycles={cycles}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="LinuxTrace collector")
    ap.add_argument("--config", default=None)
    ap.add_argument("--once", action="store_true", help="run one sample cycle then exit (tests)")
    ap.add_argument("--max-seconds", type=float, default=None)
    args = ap.parse_args(argv)
    from ..config import DEFAULT_CONFIG_PATH
    import os as _os
    cfg = load_config(args.config or _os.environ.get("LINUXTRACE_CONFIG") or DEFAULT_CONFIG_PATH)
    return run_collector(cfg, once=args.once, max_seconds=args.max_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
