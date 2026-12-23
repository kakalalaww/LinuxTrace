"""Service/process generation and listening-port observation collectors."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from typing import Any


def _proc_table() -> dict[int, dict]:
    """Return pid -> {ppid, start_ticks, comm} using /proc only (no ps)."""
    table: dict[int, dict] = {}
    try:
        names = os.listdir("/proc")
    except OSError:
        return table
    for name in names:
        if not name.isdigit():
            continue
        pid = int(name)
        try:
            raw = open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace").read()
            lpar = raw.find("(")
            rpar = raw.rfind(")")
            comm = raw[lpar + 1:rpar]
            after = raw[rpar + 2:].split()
            ppid = int(after[1])
            start_ticks = int(after[19])
            table[pid] = {"ppid": ppid, "start_ticks": start_ticks, "comm": comm}
        except (OSError, ValueError, IndexError):
            continue
    return table


def worker_pids_of(main_pid: int) -> list[dict]:
    """Direct children of main_pid from /proc, sorted by pid."""
    if not main_pid:
        return []
    table = _proc_table()
    return [{"pid": pid, "start_ticks": info["start_ticks"]}
            for pid, info in sorted(table.items()) if info["ppid"] == main_pid]


def _show_unit(unit: str) -> dict[str, str]:
    try:
        p = subprocess.run(
            ["systemctl", "show", unit, "--property=ActiveState,SubState,MainPID,ExecMainStartTimestampMonotonic,FragmentPath", "--no-pager"],
            capture_output=True, text=True, timeout=5, check=False)
        out = p.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return {}
    d: dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            d[k] = v.strip()
    return d


def collect_service_state(unit: str, service_id: str) -> dict:
    """Collect one service state snapshot; never raises on command failures."""
    props = _show_unit(unit)
    try:
        main_pid = int(props.get("MainPID") or 0)
    except ValueError:
        main_pid = 0
    active = props.get("ActiveState") or "unknown"
    sub = props.get("SubState") or "unknown"
    workers = worker_pids_of(main_pid) if active == "active" else []
    main_start = None
    if main_pid > 0:
        table = _proc_table()
        main_start = table.get(main_pid, {}).get("start_ticks")
    return {
        "service": service_id,
        "unit": unit,
        "active_state": active,
        "sub_state": sub,
        "main_pid": main_pid,
        "main_start_ticks": main_start,
        "workers": workers,
        "worker_count": len(workers),
        "available": bool(props) and active != "unknown",
        "fragment_path": props.get("FragmentPath") or "",
    }


def generation_of(state: dict) -> str:
    sid = state.get("service", "")
    if sid == "lt-nginx":
        workers = state.get("workers") or []
        if workers:
            return "workers:" + ",".join(f"{w['pid']}:{w['start_ticks']}" for w in workers)
        mid = state.get("main_pid") or 0
        return f"main:{mid}:{state.get('main_start_ticks')}" if mid else "down"
    # backend: identity follows main pid + start ticks
    mid = state.get("main_pid") or 0
    if mid and state.get("active_state") == "active":
        return f"main:{mid}:{state.get('main_start_ticks')}"
    return f"down:{state.get('active_state')}"


def state_payload(cur: dict, prev: dict | None) -> dict:
    """Build payload; caller emits an event only when payload['changed_fields'] nonempty."""
    cur_gen = generation_of(cur)
    if prev is None:
        return {
            "service": cur["service"], "unit": cur["unit"],
            "active_state": cur["active_state"], "sub_state": cur["sub_state"],
            "main_pid": cur["main_pid"], "main_start_ticks": cur["main_start_ticks"],
            "workers": cur["workers"], "worker_count": cur["worker_count"],
            "generation_id": cur_gen, "generation_changed": False, "workers_added": [], "workers_removed": [],
            "previous_active_state": None, "previous_main_pid": None, "changed_fields": ["initial"],
            "initial": True, "fragment_path": cur.get("fragment_path", ""),
        }
    prev_gen = generation_of(prev)
    prev_workers = prev.get("workers") or []
    cur_workers = cur.get("workers") or []
    prev_keys = {(w["pid"], w["start_ticks"]) for w in prev_workers}
    cur_keys = {(w["pid"], w["start_ticks"]) for w in cur_workers}
    added = [w for w in cur_workers if (w["pid"], w["start_ticks"]) not in prev_keys]
    removed = [w for w in prev_workers if (w["pid"], w["start_ticks"]) not in cur_keys]
    changed: list[str] = []
    if cur["active_state"] != prev.get("active_state"):
        changed.append("active_state")
    if cur["sub_state"] != prev.get("sub_state"):
        changed.append("sub_state")
    if cur["main_pid"] != prev.get("main_pid"):
        changed.append("main_pid")
    if prev_keys != cur_keys:
        changed.append("workers")
    if cur_gen != prev_gen and "workers" not in changed:
        changed.append("generation")
    return {
        "service": cur["service"], "unit": cur["unit"],
        "active_state": cur["active_state"], "sub_state": cur["sub_state"],
        "main_pid": cur["main_pid"], "main_start_ticks": cur["main_start_ticks"],
        "workers": cur["workers"], "worker_count": cur["worker_count"],
        "generation_id": cur_gen, "generation_changed": cur_gen != prev_gen,
        "workers_added": added, "workers_removed": removed,
        "previous_active_state": prev.get("active_state"), "previous_main_pid": prev.get("main_pid"),
        "previous_sub_state": prev.get("sub_state"), "previous_worker_count": prev.get("worker_count"),
        "changed_fields": changed, "initial": False, "fragment_path": cur.get("fragment_path", ""),
    }


_SS_RE = re.compile(r"^(?:LISTEN|UNCONN)\s+\S+\s+\S+\s+(\S+)\s+\S+", re.M)
_USER_RE = re.compile(r'\("([^"]+)",pid=(\d+)')


def parse_ss(text: str, watched_ports: list[int]) -> dict[str, list[dict]]:
    """Parse `ss -ltnpH` output into {port: [{pid, comm}]} for watched ports."""
    wanted = {int(p) for p in watched_ports}
    result: dict[str, list[dict]] = {str(p): [] for p in sorted(wanted)}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 5 or fields[0] != "LISTEN":
            continue
        local = fields[3]
        mport = re.search(r":(\d+)$", local)
        if not mport:
            continue
        port = int(mport.group(1))
        if port not in wanted:
            continue
        procs = [{"pid": int(pid), "comm": comm} for comm, pid in _USER_RE.findall(line)]
        if not procs:
            procs = [{"pid": None, "comm": ""}]
        # de-duplicate; sort by pid (None last)
        seen = set(); clean = []
        for p in procs:
            key = (p["pid"], p["comm"])
            if key not in seen:
                seen.add(key); clean.append(p)
        clean.sort(key=lambda p: (p["pid"] is None, p["pid"] or 0))
        result[str(port)] = clean
    return result


def collect_ports(watched_ports: list[int]) -> dict[str, list[dict]]:
    ss = shutil.which("ss") or "/usr/bin/ss"
    try:
        p = subprocess.run([ss, "-ltnpH"], capture_output=True, text=True, timeout=4, check=False)
        text = p.stdout or ""
    except (OSError, subprocess.SubprocessError):
        text = ""
    return parse_ss(text, watched_ports)


def flatten_ports(portmap: dict[str, list[dict]]) -> list[dict]:
    out = []
    for port_str in sorted(portmap, key=lambda x: int(x)):
        for proc in portmap[port_str]:
            out.append({"port": int(port_str), "pid": proc.get("pid"), "comm": proc.get("comm", "")})
    return out


def ports_payload(cur: dict[str, list[dict]], prev: dict[str, list[dict]] | None) -> dict:
    cur_flat = flatten_ports(cur)
    if prev is None:
        return {"ports": cur, "opened": cur_flat, "closed": [], "changed": True, "initial": True}
    prev_flat = flatten_ports(prev)
    prev_keys = {(x["port"], x["pid"], x["comm"]) for x in prev_flat}
    cur_keys = {(x["port"], x["pid"], x["comm"]) for x in cur_flat}
    opened = [x for x in cur_flat if (x["port"], x["pid"], x["comm"]) not in prev_keys]
    closed = [x for x in prev_flat if (x["port"], x["pid"], x["comm"]) not in cur_keys]
    changed = (prev_keys != cur_keys)
    return {"ports": cur, "opened": opened, "closed": closed, "changed": changed, "initial": False}
