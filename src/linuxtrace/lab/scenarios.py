"""LinuxTrace live scenario harness (run as root on the designated lab VM).

Every scenario follows: setup -> baseline -> action -> observe -> assert -> cleanup.
Artifacts go to artifacts/runs/<run_id>/ (environment.json, commands.log,
events.jsonl, expected.json, actual.json, assertions.json, metrics.csv, ...).

The analyzer never receives scenario names or expected answers; truth data is
only used by assertions in this file.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from linuxtrace import __version__
from linuxtrace.actions import check_nginx, reload_nginx, sha256_file
from linuxtrace.collectors.probes import probe_once, target_specs
from linuxtrace.collectors.state import collect_ports, collect_service_state, generation_of
from linuxtrace.config import DEFAULT_CONFIG_PATH, load_config
from linuxtrace.lab.nginx_config import render_nginx_config
from linuxtrace.overview import derive_overview
from linuxtrace.replay import load_events_jsonl, replay_events
from linuxtrace.restore import restore
from linuxtrace.snapshots import snapshot_text
from linuxtrace.storage import Store
from linuxtrace.timeutil import boot_id, iso_utc, json_dumps, local_time, now_us, rand_suffix, sha256_text

REPO_ROOT = Path(__file__).resolve().parents[3]
ARTIFACTS = REPO_ROOT / "artifacts"
RUNS = ARTIFACTS / "runs"
FIXTURES = REPO_ROOT / "tests" / "fixtures"
STATIC_TEXT = "linuxtrace-static-ok\n"
BASELINE_COMMENT = "# LinuxTrace lab configuration (baseline v1; managed by scenario harness)"
CASE_IDS = ["S01", "S02", "S03", "S04", "S05", "S06", "S07", "S08", "S09", "S10", "S11", "S12", "S13", "S14", "S15", "S16"]

SCENARIO_META = {
    "S01": {"name": "same_content_rewrite", "intent": "仅保存相同内容", "expected": "不生成重复内容版本，不报业务故障"},
    "S02": {"name": "modify_without_reload", "intent": "修改 listen，未重载", "expected": "存在新磁盘版本，原入口健康，生效未确认"},
    "S03": {"name": "listen_switch_success", "intent": "成功切换端口", "expected": "原入口失败，新入口正常，端口迁移排首位"},
    "S04": {"name": "syntax_error_check", "intent": "配置语法出错后检查", "expected": "检查失败，未发布，旧服务健康"},
    "S05": {"name": "bind_conflict_reload", "intent": "备用端口被占用后尝试重载", "expected": "绑定失败证据，旧服务继续运行，发布失败单列"},
    "S06": {"name": "upstream_wrong_port", "intent": "上游地址改为未监听端口", "expected": "代理失败，后端直连正常，定位上游配置"},
    "S07": {"name": "backend_stopped", "intent": "仅停止实验后端", "expected": "代理与直连均异常，识别后端停止，不归咎旧配置"},
    "S08": {"name": "static_permission_denied", "intent": "移除静态测试页工作用户读权限", "expected": "记录权限差异与拒绝日志，验证独立静态路径"},
    "S09": {"name": "unrelated_change_backend_stop", "intent": "同时修改无关备注并停止后端", "expected": "不把最近无关修改列为主因"},
    "S10": {"name": "rename_delete_recreate", "intent": "临时文件替换配置，再删除重建", "expected": "记录替换/删除/重建，重建后继续监控"},
    "S11": {"name": "collector_gap_reconcile", "intent": "采集器停止期间修改再启动", "expected": "对账发现差异，标记采集缺口，不编造精确修改时间"},
    "S12": {"name": "replay_missing_audit", "intent": "回放缺失 Audit 的记录", "expected": "操作者未知，其余证据仍可查询"},
    "S13": {"name": "restore_then_invalid_blocked", "intent": "恢复正常版本，再尝试无效版本", "expected": "正常恢复可验证，无效版本被拦截，原环境不变"},
    "S14": {"name": "jitter_vs_sustained", "intent": "短暂探测失败与连续失败对比", "expected": "单次抖动不报持续故障，连续失败只开一个事件"},
    "S15": {"name": "nginx_service_stopped", "intent": "仅停止独立 Nginx 服务本身", "expected": "服务 inactive + 端口关闭 + 入口/静态失败，后端直连健康，定位 nginx_stopped 100；重启后恢复"},
    "S16": {"name": "static_content_corrupted", "intent": "静态测试页内容被篡改为错误正文（权限不变、无重载）", "expected": "记录 static.changed 内容变更，static 探测 200 但 body_mismatch，定位 static_content_changed 100；guarded static restore 恢复内容后 resolved"},
}


class ScenarioTimeout(RuntimeError):
    pass


class ScenarioFailure(RuntimeError):
    pass


def _run(argv, timeout=20.0, env=None, cwd=None):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False, env=env, cwd=cwd)
        return {"argv": list(argv), "rc": p.returncode, "stdout": p.stdout or "", "stderr": p.stderr or "", "timeout": False}
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return {"argv": list(argv), "rc": 124, "stdout": out, "stderr": err + f"\n[timeout {timeout}s]", "timeout": True}
    except FileNotFoundError as exc:
        return {"argv": list(argv), "rc": 127, "stdout": "", "stderr": str(exc), "timeout": False}


def _proc_start_ticks(pid: int):
    try:
        raw = open(f"/proc/{pid}/stat", encoding="utf-8").read()
        return int(raw[raw.rindex(")") + 2:].split()[19])
    except Exception:
        return None


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _read_bytes(path: str) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _read_text(path: str) -> str | None:
    b = _read_bytes(path)
    return None if b is None else b.decode("utf-8", "replace")


def _octal(mode):
    return None if mode is None else f"0{oct(mode)[2:]}"


class ScenarioContext:
    def __init__(self, case: str, repeat: int, run_id: str, seed: int):
        self.case = case
        self.repeat = repeat
        self.run_id = run_id
        self.seed = seed
        self.cfg = load_config(os.environ.get("LINUXTRACE_CONFIG") or DEFAULT_CONFIG_PATH)
        self.cfg_path = self.cfg["paths"]["config_file"]
        self.static_path = self.cfg["paths"]["static_file"]
        self.error_log = self.cfg["paths"]["error_log"]
        self.baseline_text = render_nginx_config(self.cfg)
        self.run_dir = RUNS / run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.cfg["paths"]["db_path"], readonly=False)
        self.boot = boot_id()
        self.started_us = now_us()
        self.t_start = self.started_us
        self.baseline_snapshot_id: str | None = None
        self.baseline_sha: str | None = None
        self.baseline_worker_gen: str | None = None
        self.reset_info: dict[str, Any] | None = None
        self.assertions: list[dict] = []
        self.commands: list[str] = []
        self.direct_checks: list[dict] = []
        self.observations: dict = {}
        self.exceptions: list[str] = []
        self.baseline_info: dict = {}
        self.cleanup_info: dict = {}
        self.metrics: dict = {}
        self.env_info: dict = {}
        self.runtime_dir = self.cfg["paths"]["runtime_dir"]
        self.holder_identity = os.path.join(self.runtime_dir, "port-holder.json")

    # ------------------------------------------------------------------ logging
    def log(self, msg: str):
        line = f"[{iso_utc(now_us())}] {msg}"
        print(line, flush=True)
        self.commands.append(line)

    def log_cmd(self, res: dict, note: str = ""):
        line = f"[{iso_utc(now_us())}] CMD {note} rc={res.get('rc')} argv={res.get('argv')}"
        if res.get("stdout"):
            line += " | stdout=" + " ".join(res["stdout"].strip().splitlines()[-2:])[:500]
        if res.get("stderr"):
            line += " | stderr=" + " ".join(res["stderr"].strip().splitlines()[-2:])[:500]
        print(line, flush=True)
        self.commands.append(line)

    def sysrun(self, argv, note: str = "", timeout: float = 20.0, env=None):
        res = _run(argv, timeout=timeout, env=env)
        self.log_cmd(res, note)
        return res

    def add_assert(self, name: str, ok: bool, expected=None, actual=None, detail: str = ""):
        item = {"name": name, "ok": bool(ok), "expected": expected, "actual": actual, "detail": detail}
        self.assertions.append(item)
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: expected={str(expected)[:160]} actual={str(actual)[:160]}" + (f" | {detail[:200]}" if detail else ""), flush=True)
        return bool(ok)

    def note(self, key: str, value):
        self.observations[key] = value

    # ------------------------------------------------------------------ waiting
    def wait(self, desc: str, pred, timeout: float = 8.0, interval: float = 0.1) -> Any:
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            try:
                last = pred()
                if last:
                    return last
            except Exception as exc:
                last = exc
            time.sleep(interval)
        raise ScenarioTimeout(f"timeout waiting for {desc}; last={last!r}")

    def latest_snapshot(self, role="config") -> dict[str, Any]:
        snap = self.store.latest_snapshot(role=role)
        if snap is None:
            raise ScenarioFailure(f"no {role} snapshot available")
        return snap

    def require_snapshot(self, snapshot_id: str) -> dict[str, Any]:
        snap = self.store.get_snapshot(snapshot_id)
        if snap is None:
            raise ScenarioFailure(f"snapshot {snapshot_id} not found")
        return snap

    def require_incident(self, incident_id: str) -> dict[str, Any]:
        inc = self.store.get_incident(incident_id)
        if inc is None:
            raise ScenarioFailure(f"incident {incident_id} not found")
        return inc

    def wait_new_snapshot(self, prev_id: str, role="config", timeout=8.0, require_change=True) -> dict[str, Any]:
        prev_id = prev_id or ""
        def pred():
            s = self.store.latest_snapshot(role=role)
            if not s:
                return False
            if require_change and s["snapshot_id"] == prev_id:
                return False
            return s
        return self.wait(f"new {role} snapshot after {prev_id}", pred, timeout=timeout, interval=0.08)

    def wait_events(self, pred, since_us: int, timeout=8.0, kind=None, source=None, limit=3000) -> dict[str, Any]:
        def _pred():
            evs = self.store.fetch_events(since_us=since_us - 1_000_000, limit=limit)
            for e in evs:
                if kind is not None and e["kind"] != kind:
                    continue
                if source is not None and e["source"] != source:
                    continue
                if pred(e):
                    return e
            return False
        return self.wait("matching event", _pred, timeout=timeout, interval=0.08)

    def wait_probe(self, target: str, pred, since_us: int, timeout=10.0) -> dict[str, Any]:
        def _pred():
            evs = self.store.fetch_events(since_us=since_us, kind="probe.result", limit=4000)
            hits = [e for e in evs if (e["payload"] or {}).get("target") == target and pred(e["payload"] or {})]
            return hits[-1] if hits else False
        return self.wait(f"probe {target} satisfying condition", _pred, timeout=timeout, interval=0.08)

    def wait_incident(self, pred=None, since_us: int | None = None, timeout=10.0, first=True) -> dict[str, Any]:
        cutoff = self.t_start if since_us is None else since_us
        def _pred():
            incs = [i for i in self.store.list_incidents(limit=1000) if i["opened_us"] >= cutoff and i.get("domain") in ("business", "publish")]
            hits = [i for i in incs if pred(i)] if pred else incs
            if not hits:
                return False
            hits.sort(key=lambda i: i["opened_us"])
            return hits[0] if first else hits
        return self.wait("incident", _pred, timeout=timeout, interval=0.1)

    def get_incident_detail(self, incident_id: str) -> dict:
        inc = self.store.get_incident(incident_id)
        if not inc:
            return {}
        inc["candidates"] = self.store.get_incident_candidates(incident_id)
        rows = self.store.get_incident_evidence(incident_id)
        by: dict[str, list[dict]] = {}
        for r in rows:
            r["points"] = r.get("points", r.get("weight"))
            r["ts_us"] = r.get("ts_us", r.get("event_ts_us"))
            by.setdefault(r["candidate"], []).append(r)
        for c in inc["candidates"]:
            c["reasons"] = by.get(c["candidate"], [])
        return inc

    def incidents_since(self, cutoff: int | None = None, domain: str | None = None):
        cutoff = self.t_start if cutoff is None else cutoff
        incs = [i for i in self.store.list_incidents(limit=1000) if i["opened_us"] >= cutoff]
        if domain:
            incs = [i for i in incs if i.get("domain") == domain]
        return sorted(incs, key=lambda i: i["opened_us"])

    # ------------------------------------------------------------------ direct / file ops
    def direct(self, target: str, timeout_ms: int | None = None) -> dict:
        spec = next(s for s in target_specs(self.cfg) if s["target"] == target)
        r = probe_once(spec, timeout_ms or int(self.cfg["collection"]["timeout_ms"]))
        self.direct_checks.append({"ts_us": now_us(), "target": target, **r})
        return r

    def direct_url(self, url: str, expected_body: str, timeout_ms: int = 700) -> dict:
        r = probe_once({"target": "custom", "url": url, "expected_body": expected_body, "business": False}, timeout_ms)
        self.direct_checks.append({"ts_us": now_us(), "target": "custom", **r})
        return r

    def read_config(self) -> str | None:
        return _read_text(self.cfg_path)

    def current_config_sha(self):
        return sha256_file(self.cfg_path)

    def write_config(self, text: str, atomic: bool = True, mode: int = 0o644):
        """Write config as the invoking (root) process; preserves audit auid/euid evidence."""
        directory = os.path.dirname(self.cfg_path)
        if atomic:
            tmp = os.path.join(directory, f".nginx.conf.{self.case}.{rand_suffix(6)}.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text); f.flush(); os.fsync(f.fileno())
            os.chmod(tmp, mode)
            os.replace(tmp, self.cfg_path)
        else:
            with open(self.cfg_path, "w", encoding="utf-8") as f:
                f.write(text); f.flush(); os.fsync(f.fileno())
            os.chmod(self.cfg_path, mode)
        self.log(f"wrote config content sha={sha256_text(text)[:12]} mode={_octal(mode)} " + ("atomic replace" if atomic else "direct"))

    def config_listen_port(self, listen_port=None, backend_port=None, comment: str | None = None) -> str:
        return render_nginx_config(self.cfg, listen_port=listen_port, backend_port=backend_port,
                                   extra_before_end=comment or "")

    # ------------------------------------------------------------------ services
    def systemctl(self, action: str, unit: str, timeout: float = 20.0):
        return self.sysrun(["systemctl", action, unit], note=f"systemctl {action} {unit}", timeout=timeout)

    def action_check(self):
        res = check_nginx(self.store, self.cfg, actor=f"scenario:{self.case}")
        self.commands.append(f"[{iso_utc(res['event']['ts_us'])}] action check rc={res['action']['rc']} ok={res['action']['ok']} action_id={res['action_id']}")
        return res

    def action_reload(self):
        res = reload_nginx(self.store, self.cfg, actor=f"scenario:{self.case}")
        self.commands.append(f"[{iso_utc(res['event']['ts_us'])}] action reload rc={res['action']['rc']} ok={res['action']['ok']} action_id={res['action_id']}")
        return res

    def nginx_gen(self) -> str:
        return generation_of(collect_service_state(self.cfg["service"]["unit"], self.cfg["service"]["id"]))

    def backend_active(self) -> bool:
        st = collect_service_state(self.cfg["service"]["backend_unit"], self.cfg["service"]["backend_id"])
        return st.get("active_state") == "active" and st.get("main_pid", 0) > 0

    def nginx_active(self) -> bool:
        st = collect_service_state(self.cfg["service"]["unit"], self.cfg["service"]["id"])
        return st.get("active_state") == "active" and st.get("main_pid", 0) > 0

    def wait_backend_health(self, timeout=8.0):
        return self.wait("backend direct health", lambda: self.direct("backend")["result"] == "ok", timeout=timeout, interval=0.15)

    def wait_nginx_health(self, timeout=8.0):
        def pred():
            e = self.direct("entry"); s = self.direct("static")
            return e["result"] == "ok" and s["result"] == "ok"
        return self.wait("entry+static direct health", pred, timeout=timeout, interval=0.2)

    def start_backend(self):
        res = self.systemctl("start", self.cfg["service"]["backend_unit"])
        self.wait_backend_health(8.0)
        return res

    def stop_backend(self):
        return self.systemctl("stop", self.cfg["service"]["backend_unit"])

    def start_port_holder(self) -> dict:
        self.kill_port_holder()
        for p in (self.holder_identity, os.path.join(self.runtime_dir, "port-holder.pid"), os.path.join(self.runtime_dir, "port-holder-ready.json")):
            try: os.unlink(p)
            except OSError: pass
        env = os.environ.copy(); env["PYTHONPATH"] = str(REPO_ROOT / "src")
        logpath = self.run_dir / "port_holder.log"
        logf = open(logpath, "ab")
        proc = subprocess.Popen([sys.executable, "-m", "linuxtrace.lab.port_holder", "--host", "127.0.0.1",
                                 "--port", str(self.cfg["service"]["candidate_port"]), "--pidfile", os.path.join(self.runtime_dir, "port-holder.pid"),
                                 "--identity-file", self.holder_identity, "--readyfile", os.path.join(self.runtime_dir, "port-holder-ready.json")],
                                stdout=logf, stderr=subprocess.STDOUT, env=env, close_fds=True)
        self.log(f"started port holder pid={proc.pid} on 127.0.0.1:{self.cfg['service']['candidate_port']} (stdout {logpath})")
        def ready():
            info = None
            try:
                info = json.loads(Path(self.holder_identity).read_text())
            except Exception:
                return False
            if info.get("pid") == proc.pid:
                return info
            return False
        info = self.wait("port holder ready", ready, timeout=5.0, interval=0.05)
        info["_proc"] = proc
        self.holder_proc = proc
        self.wait("candidate port occupied by holder", lambda: self.direct("candidate", timeout_ms=300)["result"] != "ok", timeout=3.0, interval=0.1)
        return info

    def kill_port_holder(self) -> bool:
        """Kill only the helper recorded by PV identity (pid + /proc start_ticks)."""
        killed = False
        info = None
        try:
            info = json.loads(Path(self.holder_identity).read_text())
        except Exception:
            info = None
        if info:
            pid = int(info.get("pid", 0)); ticks = info.get("start_ticks")
            if pid > 0 and ticks is not None and _proc_start_ticks(pid) == ticks:
                try:
                    os.kill(pid, signal.SIGTERM)
                    self.wait("port holder exit", lambda: not _pid_alive(pid), timeout=3.0, interval=0.05) if False else None
                    for _ in range(40):
                        if not _pid_alive(pid): break
                        time.sleep(0.05)
                    if _pid_alive(pid):
                        os.kill(pid, signal.SIGKILL)
                        time.sleep(0.1)
                    try:
                        proc = getattr(self, "holder_proc", None)
                        if proc is not None and proc.pid == pid:
                            proc.wait(timeout=1.0)
                        else:
                            pid2, _st = os.waitpid(pid, os.WNOHANG)
                    except Exception:
                        pass
                    killed = True
                    self.log(f"killed port holder pid={pid} (identity verified; alive={_pid_alive(pid)})")
                except OSError as exc:
                    self.log(f"port holder kill error pid={pid}: {exc}")
            elif pid > 0 and not _pid_alive(pid):
                self.log(f"stale port holder identity pid={pid} not alive; cleaning files")
        for p in (self.holder_identity, os.path.join(self.runtime_dir, "port-holder.pid"), os.path.join(self.runtime_dir, "port-holder-ready.json")):
            try: os.unlink(p)
            except OSError: pass
        return killed

    def chmod_static(self, mode: int):
        os.chmod(self.static_path, mode)
        self.log(f"chmod static file to {_octal(mode)}")

    # ------------------------------------------------------------------ baseline / cleanup
    def ensure_lab_baseline(self):
        self.log(f"=== ensure baseline for {self.case} ===")
        self.kill_port_holder()
        self.sysrun(["systemctl", "start", self.cfg["service"]["backend_unit"]], note="ensure backend active")
        self.wait_backend_health(10.0)
        # static baseline
        os.chmod(self.static_path, 0o644)
        if _read_text(self.static_path) != STATIC_TEXT:
            with open(self.static_path, "w", encoding="utf-8") as f:
                f.write(STATIC_TEXT)
            os.chmod(self.static_path, 0o644)
        # ensure nginx active before resetting config if it is merely stopped
        if not self.nginx_active():
            self.sysrun(["systemctl", "start", self.cfg["service"]["unit"]], note="ensure nginx active")
        # config back to baseline
        cur = self.read_config()
        if cur != self.baseline_text:
            self.log("current config differs from baseline during setup; restoring")
            latest = self.store.latest_snapshot(role="config")
            used_restore = False
            if latest and latest.get("state") == "present" and snapshot_text(self.cfg, latest) == self.baseline_text:
                try:
                    # wait for collector to snapshot the current on-disk state first
                    self.wait_snapshot_matches_disk(timeout=5.0)
                    res = restore(self.store, self.cfg, latest["snapshot_id"], confirm=True, actor="scenario-setup")
                    self.log(f"setup restore stage={res.get('stage')} ok={res.get('ok')} action={res.get('action_id')}")
                    if res.get("stage") == "applied":
                        used_restore = True
                except Exception as exc:
                    self.log(f"setup restore failed: {exc}")
            if not used_restore:
                self.write_config(self.baseline_text, atomic=True)
                self.action_check()
                self.action_reload()
        # wait probes healthy
        def healthy_equal():
            # collect requires stable probes; direct checks are independent ground truth
            e = self.direct("entry"); st = self.direct("static"); b = self.direct("backend")
            return e["result"] == "ok" and st["result"] == "ok" and b["result"] == "ok" and self.read_config() == self.baseline_text
        self.wait("baseline direct health + config", healthy_equal, timeout=15.0, interval=0.25)
        # wait for database probes to reflect healthy state (3 cycles)
        self.wait("healthy probe records", lambda: self._recent_ok("entry", 2) and self._recent_ok("static", 2) and self._recent_ok("backend", 2), timeout=10.0, interval=0.2)
        # wait snapshot & worker generation settle
        self.wait_snapshot_matches_disk(timeout=6.0)
        snap = self.store.latest_snapshot(role="config")
        if snap is None or snapshot_text(self.cfg, snap) != self.baseline_text:
            raise ScenarioFailure("baseline config snapshot does not match baseline text after settle")
        self.baseline_snapshot_id = snap["snapshot_id"]
        self.baseline_sha = snap["sha256"]
        self.baseline_worker_gen = self.nginx_gen()
        ssnap = self.store.latest_snapshot(role="static")
        self.baseline_static_snapshot_id = ssnap["snapshot_id"] if ssnap else None
        self.t_start = now_us()
        self.baseline_info = {"snapshot_id": snap["snapshot_id"], "sha256": snap["sha256"], "worker_generation": self.baseline_worker_gen, "t_start_us": self.t_start}
        self.log(f"baseline ready: snapshot={snap['snapshot_id']} sha={snap['sha256'][:12]} worker_gen={self.baseline_worker_gen[:32]} t_start={self.t_start}")
        return self.baseline_info

    def _recent_ok(self, target: str, n: int = 2) -> bool:
        # newest first: the most recent n probe events for this target must all be ok
        evs = self.store.fetch_events(kind="probe.result", limit=300, ascending=False)
        hits = [x for x in evs if (x["payload"] or {}).get("target") == target][:n]
        return len(hits) == n and all((h["payload"] or {}).get("result") == "ok" for h in hits)

    def wait_static_snapshot_matches_disk(self, timeout=6.0):
        def pred():
            latest = self.store.latest_snapshot(role="static")
            if not latest:
                return False
            cur = _read_bytes(self.static_path)
            if cur is None:
                return latest.get("state") == "deleted"
            try:
                st = os.stat(self.static_path)
            except OSError:
                return False
            return (latest.get("state") == "present" and latest.get("sha256") == hashlib.sha256(cur).hexdigest()
                    and latest.get("mode") == stat.S_IMODE(st.st_mode) and latest.get("uid") == st.st_uid and latest.get("gid") == st.st_gid)
        return self.wait("latest static snapshot matches disk", pred, timeout=timeout, interval=0.08)

    def wait_snapshot_matches_disk(self, timeout=6.0):
        def pred():
            latest = self.store.latest_snapshot(role="config")
            if not latest:
                return False
            cur = _read_bytes(self.cfg_path)
            if cur is None:
                return latest.get("state") == "deleted"
            try:
                st = os.stat(self.cfg_path)
            except OSError:
                return False
            return (latest.get("state") == "present" and latest.get("sha256") == hashlib.sha256(cur).hexdigest()
                    and latest.get("mode") == stat.S_IMODE(st.st_mode) and latest.get("uid") == st.st_uid and latest.get("gid") == st.st_gid)
        return self.wait("latest snapshot matches disk", pred, timeout=timeout, interval=0.08)

    def cleanup_default(self) -> dict:
        """Restore baseline config/static/backend/ports via safe paths; never kill unknown processes."""
        info: dict[str, Any] = {"ok": False, "steps": [], "errors": []}
        try:
            self.kill_port_holder(); info["steps"].append("killed port holder if owned")
        except Exception as exc:
            info["errors"].append(f"holder: {exc}")
        try:
            if not self.backend_active():
                self.systemctl("start", self.cfg["service"]["backend_unit"])
            self.wait_backend_health(10.0)
            info["steps"].append("backend healthy")
        except Exception as exc:
            info["errors"].append(f"backend: {exc}")
        try:
            if not self.nginx_active():
                self.systemctl("start", self.cfg["service"]["unit"])
                info["steps"].append("nginx restarted during cleanup")
            self.wait_nginx_health(10.0)
            info["steps"].append("nginx healthy during cleanup")
        except Exception as exc:
            info["errors"].append(f"nginx: {exc}")
        try:
            bpf_unit = self.cfg["service"].get("bpf_unit", "linuxtrace-bpf.service")
            if (REPO_ROOT / "bpf" / "lt-bpf-bind").exists():
                self.systemctl("start", bpf_unit)
                info["steps"].append("bpf service ensured active")
        except Exception as exc:
            info["errors"].append(f"bpf: {exc}")
        try:
            if _read_text(self.static_path) != STATIC_TEXT and getattr(self, "baseline_static_snapshot_id", None):
                try: self.wait_static_snapshot_matches_disk(timeout=5.0)
                except Exception: pass
                sres = restore(self.store, self.cfg, self.baseline_static_snapshot_id, confirm=True, actor=f"scenario-cleanup:{self.case}")
                self.log(f"cleanup static restore stage={sres.get('stage')} ok={sres.get('ok')} action={sres.get('action_id')}")
                if sres.get("stage") != "applied":
                    raise ScenarioFailure(f"static restore did not apply: {sres.get('stage')} {sres.get('details', {}).get('result')}")
                info["steps"].append("static content restored via guarded restore")
            os.chmod(self.static_path, 0o644)
            self.wait("static direct ok", lambda: self.direct("static")["result"] == "ok", timeout=8.0, interval=0.15)
            info["steps"].append("static 0644 healthy")
        except Exception as exc:
            info["errors"].append(f"static: {exc}")
        try:
            if self.read_config() != self.baseline_text:
                # wait for collector snapshot of current disk state so restore's concurrency guard is meaningful
                try: self.wait_snapshot_matches_disk(timeout=5.0)
                except Exception: pass
                res = restore(self.store, self.cfg, self.baseline_snapshot_id, confirm=True, actor=f"scenario-cleanup:{self.case}")
                self.log(f"cleanup restore stage={res.get('stage')} ok={res.get('ok')} action={res.get('action_id')}")
                if res.get("stage") != "applied":
                    raise ScenarioFailure(f"guarded restore did not apply: {res.get('stage')} {res.get('details', {}).get('result')}")
                info["steps"].append("config restored via guarded restore")
            else:
                info["steps"].append("config already baseline")
        except Exception as exc:
            info["errors"].append(f"config-restore: {exc}")
            # last-resort controlled fallback: write baseline + check + reload (still only project-owned resources)
            try:
                self.write_config(self.baseline_text, atomic=True)
                self.action_check(); self.action_reload()
                self.wait("worker generation after fallback", lambda: self.nginx_gen() != self.baseline_worker_gen, timeout=5.0, interval=0.1)
                info["steps"].append("fallback baseline write+reload")
            except Exception as exc2:
                info["errors"].append(f"fallback: {exc2}")
        try:
            self.wait_snapshot_matches_disk(timeout=8.0)
            def healthy():
                return (self.direct("entry")["result"] == "ok" and self.direct("static")["result"] == "ok"
                        and self.direct("backend")["result"] == "ok"
                        and not [i for i in self.incidents_since() if i["status"] == "open"])
            self.wait("cleanup healthy and no open incidents from this run", healthy, timeout=15.0, interval=0.25)
            self.wait("healthy probe records after cleanup", lambda: self._recent_ok("entry", 2) and self._recent_ok("static", 2) and self._recent_ok("backend", 2), timeout=10.0, interval=0.2)
            info["steps"].append("healthy + incidents resolved")
            info["ok"] = not info["errors"]
        except Exception as exc:
            info["errors"].append(f"final-health: {exc}")
        self.cleanup_info = info
        self.log(f"cleanup result ok={info['ok']} errors={info['errors']}")
        return info

    # ------------------------------------------------------------------ artifacts
    def _environment(self) -> dict:
        def cmdout(argv):
            r = _run(argv, timeout=5.0)
            return (r["stdout"] or r["stderr"]).strip()
        return {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "run_id": self.run_id, "case": self.case, "repeat": self.repeat, "seed": self.seed,
            "linuxtrace_version": __version__,
            "git_commit": _git_commit(), "config_path": os.environ.get("LINUXTRACE_CONFIG") or DEFAULT_CONFIG_PATH,
            "hostname": socket.gethostname(), "boot_id": self.boot,
            "os_release": _read_text("/etc/os-release") or "",
            "kernel": cmdout(["uname", "-r"]), "arch": cmdout(["uname", "-m"]),
            "cpu_count": os.cpu_count(),
            "memory_total_kib": _mem_total_kib(), "disk_root": cmdout(["df", "-h", "/"]).splitlines()[-1] if cmdout(["df", "-h", "/"]) else "",
            "nginx_version": cmdout([self.cfg["service"]["nginx_binary"], "-v"]).splitlines()[0] if cmdout([self.cfg["service"]["nginx_binary"], "-v"]) else "",
            "python": sys.version.split()[0], "systemd": cmdout(["systemctl", "--version"]).splitlines()[0] if cmdout(["systemctl", "--version"]) else "",
            "auditd": cmdout(["systemctl", "is-active", "auditd"]),
            "rule_version": self.cfg["analysis"]["rule_version"], "mode": self.cfg["mode"],
            "timezone": self.cfg["display"]["timezone"],
            "headless": True, "harness": "linuxtrace.lab.scenarios",
            "state_reset_before_run": bool(getattr(self, "reset_info", None)),
        }

    def finalize(self, cleanup_ok: bool, error_trace: str = "") -> dict:
        end_us = now_us()
        self.env_info = self._environment()
        # events from slightly before t_start through now (includes baseline snapshot)
        since = self.t_start - 5_000_000
        events = self.store.fetch_events(since_us=since, limit=20000)
        with open(self.run_dir / "events.jsonl", "w", encoding="utf-8") as f:
            for e in events:
                f.write(json_dumps(e) + "\n")
        # probes csv
        try:
            with open(self.run_dir / "probes.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f); w.writerow(["ts_us", "ts_local", "target", "result", "status_code", "elapsed_ms", "body_match", "error_kind", "event_id"])
                for e in events:
                    if e["kind"] == "probe.result":
                        p = e["payload"]
                        w.writerow([e["ts_us"], local_time(e["ts_us"], self.cfg["display"]["timezone"]), p.get("target"), p.get("result"), p.get("status_code"), p.get("elapsed_ms"), p.get("body_match"), p.get("error_kind"), e["event_id"]])
        except Exception:
            pass
        # incidents in this run (all, detail)
        incs_all = self.incidents_since()
        incs_detail: list[dict[str, Any]] = []
        for i in incs_all:
            d = self.get_incident_detail(i["incident_id"])
            incs_detail.append({
                "incident_id": d.get("incident_id"), "domain": d.get("domain"), "target": d.get("target"),
                "kind": d.get("kind"), "title": d.get("title"), "status": d.get("status"),
                "opened_us": d.get("opened_us"), "detected_us": d.get("detected_us"), "resolved_us": d.get("resolved_us"),
                "revision": d.get("revision"), "summary": d.get("summary"),
                "candidates": [{k: c.get(k) for k in ("rank", "candidate", "score", "max_score", "classification", "runtime_evidence", "summary", "counter_evidence", "missing_evidence", "reasons")} for c in d.get("candidates", [])],
            })
        try:
            ov = derive_overview(self.store, self.cfg)
        except Exception:
            ov = {}
        actual = {
            "captured_at_us": end_us, "elapsed_s": round((end_us - self.started_us) / 1e6, 3),
            "observations": self.observations, "incidents": incs_detail,
            "direct_checks": self.direct_checks[-20:],
            "config_state": ov.get("config_state"), "config_state_label": ov.get("config_state_label"),
            "disk": ov.get("disk"), "running": ov.get("running"), "business": ov.get("business"),
            "latest_probes": ov.get("probes"), "collector": ov.get("collector"),
            "cleanup": self.cleanup_info,
        }
        with open(self.run_dir / "actual.json", "w", encoding="utf-8") as f:
            json.dump(actual, f, ensure_ascii=False, indent=2, default=str)
        with open(self.run_dir / "environment.json", "w", encoding="utf-8") as f:
            json.dump(self.env_info, f, ensure_ascii=False, indent=2)
        expected = {"case": self.case, "repeat": self.repeat, "run_id": self.run_id, **SCENARIO_META[self.case],
                    "note": "standard answer — used only by acceptance assertions, never passed to analyzer"}
        with open(self.run_dir / "expected.json", "w", encoding="utf-8") as f:
            json.dump(expected, f, ensure_ascii=False, indent=2)
        assertions = list(self.assertions) + [{"name": "cleanup_ok", "ok": bool(cleanup_ok), "expected": True, "actual": bool(cleanup_ok), "detail": "; ".join(self.cleanup_info.get("errors", []))}]
        with open(self.run_dir / "assertions.json", "w", encoding="utf-8") as f:
            json.dump(assertions, f, ensure_ascii=False, indent=2)
        with open(self.run_dir / "commands.log", "w", encoding="utf-8") as f:
            f.write("\n".join(self.commands) + "\n")
        with open(self.run_dir / "expected.json", "w", encoding="utf-8") as f:
            json.dump(expected, f, ensure_ascii=False, indent=2)
        passed = sum(1 for a in assertions if a["ok"]); failed = sum(1 for a in assertions if not a["ok"])
        result = "pass" if failed == 0 and cleanup_ok and not error_trace else "fail"
        if error_trace:
            with open(self.run_dir / "error.txt", "w", encoding="utf-8") as f:
                f.write(error_trace)
        # metrics row
        top1 = None
        entry_inc = next((i for i in incs_detail if i["domain"] == "business" and i["target"] == "entry"), None)
        if entry_inc and entry_inc.get("candidates"):
            exp_top = self.expected_top_for_case()
            top1 = 1 if exp_top and entry_inc["candidates"][0]["candidate"] == exp_top else (0 if exp_top else None)
        alert_ms = recover_ms = None
        if entry_inc:
            alert_ms = round(((entry_inc["detected_us"] or entry_inc["opened_us"]) - entry_inc["opened_us"]) / 1000.0, 2)
            if entry_inc.get("resolved_us"):
                recover_ms = round((entry_inc["resolved_us"] - entry_inc["detected_us"]) / 1000.0, 2)
        row = {
            "run_id": self.run_id, "case_id": self.case, "repeat": self.repeat, "mode": self.cfg["mode"], "seed": self.seed,
            "commit": self.env_info.get("git_commit", ""), "rule_version": self.cfg["analysis"]["rule_version"],
            "expected": SCENARIO_META[self.case]["expected"], "observed": (entry_inc["candidates"][0]["candidate"] if entry_inc and entry_inc.get("candidates") else ""),
            "top1": "" if top1 is None else top1,
            "alert_ms": "" if alert_ms is None else alert_ms, "recover_ms": "" if recover_ms is None else recover_ms,
            "result": result, "cleanup": "ok" if cleanup_ok else "fail",
            "assertions_pass": passed, "assertions_fail": failed,
        }
        with open(self.run_dir / "metrics.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(row)); writer.writeheader(); writer.writerow(row)
        summary = {"run_id": self.run_id, "case": self.case, "result": result, "passed": passed, "failed": failed,
                   "cleanup": cleanup_ok, "run_dir": str(self.run_dir), "error": error_trace[-1000:] if error_trace else "",
                   "top1": top1, "alert_ms": alert_ms, "recover_ms": recover_ms, "metrics": row,
                   "assertions": assertions}
        # consistent SQLite backup + restore backups used during this run (evidence preservation)
        try:
            self.store.backup_to(str(self.run_dir / "db.sqlite3"))
        except Exception:
            pass
        try:
            rb = Path(self.cfg["paths"]["state_dir"]) / "restore-backups"
            if rb.exists():
                outdir = self.run_dir / "restore-backups"; outdir.mkdir(exist_ok=True)
                cutoff = self.started_us / 1e6 - 2.0
                for backup_file in rb.iterdir():
                    try:
                        if backup_file.is_file() and backup_file.stat().st_mtime >= cutoff:
                            dst = outdir / backup_file.name
                            shutil.copy2(backup_file, dst)
                            os.chmod(dst, 0o644)  # backups are config copies (no secrets); readable for artifact export
                    except OSError:
                        pass
        except Exception:
            pass
        with open(self.run_dir / "run.json", "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2, default=str)
        self.store.close()
        return summary

    def expected_top_for_case(self):
        return {"S03": "listen_port_changed", "S06": "upstream_changed", "S07": "backend_stopped",
                "S08": "static_permission_changed", "S09": "backend_stopped", "S14": "backend_stopped",
                "S15": "nginx_stopped", "S16": "static_content_changed"}.get(self.case)


def _mem_total_kib():
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal:"):
                return int(line.split()[1])
    except Exception:
        pass
    return None


def _git_commit() -> str:
    try:
        r = _run(["git", "-c", f"safe.directory={REPO_ROOT}", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"], timeout=5)
        return (r["stdout"] or "").strip()
    except Exception:
        return ""


# ======================================================================================
# Scenario implementations
# ======================================================================================
def _snapshot_diff_info(ctx: ScenarioContext, snap: dict) -> dict:
    return {"snapshot_id": snap["snapshot_id"], "previous_id": snap.get("previous_id"), "state": snap["state"],
            "sha256": snap.get("sha256"), "mode": snap.get("mode"), "uid": snap.get("uid"), "gid": snap.get("gid")}


def _config_changed_event(ctx: ScenarioContext, since_us: int, timeout=6.0) -> dict:
    return ctx.wait_events(lambda e: e["kind"] == "config.changed", since_us=since_us, timeout=timeout)


def _business_incident_for(ctx: ScenarioContext, target: str, timeout=10.0, since_us=None):
    return ctx.wait_incident(lambda i: i["domain"] == "business" and i["target"] == target, since_us=since_us, timeout=timeout)


def _assert_top(ctx: ScenarioContext, inc_id: str, expected_candidate: str, expected_score: int | None = 100):
    d = ctx.get_incident_detail(inc_id)
    cands = d.get("candidates", [])
    top = cands[0] if cands else None
    ctx.add_assert("top_candidate_is_" + expected_candidate, top is not None and top["candidate"] == expected_candidate,
                   expected_candidate, top["candidate"] if top else None,
                   f"score={top['score'] if top else None}")
    if expected_score is not None and top is not None:
        ctx.add_assert("top_score_exact", top["score"] == expected_score, expected_score, top["score"])
    if top is not None:
        ctx.add_assert("top_is_strong_with_runtime_evidence", top["classification"] == "strong" and bool(top["runtime_evidence"]),
                       "strong + runtime_evidence", f"{top['classification']} runtime={top['runtime_evidence']}")
        ctx.add_assert("top_has_no_counter_evidence", not top.get("counter_evidence"), [], top.get("counter_evidence"))
    return d


def _assert_audit_identity(ctx: ScenarioContext, since_us: int, path_substr: str = "nginx.conf"):
    def find():
        evs = ctx.store.fetch_events(since_us=since_us, source="audit", limit=2000)
        hits = []
        for e in evs:
            p = e["payload"]
            names = [str(x.get("name", "")) for x in p.get("paths") or []]
            if any(path_substr in n for n in names) and p.get("euid") is not None:
                hits.append(e)
        return hits[-1] if hits else False
    try:
        ev = ctx.wait("audit identity event", find, timeout=6.0, interval=0.1)
    except ScenarioTimeout:
        ctx.add_assert("audit_identity_present", False, True, "no audit event matched path", path_substr)
        return None
    p = ev["payload"]
    ctx.add_assert("audit_identity_auid_known", p.get("auid") is not None, "auid non-null", p.get("auid"))
    ctx.add_assert("audit_identity_euid_root", p.get("euid") == 0, 0, p.get("euid"))
    ctx.add_assert("audit_identity_exe_python", "python" in (p.get("exe") or ""), "python*", p.get("exe"))
    ctx.note("audit_identity", {k: p.get(k) for k in ("auid", "euid", "exe", "comm", "pid", "syscall_name", "paths", "audit_serial")})
    return ev


def _stable_health(ctx: ScenarioContext, timeout=8.0):
    def pred():
        return ctx.direct("entry")["result"] == "ok" and ctx.direct("static")["result"] == "ok" and ctx.direct("backend")["result"] == "ok"
    return ctx.wait("direct stable health", pred, timeout=timeout, interval=0.2)


# ---------------------------------------------------------------- S01
def scenario_S01(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    prev_snap = ctx.baseline_snapshot_id
    before_count = int(ctx.store.conn.execute("SELECT COUNT(*) FROM snapshots WHERE role='config'").fetchone()[0])
    before_events = int(ctx.store.conn.execute("SELECT COUNT(*) FROM events WHERE kind='config.changed'").fetchone()[0])
    # rewrite identical content atomically (only mtime changes)
    ctx.write_config(ctx.baseline_text, atomic=True)
    time.sleep(2.6)  # give collector 2+ sample cycles
    after_count = int(ctx.store.conn.execute("SELECT COUNT(*) FROM snapshots WHERE role='config'").fetchone()[0])
    after_events = int(ctx.store.conn.execute("SELECT COUNT(*) FROM events WHERE kind='config.changed'").fetchone()[0])
    latest = ctx.latest_snapshot(role="config")
    ctx.add_assert("no_duplicate_config_version", after_count == before_count and latest["snapshot_id"] == prev_snap,
                   {"count": before_count, "latest": prev_snap}, {"count": after_count, "latest": latest["snapshot_id"]})
    ctx.add_assert("no_new_config_changed_event", after_events == before_events, before_events, after_events)
    ctx.add_assert("entry_healthy_after_rewrite", ctx.direct("entry")["result"] == "ok", "ok", ctx.direct("entry")["result"])
    incs = ctx.incidents_since()
    ctx.add_assert("no_incident_opened", len(incs) == 0, 0, len(incs))
    ctx.note("config_snapshots_before", before_count); ctx.note("config_snapshots_after", after_count)


# ---------------------------------------------------------------- S02
def scenario_S02(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    prev_snap = ctx.latest_snapshot(role="config")
    before_gen = ctx.nginx_gen()
    v2 = ctx.config_listen_port(listen_port=ctx.cfg["service"]["candidate_port"])
    ctx.write_config(v2, atomic=True)
    new_snap = ctx.wait_new_snapshot(prev_snap["snapshot_id"], timeout=6.0)
    ev = _config_changed_event(ctx, since_us=ctx.t_start)
    sem = (ev["payload"] or {}).get("semantic_diff") or {}
    ctx.add_assert("new_disk_version_created", new_snap["snapshot_id"] != prev_snap["snapshot_id"], "new snapshot", new_snap["snapshot_id"])
    ctx.add_assert("listen_diff_recorded", sem.get("listen_changed") is True and sem.get("listen_before") == [ctx.cfg["service"]["expected_port"]] and sem.get("listen_after") == [ctx.cfg["service"]["candidate_port"]], "listen 18080→18081", sem)
    ctx.add_assert("content_changed_flag", (ev["payload"] or {}).get("content_changed") is True, True, (ev["payload"] or {}).get("content_changed"))
    # wait for audit identity
    _assert_audit_identity(ctx, ctx.t_start)
    # ensure no reload occurred and old runtime remains healthy
    time.sleep(2.4)
    after_gen = ctx.nginx_gen()
    ctx.add_assert("no_worker_generation_change_without_reload", after_gen == before_gen, before_gen[:40], after_gen[:40])
    ctx.add_assert("expected_entry_still_ok", ctx.direct("entry")["result"] == "ok", "ok", ctx.direct("entry")["result"])
    ctx.add_assert("static_still_ok", ctx.direct("static")["result"] == "ok", "ok", ctx.direct("static")["result"])
    cand = ctx.direct("candidate")
    ctx.add_assert("candidate_entry_not_listening", cand["result"] != "ok", "not ok", cand["result"])
    ports = collect_ports([ctx.cfg["service"]["expected_port"], ctx.cfg["service"]["candidate_port"]])
    ctx.add_assert("old_port_still_listened_new_port_absent", bool(ports.get(str(ctx.cfg["service"]["expected_port"]))) and not ports.get(str(ctx.cfg["service"]["candidate_port"])), "18080 held by nginx, 18081 absent", ports)
    incs = ctx.incidents_since()
    ctx.add_assert("no_business_incident_for_unapplied_change", not [i for i in incs if i["domain"] == "business"], [], [i["incident_id"] for i in incs])
    ctx.add_assert("no_publish_incident", not [i for i in incs if i["domain"] == "publish"], [], [i["incident_id"] for i in incs])
    ov = derive_overview(ctx.store, ctx.cfg)
    ctx.add_assert("overview_modified_unapplied", ov["config_state"] == "modified_unapplied", "modified_unapplied", f"{ov['config_state']} / {ov['config_state_label']}")
    ctx.add_assert("running_version_still_baseline", ov["running"]["sha256"] == ctx.baseline_sha and ov["disk"]["sha256"] != ctx.baseline_sha, "running=baseline, disk=new", {"running": (ov["running"]["sha256"] or "")[:12], "disk": (ov["disk"]["sha256"] or "")[:12]})
    ctx.note("new_snapshot", _snapshot_diff_info(ctx, new_snap))
    ctx.note("overview_config_state", ov["config_state"])


# ---------------------------------------------------------------- S03
def scenario_S03(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    prev_snap = ctx.latest_snapshot(role="config")
    old_gen = ctx.nginx_gen()
    baseline_snap_id = ctx.baseline_snapshot_id
    v2 = ctx.config_listen_port(listen_port=ctx.cfg["service"]["candidate_port"])
    ctx.write_config(v2, atomic=True)
    new_snap = ctx.wait_new_snapshot(prev_snap["snapshot_id"], timeout=6.0)
    _config_changed_event(ctx, since_us=ctx.t_start)
    _assert_audit_identity(ctx, ctx.t_start)
    ck = ctx.action_check()
    ctx.add_assert("check_passed_before_reload", ck["action"]["ok"] and ck["action"]["rc"] == 0, {"rc": 0}, {"rc": ck["action"]["rc"], "stderr": ck["action"]["stderr_tail"][:120]})
    rl = ctx.action_reload()
    ctx.add_assert("reload_signal_sent", rl["action"]["ok"] and rl["action"]["rc"] == 0, {"rc": 0}, {"rc": rl["action"]["rc"]})
    ctx.wait("new ngix worker generation after reload", lambda: ctx.nginx_gen() != old_gen, timeout=6.0, interval=0.1)
    cand_ok = ctx.wait_probe("candidate", lambda p: p.get("result") == "ok", since_us=ctx.t_start, timeout=8.0)
    ctx.add_assert("candidate_entry_returns_expected_body", cand_ok["payload"].get("status_code") == 200 and cand_ok["payload"].get("body_match") is True, {"status": 200, "body_match": True}, {"status": cand_ok["payload"].get("status_code"), "body_match": cand_ok["payload"].get("body_match")})
    inc = _business_incident_for(ctx, "entry", timeout=12.0)
    # wait until analysis has populated the complete evidence set for this incident
    d = _wait_diagnosis(ctx, inc["incident_id"], "listen_port_changed", 100, ["service_match", "field_match", "activation", "independent_evidence", "time_proximity"])
    d = _assert_top(ctx, inc["incident_id"], "listen_port_changed", 100)
    top = d["candidates"][0]; rules = {r["rule_id"] for r in top["reasons"]}
    ctx.add_assert("listen_evidence_rule_set", {"service_match", "field_match", "activation", "independent_evidence", "time_proximity"} <= rules, ["service_match", "field_match", "activation", "independent_evidence", "time_proximity"], sorted(rules))
    ctx.add_assert("no_counter_evidence_for_listen", not top.get("counter_evidence"), [], top.get("counter_evidence"))
    ctx.add_assert("audit_not_missing", "audit" not in (inc.get("summary") or {}).get("missing_sources", []), "audit present", inc.get("summary", {}).get("missing_sources"))
    # independent direct ground truth
    time.sleep(1.2)
    d_entry = ctx.direct("entry"); d_cand = ctx.direct("candidate"); d_back = ctx.direct("backend")
    ctx.add_assert("direct_old_entry_fails", d_entry["result"] != "ok", "not ok", d_entry["result"])
    ctx.add_assert("direct_candidate_entry_ok", d_cand["result"] == "ok", "ok", d_cand["result"])
    ctx.add_assert("direct_backend_ok", d_back["result"] == "ok", "ok", d_back["result"])
    ports = collect_ports([ctx.cfg["service"]["expected_port"], ctx.cfg["service"]["candidate_port"]])
    exp_ports = str(ctx.cfg["service"]["expected_port"]); cand_ports = str(ctx.cfg["service"]["candidate_port"])
    ctx.add_assert("old_port_18080_closed", not ports.get(exp_ports), [], ports.get(exp_ports))
    ctx.add_assert("new_port_18081_held_by_nginx", any(str(x.get("comm", "")).startswith("nginx") for x in ports.get(cand_ports, [])), "nginx", ports.get(cand_ports))
    # verify static path also reflects old-port loss (same nginx server)
    ctx.note("entry_incident_id", inc["incident_id"])
    ctx.note("entry_incident_top", {"candidate": top["candidate"], "score": top["score"], "classification": top["classification"], "rules": sorted(rules), "reasons": top["reasons"]})
    ctx.note("snapshot_new", _snapshot_diff_info(ctx, new_snap))
    # explicit recovery using guarded CLI path, then verify baseline restored + incident resolved
    preview = restore(ctx.store, ctx.cfg, baseline_snap_id, dry_run=True)
    ctx.add_assert("restore_preview_ok", preview.get("stage") == "preview" and not preview["plan"]["unchanged"], "preview", preview.get("stage"))
    res = restore(ctx.store, ctx.cfg, baseline_snap_id, confirm=True, actor="scenario:S03")
    ctx.log(f"S03 restore stage={res.get('stage')} ok={res.get('ok')} action={res.get('action_id')} event={res.get('event_id')}")
    ctx.add_assert("guarded_restore_applied", res.get("stage") == "applied" and res.get("ok") is True and res["details"].get("applied_verified") is True, "applied+verified", {"stage": res.get("stage"), "applied_verified": res["details"].get("applied_verified")})
    ctx.add_assert("config_sha_back_to_baseline", ctx.current_config_sha() == ctx.baseline_sha, ctx.baseline_sha, ctx.current_config_sha())
    ctx.wait("entry incident resolved after recovery", lambda: ctx.require_incident(inc["incident_id"])["status"] == "resolved", timeout=12.0, interval=0.15)
    ctx.add_assert("entry_incident_resolved", ctx.require_incident(inc["incident_id"])["status"] == "resolved", "resolved", ctx.require_incident(inc["incident_id"])["status"])
    ctx.wait("entry healthy 3+ after restore", lambda: ctx._recent_ok("entry", 3) and ctx.direct("entry")["result"] == "ok", timeout=12.0, interval=0.2)
    ctx.add_assert("health_restored_after_restore", ctx.direct("entry")["result"] == "ok" and ctx.direct("static")["result"] == "ok", "ok", {"entry": ctx.direct("entry")["result"], "static": ctx.direct("static")["result"]})
    ov = derive_overview(ctx.store, ctx.cfg)
    ctx.add_assert("overview_in_sync_after_restore", ov["config_state"] in ("applied", "baseline") and ov["running"]["sha256"] == ctx.baseline_sha, "applied/baseline with baseline sha", {"config_state": ov["config_state"], "running": (ov["running"]["sha256"] or "")[:12]})
    ctx.note("restore_result", {"stage": res.get("stage"), "action_id": res.get("action_id"), "applied_verified": res["details"].get("applied_verified")})


# ---------------------------------------------------------------- S04
def scenario_S04(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    old_gen = ctx.nginx_gen()
    prev_snap = ctx.latest_snapshot(role="config")
    bad = ctx.baseline_text.replace("worker_processes 1;", "worker_processes 1;\nthis_directive_is_not_valid;")
    ctx.write_config(bad, atomic=True)
    new_snap = ctx.wait_new_snapshot(prev_snap["snapshot_id"], timeout=6.0)
    ctx.add_assert("bad_config_snapshot_created", new_snap["state"] == "present" and new_snap["sha256"] != ctx.baseline_sha, "new bad content snapshot", {"id": new_snap["snapshot_id"], "sha": (new_snap.get("sha256") or "")[:12]})
    _assert_audit_identity(ctx, ctx.t_start)
    time.sleep(0.6)
    ck = ctx.action_check()
    ctx.add_assert("nginx_t_fails", ck["action"]["rc"] != 0 and ck["action"]["ok"] is False, "rc != 0", {"rc": ck["action"]["rc"], "stderr": ck["action"]["stderr_tail"][:200]})
    ctx.add_assert("error_excerpt_present", "unknown directive" in (ck["action"]["stderr_tail"] + ck["action"]["stdout_tail"]).lower() or "emerg" in (ck["action"]["stderr_tail"] + ck["action"]["stdout_tail"]).lower(), "nginx emerg/unknown directive", (ck["action"]["stderr_tail"] + ck["action"]["stdout_tail"])[:200])
    # no reload was requested; old worker generation & health must remain
    time.sleep(1.6)
    ctx.add_assert("no_reload_no_worker_change", ctx.nginx_gen() == old_gen, old_gen[:32], ctx.nginx_gen()[:32])
    ctx.add_assert("old_entry_still_ok", ctx.direct("entry")["result"] == "ok" and ctx.direct("static")["result"] == "ok", "ok", {"entry": ctx.direct("entry")["result"], "static": ctx.direct("static")["result"]})
    ctx.add_assert("candidate_not_listening", ctx.direct("candidate")["result"] != "ok", "not ok", ctx.direct("candidate")["result"])
    pub = ctx.wait_incident(lambda i: i["domain"] == "publish" and i["kind"] == "config_check_failed", since_us=ctx.t_start, timeout=8.0)
    ctx.wait("check incident candidates", lambda: bool(ctx.get_incident_detail(pub["incident_id"]).get("candidates")), timeout=5.0, interval=0.15)
    _assert_top(ctx, pub["incident_id"], "invalid_configuration", 100)
    ctx.add_assert("check_failure_is_publish_domain", pub["domain"] == "publish" and pub["status"] == "open", "publish/open", {"domain": pub["domain"], "status": pub["status"]})
    incs = ctx.incidents_since()
    ctx.add_assert("no_business_incident_for_check_failure", not [i for i in incs if i["domain"] == "business"], [], [i["incident_id"] for i in incs])
    ov = derive_overview(ctx.store, ctx.cfg)
    ctx.add_assert("overview_check_failed", ov["config_state"] == "check_failed", "check_failed", f"{ov['config_state']} / {ov['config_state_label']}")
    ctx.note("pub_incident_id", pub["incident_id"]); ctx.note("check_result", {"rc": ck["action"]["rc"], "stderr": ck["action"]["stderr_tail"][:300]}); ctx.note("snapshot_bad", _snapshot_diff_info(ctx, new_snap))
    # restore baseline from invalid disk state; check incident should resolve after applied reload
    res = restore(ctx.store, ctx.cfg, ctx.baseline_snapshot_id, confirm=True, actor="scenario:S04")
    ctx.add_assert("restore_from_invalid_disk_applied", res.get("stage") == "applied" and res.get("ok") is True, "applied", {"stage": res.get("stage"), "details": {k: res["details"].get(k) for k in ("result", "candidate_check")}})
    ctx.add_assert("config_back_to_baseline", ctx.read_config() == ctx.baseline_text, True, ctx.read_config() == ctx.baseline_text)
    ctx.wait("publish incident resolved after restore", lambda: ctx.require_incident(pub["incident_id"])["status"] == "resolved", timeout=12.0, interval=0.15)
    ctx.add_assert("publish_incident_resolved", ctx.require_incident(pub["incident_id"])["status"] == "resolved", "resolved", ctx.require_incident(pub["incident_id"])["status"])
    ctx.wait("entry healthy after restoring from bad config", lambda: ctx.direct("entry")["result"] == "ok" and ctx._recent_ok("entry", 2), timeout=10.0, interval=0.2)
    ctx.add_assert("health_after_restore", ctx.direct("entry")["result"] == "ok", "ok", ctx.direct("entry")["result"])
    ctx.note("restore_result", {"stage": res.get("stage"), "action_id": res.get("action_id")})


# ---------------------------------------------------------------- S05
def scenario_S05(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    old_gen = ctx.nginx_gen()
    holder = ctx.start_port_holder()
    ctx.add_assert("port_holder_ready_on_18081", holder.get("port") == ctx.cfg["service"]["candidate_port"] and _pid_alive(holder["pid"]), "helper pid alive on 18081", {k: holder.get(k) for k in ("pid", "start_ticks", "port")})
    ctx.note("holder", {k: holder.get(k) for k in ("pid", "start_ticks", "port", "started_at")})
    prev_snap = ctx.latest_snapshot(role="config")
    v2 = ctx.config_listen_port(listen_port=ctx.cfg["service"]["candidate_port"])
    ctx.write_config(v2, atomic=True)
    new_snap = ctx.wait_new_snapshot(prev_snap["snapshot_id"], timeout=6.0)
    _assert_audit_identity(ctx, ctx.t_start)
    ck = ctx.action_check()
    ctx.add_assert("nginx_t_passes_even_though_port_occupied", ck["action"]["ok"] and ck["action"]["rc"] == 0, {"rc": 0}, {"rc": ck["action"]["rc"], "stderr": ck["action"]["stderr_tail"][:200]})
    rl = ctx.action_reload()
    ctx.add_assert("reload_signal_command_success", rl["action"]["ok"] and rl["action"]["rc"] == 0, {"rc": 0}, {"rc": rl["action"]["rc"]})
    # wait for bind failure log and publish incident
    log_ev = ctx.wait_events(lambda e: e["kind"] == "nginx.error" and ("bind_failed" in (e["payload"] or {}).get("tags", []) or "address_in_use" in (e["payload"] or {}).get("tags", [])), since_us=ctx.t_start, timeout=8.0)
    ctx.add_assert("bind_failure_log_captured", "bind_failed" in log_ev["payload"].get("tags", []), ["bind_failed"], log_ev["payload"].get("tags"))
    ctx.note("bind_error", {"ts_us": log_ev["ts_us"], "message": log_ev["payload"].get("message"), "tags": log_ev["payload"].get("tags")})
    pub = ctx.wait_incident(lambda i: i["domain"] == "publish" and i["kind"] == "publish_failed", since_us=ctx.t_start, timeout=8.0)
    # wait for the independent post-reload healthy probe to complete the bind_conflict evidence set (score 100)
    d = _wait_diagnosis(ctx, pub["incident_id"], "bind_conflict", 100, ["reload_requested", "bind_failed", "old_service_alive"], timeout=8.0)
    d = _assert_top(ctx, pub["incident_id"], "bind_conflict", 100)
    top = d["candidates"][0]; rules = {r["rule_id"] for r in top["reasons"]}
    ctx.add_assert("bind_evidence_rules_present", {"reload_requested", "bind_failed", "old_service_alive"} <= rules, ["reload_requested", "bind_failed", "old_service_alive"], sorted(rules))
    ctx.add_assert("publish_failed_is_publish_domain", pub["kind"] == "publish_failed" and pub["domain"] == "publish", "publish_failed/publish", {"kind": pub["kind"], "domain": pub["domain"]})
    # IMPORTANT real Nginx behavior: after a bind failure on SIGHUP, the master retries binding for ~a few seconds.
    # If the helper releases the port inside that retry window, Nginx can still complete the migration.
    # Hold the helper beyond Nginx's retry window (5 x 500ms) so the failed reload truly rolls back to old config.
    ctx.wait("Nginx bind retry window elapsed while holder keeps port", lambda: now_us() - rl["event"]["ts_us"] >= 4_800_000, timeout=7.0, interval=0.1)
    time.sleep(0.8)
    imps = ctx.incidents_since()
    ctx.add_assert("no_business_incident_opened", not [i for i in imps if i["domain"] == "business"], [], [(i["domain"], i["target"], i["kind"]) for i in imps])
    ctx.add_assert("old_entry_and_static_still_healthy", ctx.direct("entry")["result"] == "ok" and ctx.direct("static")["result"] == "ok", "ok", {"entry": ctx.direct("entry")["result"], "static": ctx.direct("static")["result"]})
    cand = ctx.direct("candidate")
    ctx.add_assert("candidate_port_held_not_serving_expected", cand["result"] != "ok", "not ok", cand["result"])
    ctx.add_assert("old_worker_generation_unchanged", ctx.nginx_gen() == old_gen, old_gen[:40], ctx.nginx_gen()[:40])
    ports = collect_ports([ctx.cfg["service"]["expected_port"], ctx.cfg["service"]["candidate_port"]])
    p18081 = ports.get(str(ctx.cfg["service"]["candidate_port"]), [])
    ctx.add_assert("18081_held_by_helper_not_nginx", any(x.get("pid") == holder["pid"] for x in p18081) and not any(str(x.get("comm", "")).startswith("nginx") for x in p18081), f"helper pid {holder['pid']}", p18081)
    ctx.add_assert("18080_still_held_by_nginx", any(str(x.get("comm", "")).startswith("nginx") for x in ports.get(str(ctx.cfg["service"]["expected_port"]), [])), "nginx", ports.get(str(ctx.cfg["service"]["expected_port"])))
    ov = derive_overview(ctx.store, ctx.cfg)
    ctx.add_assert("overview_publish_failed", ov["config_state"] == "publish_failed", "publish_failed", f"{ov['config_state']} / {ov['config_state_label']}")
    ctx.note("pub_incident_id", pub["incident_id"]); ctx.note("snapshot_new", _snapshot_diff_info(ctx, new_snap))
    ctx.note("nginx_retry_window_s", round((now_us() - rl["event"]["ts_us"]) / 1e6, 2))
    # cleanup: holder has been held beyond Nginx retry window; releasing it now does not migrate old config. Then restore baseline.
    killed = ctx.kill_port_holder()
    time.sleep(1.6)
    ctx.add_assert("helper_cleaned_by_identity", killed and not _pid_alive(holder["pid"]), {"killed": True, "alive": False}, {"killed": killed, "alive": _pid_alive(holder["pid"])})
    ctx.add_assert("after_holder_release_old_config_stays_and_no_business_incident", ctx.nginx_gen() == old_gen and ctx.direct("entry")["result"] == "ok" and not [i for i in ctx.incidents_since() if i["domain"] == "business"], "old gen + healthy + no business incident", {"gen_same": ctx.nginx_gen() == old_gen, "entry": ctx.direct("entry")["result"], "business": [i["incident_id"] for i in ctx.incidents_since() if i["domain"] == "business"]})
    res = restore(ctx.store, ctx.cfg, ctx.baseline_snapshot_id, confirm=True, actor="scenario:S05")
    ctx.add_assert("restore_after_bind_failure_applied", res.get("stage") == "applied" and res.get("ok") is True, "applied", {"stage": res.get("stage"), "applied_verified": res["details"].get("applied_verified")})
    ctx.wait("publish incident resolved after restore", lambda: ctx.require_incident(pub["incident_id"])["status"] == "resolved", timeout=12.0, interval=0.15)
    ctx.add_assert("publish_incident_resolved", ctx.require_incident(pub["incident_id"])["status"] == "resolved", "resolved", ctx.require_incident(pub["incident_id"])["status"])
    ctx.wait("entry healthy after restore", lambda: ctx.direct("entry")["result"] == "ok" and ctx._recent_ok("entry", 2), timeout=10.0, interval=0.2)
    ctx.add_assert("health_after_restore", ctx.direct("entry")["result"] == "ok" and ctx.direct("static")["result"] == "ok", "ok", {"entry": ctx.direct("entry")["result"], "static": ctx.direct("static")["result"]})
    ctx.note("restore_result", {"stage": res.get("stage"), "action_id": res.get("action_id")})


# ---------------------------------------------------------------- helpers for later cases
def _wait_diagnosis(ctx: ScenarioContext, incident_id: str, expected_candidate: str, expected_score: int = 100,
                    required_rules=None, timeout: float = 8.0):
    required = set(required_rules or [])
    def ready():
        d = ctx.get_incident_detail(incident_id)
        cs = d.get("candidates") or []
        if not cs:
            return False
        top = cs[0]
        if top["candidate"] != expected_candidate or top["score"] != expected_score:
            return False
        rules = {r["rule_id"] for r in top.get("reasons", [])}
        return required <= rules
    ctx.wait(f"diagnosis {expected_candidate} score={expected_score}", ready, timeout=timeout, interval=0.15)
    return ctx.get_incident_detail(incident_id)


# ---------------------------------------------------------------- S06
def scenario_S06(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    old_gen = ctx.nginx_gen()
    prev_snap = ctx.latest_snapshot(role="config")
    v = ctx.config_listen_port(backend_port=19091)
    ctx.write_config(v, atomic=True)
    new_snap = ctx.wait_new_snapshot(prev_snap["snapshot_id"], timeout=6.0)
    ev = _config_changed_event(ctx, since_us=ctx.t_start)
    sem = (ev["payload"] or {}).get("semantic_diff") or {}
    ctx.add_assert("upstream_diff_recorded", sem.get("upstream_changed") is True and sem.get("upstream_before") == ["127.0.0.1:19090"] and sem.get("upstream_after") == ["127.0.0.1:19091"], "19090→19091", sem)
    ctx.add_assert("listen_unchanged", sem.get("listen_changed") is False, False, sem.get("listen_changed"))
    _assert_audit_identity(ctx, ctx.t_start)
    ck = ctx.action_check(); ctx.add_assert("check_passes", ck["action"]["ok"], True, ck["action"]["rc"])
    rl = ctx.action_reload(); ctx.add_assert("reload_signal_sent", rl["action"]["ok"], True, rl["action"]["rc"])
    ctx.wait("new worker generation after upstream reload", lambda: ctx.nginx_gen() != old_gen, timeout=6.0, interval=0.1)
    log_ev = ctx.wait_events(lambda e: e["kind"] == "nginx.error" and "upstream_connect_failed" in (e["payload"] or {}).get("tags", []), since_us=ctx.t_start, timeout=10.0)
    ctx.add_assert("upstream_connect_failed_log", "19091" in (log_ev["payload"].get("upstream") or "") or "19091" in (log_ev["payload"].get("message") or ""), "log mentions 19091", {"upstream": log_ev["payload"].get("upstream"), "message": (log_ev["payload"].get("message") or "")[:200]})
    inc = _business_incident_for(ctx, "entry", timeout=12.0)
    d = _wait_diagnosis(ctx, inc["incident_id"], "upstream_changed", 100, ["service_match", "field_match", "activation", "independent_evidence", "time_proximity"])
    d = _assert_top(ctx, inc["incident_id"], "upstream_changed", 100)
    top = d["candidates"][0]
    ctx.add_assert("independent_evidence_is_upstream_log_or_backend_ok", any(r["rule_id"] == "independent_evidence" for r in top["reasons"]), "independent_evidence", [r["rule_id"] for r in top["reasons"]])
    ctx.add_assert("backend_stopped_not_generated", not any(c["candidate"] == "backend_stopped" for c in d["candidates"]), "absent", [c["candidate"] for c in d["candidates"]])
    time.sleep(1.2)
    de = ctx.direct("entry"); db = ctx.direct("backend"); ds = ctx.direct("static")
    ctx.add_assert("direct_proxy_fails_502", de["result"] in ("http_error", "body_mismatch", "error") and (de["status_code"] == 502 or de["status_code"] == 503), "HTTP 502/503", {"result": de["result"], "status": de["status_code"], "error_kind": de["error_kind"]})
    ctx.add_assert("backend_direct_still_ok", db["result"] == "ok", "ok", db["result"])
    ctx.add_assert("static_still_ok", ds["result"] == "ok", "ok", ds["result"])
    ports = collect_ports([ctx.cfg["service"]["expected_port"], ctx.cfg["service"]["backend_port"], 19091])
    ctx.add_assert("18080_still_nginx_and_19090_backend_alive", bool(ports.get("18080")) and bool(ports.get("19090")), "both open", ports)
    ctx.add_assert("19091_not_listening", not ports.get("19091"), [], ports.get("19091"))
    ctx.add_assert("no_publish_incident", not [i for i in ctx.incidents_since() if i["domain"] == "publish"], [], [i["incident_id"] for i in ctx.incidents_since() if i["domain"] == "publish"])
    ctx.note("entry_incident_id", inc["incident_id"]); ctx.note("top", {"candidate": top["candidate"], "score": top["score"], "rules": sorted({r["rule_id"] for r in top["reasons"]})}); ctx.note("upstream_log", log_ev["payload"].get("upstream")); ctx.note("snapshot_new", _snapshot_diff_info(ctx, new_snap))
    res = restore(ctx.store, ctx.cfg, ctx.baseline_snapshot_id, confirm=True, actor="scenario:S06")
    ctx.add_assert("restore_applied", res.get("stage") == "applied" and res["details"].get("applied_verified") is True, "applied", res.get("stage"))
    ctx.wait("entry incident resolved after restore", lambda: ctx.require_incident(inc["incident_id"])["status"] == "resolved", timeout=12.0, interval=0.15)
    ctx.wait("entry healthy after restore", lambda: ctx.direct("entry")["result"] == "ok" and ctx._recent_ok("entry", 2), timeout=10.0, interval=0.2)
    ctx.add_assert("incident_resolved_and_healthy", ctx.require_incident(inc["incident_id"])["status"] == "resolved" and ctx.direct("entry")["result"] == "ok", "resolved+healthy", {"status": ctx.require_incident(inc["incident_id"])["status"], "entry": ctx.direct("entry")["result"]})


# ---------------------------------------------------------------- S07
def scenario_S07(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    old_gen = ctx.nginx_gen()
    cfg_count_before = int(ctx.store.conn.execute("SELECT COUNT(*) FROM snapshots WHERE role='config'").fetchone()[0])
    ctx.stop_backend()
    stop_ev = ctx.wait_events(lambda e: e["kind"] == "service.state" and e["service"] == ctx.cfg["service"]["backend_id"] and (e["payload"] or {}).get("active_state") in ("inactive", "failed"), since_us=ctx.t_start, timeout=8.0)
    ctx.add_assert("backend_inactive_state_observed", stop_ev["payload"].get("active_state") in ("inactive", "failed") and stop_ev["payload"].get("previous_active_state") == "active", "active→inactive", {"prev": stop_ev["payload"].get("previous_active_state"), "now": stop_ev["payload"].get("active_state")})
    inc = _business_incident_for(ctx, "entry", timeout=12.0)
    d = _wait_diagnosis(ctx, inc["incident_id"], "backend_stopped", 100, ["service_match", "field_match", "activation", "independent_evidence", "time_proximity"])
    d = _assert_top(ctx, inc["incident_id"], "backend_stopped", 100)
    top = d["candidates"][0]
    ctx.add_assert("backend_candidate_only", [c["candidate"] for c in d["candidates"]] == ["backend_stopped"], ["backend_stopped"], [c["candidate"] for c in d["candidates"]])
    time.sleep(1.3)
    de = ctx.direct("entry"); db = ctx.direct("backend"); ds = ctx.direct("static")
    ctx.add_assert("proxy_entry_fails", de["result"] != "ok" and de["status_code"] == 502, "HTTP 502", {"result": de["result"], "status": de["status_code"]})
    ctx.add_assert("backend_direct_refused", db["result"] == "conn_refused", "conn_refused", {"result": db["result"], "error_kind": db["error_kind"]})
    ctx.add_assert("static_still_ok", ds["result"] == "ok", "ok", ds["result"])
    ctx.add_assert("nginx_worker_unchanged", ctx.nginx_gen() == old_gen, old_gen[:40], ctx.nginx_gen()[:40])
    ctx.add_assert("no_config_version_created", int(ctx.store.conn.execute("SELECT COUNT(*) FROM snapshots WHERE role='config'").fetchone()[0]) == cfg_count_before, cfg_count_before, int(ctx.store.conn.execute("SELECT COUNT(*) FROM snapshots WHERE role='config'").fetchone()[0]))
    ctx.add_assert("no_config_changed_event", not ctx.store.fetch_events(since_us=ctx.t_start, kind="config.changed"), [], [e["event_id"] for e in ctx.store.fetch_events(since_us=ctx.t_start, kind="config.changed")])
    ports = collect_ports([ctx.cfg["service"]["backend_port"], ctx.cfg["service"]["expected_port"]])
    ctx.add_assert("backend_port_19090_closed", not ports.get("19090"), [], ports.get("19090"))
    ctx.add_assert("entry_port_still_nginx", bool(ports.get("18080")), "open", ports.get("18080"))
    ctx.add_assert("no_publish_incident", not [i for i in ctx.incidents_since() if i["domain"] == "publish"], [], [i["incident_id"] for i in ctx.incidents_since() if i["domain"] == "publish"])
    ctx.note("entry_incident_id", inc["incident_id"]); ctx.note("backend_stop_event", {k: stop_ev["payload"].get(k) for k in ("previous_active_state", "active_state", "main_pid", "changed_fields")}); ctx.note("top", {"candidate": top["candidate"], "score": top["score"], "rules": sorted({r["rule_id"] for r in top["reasons"]})})
    ctx.start_backend()
    ctx.wait("backend active state observed", lambda: any((e["payload"] or {}).get("service") == ctx.cfg["service"]["backend_id"] and (e["payload"] or {}).get("active_state") == "active" for e in ctx.store.fetch_events(since_us=ctx.t_start, kind="service.state", limit=500)), timeout=8.0, interval=0.15)
    ctx.wait("entry incident resolved after backend restart", lambda: ctx.require_incident(inc["incident_id"])["status"] == "resolved", timeout=14.0, interval=0.15)
    ctx.wait("entry healthy after backend restart", lambda: ctx.direct("entry")["result"] == "ok" and ctx._recent_ok("entry", 2), timeout=10.0, interval=0.2)
    ctx.add_assert("incident_resolved_after_backend_restart", ctx.require_incident(inc["incident_id"])["status"] == "resolved" and ctx.direct("entry")["result"] == "ok" and ctx.direct("backend")["result"] == "ok", "resolved+healthy", {"status": ctx.require_incident(inc["incident_id"])["status"], "entry": ctx.direct("entry")["result"], "backend": ctx.direct("backend")["result"]})


# ---------------------------------------------------------------- S08
def scenario_S08(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    old_gen = ctx.nginx_gen()
    static_before = ctx.latest_snapshot(role="static")
    cfg_before = ctx.latest_snapshot(role="config")
    ctx.chmod_static(0o600)
    new_static = ctx.wait_new_snapshot(static_before["snapshot_id"], role="static", timeout=6.0)
    ev = ctx.wait_events(lambda e: e["kind"] == "static.changed", since_us=ctx.t_start, timeout=6.0)
    ctx.add_assert("new_static_snapshot_mode_600", new_static["mode"] == 0o600 and new_static["sha256"] == static_before["sha256"], {"mode": "0600", "same_content": True}, {"mode": _octal(new_static.get("mode")), "same_content": new_static.get("sha256") == static_before.get("sha256")})
    ctx.add_assert("metadata_changes_mode_recorded", "mode" in ((ev["payload"] or {}).get("metadata_changes") or []), ["mode"], (ev["payload"] or {}).get("metadata_changes"))
    ctx.add_assert("content_unchanged_flag", (ev["payload"] or {}).get("content_changed") is False, False, (ev["payload"] or {}).get("content_changed"))
    ctx.add_assert("config_snapshot_unchanged", ctx.latest_snapshot(role="config")["snapshot_id"] == cfg_before["snapshot_id"], cfg_before["snapshot_id"], ctx.latest_snapshot(role="config")["snapshot_id"])
    log_ev = ctx.wait_events(lambda e: e["kind"] == "nginx.error" and "permission_denied" in (e["payload"] or {}).get("tags", []), since_us=ctx.t_start, timeout=10.0)
    ctx.add_assert("permission_denied_log_captured", "check.txt" in (log_ev["payload"].get("path") or "") or "check.txt" in (log_ev["payload"].get("message") or ""), "check.txt", {"path": log_ev["payload"].get("path"), "message": (log_ev["payload"].get("message") or "")[:180]})
    _assert_audit_identity(ctx, ctx.t_start, path_substr="check.txt")
    inc = _business_incident_for(ctx, "static", timeout=12.0)
    d = _wait_diagnosis(ctx, inc["incident_id"], "static_permission_changed", 100, ["service_match", "field_match", "activation", "independent_evidence", "time_proximity"])
    d = _assert_top(ctx, inc["incident_id"], "static_permission_changed", 100)
    top = d["candidates"][0]
    ctx.add_assert("no_entry_or_config_candidate", not any(c["candidate"] in ("listen_port_changed", "upstream_changed", "backend_stopped", "config_changed_unrelated") for c in d["candidates"]), "only static permission", [c["candidate"] for c in d["candidates"]])
    time.sleep(1.2)
    de = ctx.direct("entry"); ds = ctx.direct("static")
    ctx.add_assert("entry_still_healthy", de["result"] == "ok", "ok", de["result"])
    ctx.add_assert("static_direct_403", ds["result"] == "http_error" and ds["status_code"] == 403, {"result": "http_error", "status": 403}, {"result": ds["result"], "status": ds["status_code"], "error_kind": ds["error_kind"]})
    ctx.add_assert("nginx_worker_unchanged_no_reload_required", ctx.nginx_gen() == old_gen, old_gen[:40], ctx.nginx_gen()[:40])
    ctx.add_assert("no_entry_incident", not [i for i in ctx.incidents_since() if i["domain"] == "business" and i["target"] == "entry"], [], [i["incident_id"] for i in ctx.incidents_since() if i["domain"] == "business" and i["target"] == "entry"])
    ctx.add_assert("no_publish_incident", not [i for i in ctx.incidents_since() if i["domain"] == "publish"], [], [i["incident_id"] for i in ctx.incidents_since() if i["domain"] == "publish"])
    ctx.note("static_incident_id", inc["incident_id"]); ctx.note("top", {"candidate": top["candidate"], "score": top["score"], "rules": sorted({r["rule_id"] for r in top["reasons"]})}); ctx.note("permission_log", {"path": log_ev["payload"].get("path"), "tags": log_ev["payload"].get("tags")}); ctx.note("static_snapshot_before_after", {"before": _snapshot_diff_info(ctx, static_before), "after": _snapshot_diff_info(ctx, new_static)})
    # restore baseline static snapshot through the guarded CLI path (role=static: atomic replace + sha/metadata verify, no reload)
    rst = restore(ctx.store, ctx.cfg, static_before["snapshot_id"], confirm=True, actor="scenario:S08")
    rd = rst.get("details") or {}
    ctx.add_assert("static_restore_via_cli_applied", rst.get("stage") == "applied" and rst.get("ok") is True and rd.get("role") == "static" and rd.get("applied_verified") is True,
                   {"stage": "applied", "role": "static", "verified": True},
                   {"stage": rst.get("stage"), "role": rd.get("role"), "verified": rd.get("applied_verified"), "new_mode": rd.get("new_mode"), "new_uid": rd.get("new_uid"), "new_gid": rd.get("new_gid")})
    ctx.note("static_restore_result", {"stage": rst.get("stage"), "action_id": rst.get("action_id"), "event_id": rst.get("event_id"), "role": rd.get("role"), "applied_verified": rd.get("applied_verified"), "new_mode": _octal(rd.get("new_mode")), "candidate_check": rd.get("candidate_check"), "backup": rd.get("backup")})
    ctx.wait("static incident resolved after guarded restore", lambda: ctx.require_incident(inc["incident_id"])["status"] == "resolved", timeout=14.0, interval=0.15)
    ctx.wait("static direct ok after restoring snapshot", lambda: ctx.direct("static")["result"] == "ok" and ctx._recent_ok("static", 2), timeout=10.0, interval=0.2)
    ctx.add_assert("permission_restored_resolves_incident", ctx.require_incident(inc["incident_id"])["status"] == "resolved" and ctx.direct("static")["result"] == "ok", "resolved+ok", {"status": ctx.require_incident(inc["incident_id"])["status"], "static": ctx.direct("static")["result"]})


# ---------------------------------------------------------------- S09
def scenario_S09(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    old_gen = ctx.nginx_gen()
    prev_snap = ctx.latest_snapshot(role="config")
    note_text = "unrelated note added for S09; must not become the top cause"
    v = ctx.config_listen_port(comment=note_text)
    ctx.write_config(v, atomic=True)
    new_snap = ctx.wait_new_snapshot(prev_snap["snapshot_id"], timeout=6.0)
    ev = _config_changed_event(ctx, since_us=ctx.t_start)
    sem = (ev["payload"] or {}).get("semantic_diff") or {}
    ctx.add_assert("comment_change_is_non_semantic", sem.get("semantic_changed") is False, False, sem.get("semantic_changed"))
    ctx.add_assert("comment_content_changed", new_snap["sha256"] != ctx.baseline_sha, "new sha", (new_snap.get("sha256") or "")[:12])
    _assert_audit_identity(ctx, ctx.t_start)
    ck = ctx.action_check(); ctx.add_assert("check_passes_comment_change", ck["action"]["ok"], True, ck["action"]["rc"])
    ctx.action_reload()
    ctx.wait("worker generation changed after harmless reload", lambda: ctx.nginx_gen() != old_gen, timeout=6.0, interval=0.1)
    ctx.wait("harmless reload healthy", lambda: ctx.direct("entry")["result"] == "ok", timeout=6.0, interval=0.15)
    ctx.add_assert("no_incident_from_harmless_change", not ctx.incidents_since(), [], [i["incident_id"] for i in ctx.incidents_since()])
    # now stop backend: both a recent unrelated config change and a real runtime cause exist
    stop_marker = now_us()
    ctx.stop_backend()
    ctx.wait_events(lambda e: e["kind"] == "service.state" and e["service"] == ctx.cfg["service"]["backend_id"] and (e["payload"] or {}).get("active_state") in ("inactive", "failed"), since_us=stop_marker, timeout=8.0)
    inc = _business_incident_for(ctx, "entry", timeout=12.0)
    d = _wait_diagnosis(ctx, inc["incident_id"], "backend_stopped", 100, ["service_match", "field_match", "activation", "independent_evidence", "time_proximity"])
    d = _assert_top(ctx, inc["incident_id"], "backend_stopped", 100)
    cand_map = {c["candidate"]: c for c in d["candidates"]}
    ctx.add_assert("unrelated_config_candidate_present_but_low", "config_changed_unrelated" in cand_map, True, list(cand_map))
    if "config_changed_unrelated" in cand_map:
        low = cand_map["config_changed_unrelated"]
        ctx.add_assert("unrelated_config_score_low_insufficient", low["score"] <= 30 and low["classification"] == "insufficient" and low["runtime_evidence"] is False, "<=30 / insufficient / no runtime", {"score": low["score"], "class": low["classification"], "runtime": low["runtime_evidence"], "rules": [r["rule_id"] for r in low["reasons"]]})
        ctx.add_assert("unrelated_config_has_counter_evidence", bool(low.get("counter_evidence")), True, low.get("counter_evidence"))
    ctx.add_assert("recent_config_change_not_top", d["candidates"][0]["candidate"] != "config_changed_unrelated", "backend_stopped", d["candidates"][0]["candidate"])
    ctx.add_assert("no_semantic_config_candidate", not any(c["candidate"] in ("listen_port_changed", "upstream_changed") for c in d["candidates"]), "none", list(cand_map))
    time.sleep(1.1)
    ctx.add_assert("direct_entry_fails_backend_refused", ctx.direct("entry")["result"] != "ok" and ctx.direct("backend")["result"] == "conn_refused", "entry fail + backend refused", {"entry": ctx.direct("entry")["result"], "backend": ctx.direct("backend")["result"]})
    ctx.note("entry_incident_id", inc["incident_id"]); ctx.note("candidates", [{"candidate": c["candidate"], "score": c["score"], "classification": c["classification"], "runtime": c["runtime_evidence"], "counter": c.get("counter_evidence"), "rules": [r["rule_id"] for r in c["reasons"]]} for c in d["candidates"]]); ctx.note("snapshot_comment", _snapshot_diff_info(ctx, new_snap))
    # cleanup will restart backend and restore baseline config; verify incident resolution here
    ctx.start_backend()
    ctx.wait("entry incident resolved after backend restart", lambda: ctx.require_incident(inc["incident_id"])["status"] == "resolved", timeout=14.0, interval=0.15)
    ctx.wait("entry healthy after backend restart", lambda: ctx.direct("entry")["result"] == "ok" and ctx._recent_ok("entry", 2), timeout=10.0, interval=0.2)
    ctx.add_assert("incident_resolved_after_backend_restart", ctx.require_incident(inc["incident_id"])["status"] == "resolved" and ctx.direct("entry")["result"] == "ok", "resolved+healthy", {"status": ctx.require_incident(inc["incident_id"])["status"], "entry": ctx.direct("entry")["result"]})


# ---------------------------------------------------------------- S10
def scenario_S10(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    old_gen = ctx.nginx_gen()
    ids = []
    prev = ctx.latest_snapshot(role="config"); ids.append(prev["snapshot_id"])
    v2 = ctx.config_listen_port(listen_port=ctx.cfg["service"]["candidate_port"])
    # atomic temp-file replace
    ctx.write_config(v2, atomic=True)
    s2 = ctx.wait_new_snapshot(prev["snapshot_id"], timeout=6.0); ids.append(s2["snapshot_id"])
    d2 = ctx.wait_events(lambda e: e["kind"] == "config.changed", since_us=ctx.t_start, timeout=6.0)
    ctx.add_assert("rename_replace_created_version", s2["state"] == "present" and (d2["payload"] or {}).get("semantic_diff", {}).get("listen_changed") is True, "new present snapshot with listen diff", {"id": s2["snapshot_id"], "state": s2["state"]})
    _assert_audit_identity(ctx, ctx.t_start)
    # delete config
    os.unlink(ctx.cfg_path)
    ctx.log("unlinked config (delete phase)")
    s3 = ctx.wait_new_snapshot(s2["snapshot_id"], timeout=6.0); ids.append(s3["snapshot_id"])
    ev3 = ctx.store.get_event(s3["event_id"]) if s3.get("event_id") else None
    ctx.add_assert("delete_recorded_as_deleted_snapshot", s3["state"] == "deleted" and s3["sha256"] is None, {"state": "deleted", "sha": None}, {"state": s3["state"], "sha": s3["sha256"]})
    ctx.add_assert("delete_event_state", (ev3["payload"] if ev3 else {}).get("state") == "deleted", "deleted", (ev3["payload"] if ev3 else {}).get("state"))
    time.sleep(1.2)
    ctx.add_assert("old_runtime_healthy_after_config_delete", ctx.direct("entry")["result"] == "ok" and ctx.direct("static")["result"] == "ok", "ok", {"entry": ctx.direct("entry")["result"], "static": ctx.direct("static")["result"]})
    # recreate baseline content (direct)
    ctx.write_config(ctx.baseline_text, atomic=True)
    s4 = ctx.wait_new_snapshot(s3["snapshot_id"], timeout=6.0); ids.append(s4["snapshot_id"])
    ctx.add_assert("recreate_recorded_present_baseline_content", s4["state"] == "present" and s4["sha256"] == ctx.baseline_sha, {"state": "present", "sha": (ctx.baseline_sha or "")[:12]}, {"state": s4["state"], "sha": (s4.get("sha256") or "")[:12]})
    # prove monitoring continues after recreate: write V2 again and observe a further snapshot
    ctx.write_config(v2, atomic=True)
    s5 = ctx.wait_new_snapshot(s4["snapshot_id"], timeout=6.0); ids.append(s5["snapshot_id"])
    ctx.add_assert("monitoring_continues_after_recreate", s5["state"] == "present" and s5["sha256"] != s4["sha256"], "new changed snapshot", {"id": s5["snapshot_id"], "sha": (s5.get("sha256") or "")[:12]})
    ev5 = ctx.store.get_event(s5["event_id"]) if s5.get("event_id") else None
    ctx.add_assert("post_recreate_listen_diff_observed", (ev5["payload"] if ev5 else {}).get("semantic_diff", {}).get("listen_changed") is True, True, (ev5["payload"] if ev5 else {}).get("semantic_diff", {}).get("listen_changed"))
    time.sleep(1.2)
    ctx.add_assert("no_incident_no_reload", not ctx.incidents_since(), [], [i["incident_id"] for i in ctx.incidents_since()])
    ctx.add_assert("worker_generation_unchanged", ctx.nginx_gen() == old_gen, old_gen[:40], ctx.nginx_gen()[:40])
    ctx.add_assert("old_entry_healthy_throughout", ctx.direct("entry")["result"] == "ok", "ok", ctx.direct("entry")["result"])
    ctx.note("snapshot_sequence", ids); ctx.note("states", [ctx.require_snapshot(i)["state"] for i in ids]); ctx.note("event_kinds", [(ctx.store.get_event(ctx.require_snapshot(i)["event_id"]) or {}).get("kind") if ctx.require_snapshot(i).get("event_id") else None for i in ids])
    # cleanup via default restore: current V2, baseline snapshot target still exists
    res = restore(ctx.store, ctx.cfg, ctx.baseline_snapshot_id, confirm=True, actor="scenario:S10")
    ctx.add_assert("cleanup_restore_applied", res.get("stage") == "applied", "applied", res.get("stage"))
    ctx.wait("entry healthy after cleanup restore", lambda: ctx.direct("entry")["result"] == "ok" and ctx._recent_ok("entry", 2), timeout=10.0, interval=0.2)


# ---------------------------------------------------------------- S11
def scenario_S11(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    hb0 = ctx.store.get_checkpoint("collector_heartbeat")
    hb0_age_ms = round((now_us() - (hb0 or {}).get("updated_us", 0)) / 1000.0, 1)
    ctx.add_assert("collector_initially_alive", bool(hb0) and hb0_age_ms < 3000, "heartbeat fresh", {"age_ms": hb0_age_ms})
    stop_us = now_us()
    ctx.systemctl("stop", ctx.cfg["service"]["collector_unit"])
    time.sleep(1.0)
    # while stopped: edit config (valid listen change, no reload)
    write_us = now_us()
    v2 = ctx.config_listen_port(listen_port=ctx.cfg["service"]["candidate_port"])
    ctx.write_config(v2, atomic=True)
    ctx.log(f"config changed while collector stopped at {iso_utc(write_us)}")
    time.sleep(4.3)  # > heartbeat_gap_ms
    start_us = now_us()
    ctx.systemctl("start", ctx.cfg["service"]["collector_unit"])
    gap_ev = ctx.wait_events(lambda e: e["kind"] == "collector.gap", since_us=stop_us, timeout=10.0)
    ctx.add_assert("collector_gap_event_recorded", gap_ev["payload"].get("gap_ms", 0) >= ctx.cfg["collection"]["heartbeat_gap_ms"], f">= {ctx.cfg['collection']['heartbeat_gap_ms']}ms", gap_ev["payload"])
    # wait for the post-restart snapshot (latest may already be new one); fetch from events instead
    changed = ctx.wait_events(lambda e: e["kind"] == "config.changed" and e["ts_us"] >= start_us and (e["payload"] or {}).get("gap") is True, since_us=start_us, timeout=10.0)
    p = changed["payload"] or {}
    ctx.add_assert("reconcile_detects_change_with_gap_marker", p.get("gap") is True and changed["source"] == "reconcile" and p.get("occurred_unknown") is True and p.get("inotify_observed") is False, {"source": "reconcile", "gap": True, "occurred_unknown": True, "inotify_observed": False}, {"source": changed["source"], "gap": p.get("gap"), "occurred_unknown": p.get("occurred_unknown"), "inotify_observed": p.get("inotify_observed"), "event_ts": changed["ts_us"]})
    ctx.add_assert("reconciled_diff_is_listen_change", p.get("semantic_diff", {}).get("listen_changed") is True and p.get("semantic_diff", {}).get("listen_after") == [ctx.cfg["service"]["candidate_port"]], "listen 18080→18081", p.get("semantic_diff"))
    ctx.add_assert("gap_snapshot_time_is_detection_not_fabricated_write_time", changed["ts_us"] >= start_us and changed["ts_us"] > write_us + 2_000_000, "ts after restart", {"event_ts_us": changed["ts_us"], "write_us": write_us, "start_us": start_us, "diff_ms": round((changed["ts_us"] - write_us) / 1000.0, 1)})
    # audit still captures actual write time (recorded when audit tail catches up after restart)
    audits = ctx.wait("audit event for stopped-collector write", lambda: [e for e in ctx.store.fetch_events(since_us=stop_us, source="audit", limit=2000) if any("nginx.conf" in str(x.get("name", "")) for x in (e["payload"] or {}).get("paths") or [])] or False, timeout=8.0, interval=0.1)
    audit_ev = audits[-1] if isinstance(audits, list) else audits
    ctx.add_assert("audit_preserves_actual_event_time", abs(audit_ev["ts_us"] - write_us) < 2_000_000 and audit_ev["ts_us"] < changed["ts_us"], "audit ts ≈ real write time < detection", {"audit_ts": audit_ev["ts_us"], "write_us": write_us, "detected_ts": changed["ts_us"]})
    ctx.wait("collector heartbeat fresh after restart", lambda: (ctx.store.get_checkpoint("collector_heartbeat") or {}).get("updated_us", 0) > stop_us and (now_us() - (ctx.store.get_checkpoint("collector_heartbeat") or {}).get("updated_us", 0)) < 3_000_000, timeout=8.0, interval=0.2)
    time.sleep(1.6)
    ctx.add_assert("no_business_incident_from_gap_change", not ctx.incidents_since(), [], [i["incident_id"] for i in ctx.incidents_since()])
    ov = derive_overview(ctx.store, ctx.cfg)
    ctx.add_assert("overview_reports_gap_and_modified_unapplied", ov["collector"]["gaps"]["count"] >= 1 and ov["config_state"] == "modified_unapplied" and not ov["collector"]["heartbeat"]["stale"], {"gaps": ">=1", "state": "modified_unapplied", "stale": False}, {"gaps": ov["collector"]["gaps"]["count"], "state": ov["config_state"], "stale": ov["collector"]["heartbeat"]["stale"]})
    ctx.add_assert("old_entry_healthy_after_gap_change", ctx.direct("entry")["result"] == "ok", "ok", ctx.direct("entry")["result"])
    ctx.note("gap_ms", gap_ev["payload"].get("gap_ms")); ctx.note("gap_event", {"ts_us": gap_ev["ts_us"], "payload": gap_ev["payload"]}); ctx.note("reconcile_event", {"ts_us": changed["ts_us"], "source": changed["source"], "payload": p}); ctx.note("audit_actual_write", {"ts_us": audit_ev["ts_us"], "auid": audit_ev["payload"].get("auid"), "euid": audit_ev["payload"].get("euid")})
    res = restore(ctx.store, ctx.cfg, ctx.baseline_snapshot_id, confirm=True, actor="scenario:S11")
    ctx.add_assert("restore_applied_after_gap", res.get("stage") == "applied", "applied", res.get("stage"))
    ctx.wait("entry healthy after restoring from gap change", lambda: ctx.direct("entry")["result"] == "ok" and ctx._recent_ok("entry", 2), timeout=10.0, interval=0.2)


# ---------------------------------------------------------------- S12 (offline replay)
def scenario_S12(ctx: ScenarioContext):
    fixture = FIXTURES / "port-change-no-audit.jsonl"
    ctx.add_assert("fixture_exists", fixture.exists(), str(fixture), str(fixture.exists()))
    if not fixture.exists():
        raise ScenarioFailure("missing fixture tests/fixtures/port-change-no-audit.jsonl")
    events = load_events_jsonl(str(fixture))
    srcs = {e["source"] for e in events}
    ctx.add_assert("fixture_has_no_audit_events", "audit" not in srcs and len(events) > 0, "audit absent", {"count": len(events), "sources": sorted(srcs)})
    res = replay_events(events, ctx.cfg)
    ctx.add_assert("replay_succeeded", res["event_count"] == len(events), len(events), res["event_count"])
    summaries = res["incidents"]
    entry = [i for i in summaries if i["domain"] == "business" and i["target"] == "entry"]
    ctx.add_assert("entry_incident_found_in_replay", len(entry) == 1, 1, len(entry))
    if entry:
        inc = entry[0]
        top = inc["candidates"][0] if inc["candidates"] else None
        ctx.add_assert("replay_top_is_listen_port_changed_100_strong", top is not None and top["candidate"] == "listen_port_changed" and top["score"] == 100 and top["classification"] == "strong", "listen_port_changed 100 strong", top and {"candidate": top["candidate"], "score": top["score"], "classification": top["classification"]})
        ctx.add_assert("audit_reported_missing_operator_unknown", "audit" in inc["missing_sources"], ["audit"], inc["missing_sources"])
        rules = {r["rule_id"] for r in top["reasons"]} if top else set()
        ctx.add_assert("other_evidence_still_present", {"service_match", "field_match", "activation", "independent_evidence", "time_proximity"} <= rules, "all five evidence rules", sorted(rules))
        ctx.add_assert("all_evidence_events_exist_in_replay", all(any(e["event_id"] == r["event_id"] for e in events) for r in (top["reasons"] if top else [])), True, True)
        ctx.note("replay_incident", {"incident_id": inc["incident_id"], "top": top and {"candidate": top["candidate"], "score": top["score"], "classification": top["classification"]}, "missing_sources": inc["missing_sources"], "rule_ids": sorted(rules), "candidates": [(c["candidate"], c["score"]) for c in inc["candidates"]]})
        # determinism: replay twice same result
        res2 = replay_events(list(reversed(events)), ctx.cfg)
        entry2 = [i for i in res2["incidents"] if i["domain"] == "business" and i["target"] == "entry"]
        same = bool(entry2) and [(c["candidate"], c["score"]) for c in entry2[0]["candidates"]] == [(c["candidate"], c["score"]) for c in inc["candidates"]] and entry2[0]["incident_id"] == inc["incident_id"]
        ctx.add_assert("replay_is_deterministic_under_input_order", same, True, same)
    # compare with a full-audit variant if present: ranking must not change, only missing_sources/identity
    full_fixture = FIXTURES / "port-change-with-audit.jsonl"
    if full_fixture.exists():
        full = replay_events(load_events_jsonl(str(full_fixture)), ctx.cfg)
        f_entry = [i for i in full["incidents"] if i["domain"] == "business" and i["target"] == "entry"]
        if f_entry and entry:
            same_rank = [(c["candidate"], c["score"]) for c in f_entry[0]["candidates"]] == [(c["candidate"], c["score"]) for c in entry[0]["candidates"]]
            ctx.add_assert("missing_audit_does_not_change_ranking", same_rank and "audit" not in f_entry[0]["missing_sources"], "same ranking, audit present in full", {"same_rank": same_rank, "full_missing": f_entry[0]["missing_sources"]})
            ctx.note("full_audit_missing_sources", f_entry[0]["missing_sources"])


# ---------------------------------------------------------------- S13
def scenario_S13(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    old_gen = ctx.nginx_gen()
    # 1) create valid V2 and apply it, producing an incident to recover from
    prev = ctx.latest_snapshot(role="config")
    ctx.write_config(ctx.config_listen_port(listen_port=ctx.cfg["service"]["candidate_port"]), atomic=True)
    ctx.wait_new_snapshot(prev["snapshot_id"], timeout=6.0)
    ctx.action_check(); ctx.action_reload()
    ctx.wait("new worker gen for valid V2", lambda: ctx.nginx_gen() != old_gen, timeout=6.0, interval=0.1)
    inc = _business_incident_for(ctx, "entry", timeout=12.0)
    ctx.wait("entry incident diagnosed", lambda: bool(ctx.get_incident_detail(inc["incident_id"]).get("candidates")), timeout=6.0, interval=0.15)
    ctx.add_assert("valid_change_created_incident", inc["opened_us"] >= ctx.t_start, True, inc["incident_id"])
    # 2) normal restore baseline via guarded CLI path
    res = restore(ctx.store, ctx.cfg, ctx.baseline_snapshot_id, confirm=True, actor="scenario:S13")
    ctx.add_assert("normal_restore_applied_verified", res.get("stage") == "applied" and res.get("ok") is True and res["details"].get("applied_verified") is True, "applied+verified", {"stage": res.get("stage"), "applied_verified": res["details"].get("applied_verified")})
    ctx.add_assert("config_hash_back_to_baseline", ctx.current_config_sha() == ctx.baseline_sha and ctx.read_config() == ctx.baseline_text, True, True)
    ctx.wait("incident resolved after normal restore", lambda: ctx.require_incident(inc["incident_id"])["status"] == "resolved", timeout=12.0, interval=0.15)
    ctx.wait("entry healthy after normal restore", lambda: ctx.direct("entry")["result"] == "ok" and ctx._recent_ok("entry", 2), timeout=10.0, interval=0.2)
    ctx.add_assert("normal_restore_resolved_and_healthy", ctx.require_incident(inc["incident_id"])["status"] == "resolved" and ctx.direct("entry")["result"] == "ok", "resolved+ok", {"status": ctx.require_incident(inc["incident_id"])["status"], "entry": ctx.direct("entry")["result"]})
    # 3) create an invalid snapshot (bad syntax) and try to restore to it -> must be blocked
    prev = ctx.latest_snapshot(role="config")
    bad = ctx.baseline_text.replace("worker_processes 1;", "worker_processes 1;\nthis_directive_is_not_valid;")
    ctx.write_config(bad, atomic=True)
    bad_snap = ctx.wait_new_snapshot(prev["snapshot_id"], timeout=6.0)
    ctx.wait_snapshot_matches_disk(timeout=5.0)
    before_sha = ctx.current_config_sha(); before_gen = ctx.nginx_gen()
    ctx.add_assert("invalid_snapshot_created", bad_snap["state"] == "present" and bad_snap["sha256"] != ctx.baseline_sha, "bad present snapshot", bad_snap["snapshot_id"])
    bad_res = restore(ctx.store, ctx.cfg, bad_snap["snapshot_id"], confirm=True, actor="scenario:S13")
    ctx.log(f"S13 invalid restore result stage={bad_res.get('stage')} ok={bad_res.get('ok')} action={bad_res.get('action_id')}")
    ctx.add_assert("invalid_version_restore_blocked", bad_res.get("stage") == "blocked" and bad_res.get("ok") is False, "blocked", {"stage": bad_res.get("stage"), "ok": bad_res.get("ok")})
    ctx.add_assert("candidate_check_actually_failed", (bad_res.get("details", {}).get("candidate_check", {}) or {}).get("rc", 0) != 0, "candidate nginx -t rc != 0", (bad_res.get("details", {}).get("candidate_check", {}) or {}).get("rc"))
    ctx.add_assert("environment_unchanged_after_blocked_restore", ctx.current_config_sha() == before_sha and ctx.read_config() == bad and ctx.nginx_gen() == before_gen, "sha+gen unchanged", {"sha_same": ctx.current_config_sha() == before_sha, "gen_same": ctx.nginx_gen() == before_gen})
    ctx.add_assert("old_runtime_still_healthy_after_block", ctx.direct("entry")["result"] == "ok" and ctx.direct("static")["result"] == "ok", "ok", {"entry": ctx.direct("entry")["result"], "static": ctx.direct("static")["result"]})
    act = ctx.store.get_action(bad_res.get("action_id", "")) if bad_res.get("action_id") else None
    ctx.add_assert("blocked_attempt_logged_as_action_restore", act is not None and act.get("kind") == "restore" and (act.get("payload") or {}).get("result") == "blocked_candidate_invalid", "action.restore blocked_candidate_invalid", {"kind": act.get("kind") if act else None, "result": (act.get("payload") or {}).get("result") if act else None})
    # no new publish incident from the blocked restore attempt (only diagnostics)
    ctx.add_assert("blocked_restore_did_not_create_publish_incident", not [i for i in ctx.incidents_since() if i["domain"] == "publish"], [], [i["incident_id"] for i in ctx.incidents_since() if i["domain"] == "publish"])
    ctx.note("normal_restore", {"stage": res.get("stage"), "action_id": res.get("action_id"), "applied_verified": res["details"].get("applied_verified")}); ctx.note("blocked_restore", {"stage": bad_res.get("stage"), "action_id": bad_res.get("action_id"), "result": bad_res.get("details", {}).get("result"), "candidate_rc": bad_res.get("details", {}).get("candidate_check", {}).get("rc")}); ctx.note("bad_snapshot_id", bad_snap["snapshot_id"])
    # cleanup_default will restore baseline from current bad disk state (valid candidate baseline) and wait health


# ---------------------------------------------------------------- S14
def scenario_S14(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    # --- phase 1: single transient failure (jitter) -> no incident
    j_start = now_us()
    ctx.stop_backend()
    fail_ev = ctx.wait_probe("entry", lambda p: p.get("result") != "ok", since_us=j_start, timeout=6.0)
    ctx.start_backend()
    ctx.wait("backend direct ok again after jitter", lambda: ctx.direct("backend")["result"] == "ok", timeout=6.0, interval=0.1)
    ok_list = ctx.wait("entry ok probe after the single failure", lambda: [e for e in ctx.store.fetch_events(since_us=fail_ev["ts_us"] + 1, kind="probe.result", limit=3000) if (e["payload"] or {}).get("target") == "entry" and (e["payload"] or {}).get("result") == "ok"] or False, timeout=6.0, interval=0.08)
    ok_ev = ok_list[0] if isinstance(ok_list, list) else ok_list
    time.sleep(2.6)  # allow a couple more healthy probe cycles and re-analysis
    failed_j = [e for e in ctx.store.fetch_events(since_us=j_start, kind="probe.result", limit=3000) if (e["payload"] or {}).get("target") == "entry" and (e["payload"] or {}).get("result") != "ok"]
    ctx.add_assert("jitter_produced_exactly_one_failed_probe", len(failed_j) == 1, 1, len(failed_j))
    ctx.add_assert("single_failure_did_not_open_incident", not ctx.incidents_since(), [], [(i["domain"], i["target"], i["incident_id"]) for i in ctx.incidents_since()])
    ctx.add_assert("entry_healthy_after_jitter", ctx.direct("entry")["result"] == "ok" and ctx.direct("backend")["result"] == "ok", "ok", {"entry": ctx.direct("entry")["result"], "backend": ctx.direct("backend")["result"]})
    ctx.note("jitter", {"failed_probes": len(failed_j), "failure_ts_us": fail_ev["ts_us"], "first_ok_ts_us": ok_ev["ts_us"], "incidents": len(ctx.incidents_since())})
    # --- phase 2: sustained failure -> exactly one incident, then recovery
    s_start = now_us()
    ctx.stop_backend()
    ctx.wait_events(lambda e: e["kind"] == "service.state" and e["service"] == ctx.cfg["service"]["backend_id"] and (e["payload"] or {}).get("active_state") in ("inactive", "failed"), since_us=s_start, timeout=8.0)
    inc = _business_incident_for(ctx, "entry", timeout=12.0, since_us=s_start)
    d = _wait_diagnosis(ctx, inc["incident_id"], "backend_stopped", 100, ["service_match", "field_match", "activation", "independent_evidence", "time_proximity"])
    d = _assert_top(ctx, inc["incident_id"], "backend_stopped", 100)
    # keep backend down for extra cycles: still exactly one incident
    time.sleep(2.5)
    during = [i for i in ctx.incidents_since(cutoff=s_start) if i["domain"] == "business"]
    ctx.add_assert("sustained_failure_opened_exactly_one_incident", len(during) == 1 and during[0]["incident_id"] == inc["incident_id"], 1, [(i["incident_id"], i["target"]) for i in during])
    ctx.add_assert("stays_one_open_incident_while_failing", len([i for i in during if i["status"] == "open"]) == 1, 1, len([i for i in during if i["status"] == "open"]))
    failed_s = [e for e in ctx.store.fetch_events(since_us=s_start, kind="probe.result", limit=4000) if (e["payload"] or {}).get("target") == "entry" and (e["payload"] or {}).get("result") != "ok"]
    ctx.add_assert("multiple_consecutive_failures_observed", len(failed_s) >= 3, ">=3", len(failed_s))
    ctx.start_backend()
    ctx.wait("entry incident resolved after sustained recovery", lambda: ctx.require_incident(inc["incident_id"])["status"] == "resolved", timeout=16.0, interval=0.15)
    ctx.wait("entry healthy 3+ after sustained recovery", lambda: ctx.direct("entry")["result"] == "ok" and ctx._recent_ok("entry", 3), timeout=12.0, interval=0.2)
    ctx.add_assert("sustained_incident_resolved_once", ctx.require_incident(inc["incident_id"])["status"] == "resolved", "resolved", ctx.require_incident(inc["incident_id"])["status"])
    ctx.add_assert("no_extra_incidents_after_recovery", len(ctx.incidents_since()) == 1, 1, [(i["incident_id"], i["target"], i["status"]) for i in ctx.incidents_since()])
    ctx.note("sustained", {"failed_probes": len(failed_s), "incident_id": inc["incident_id"], "top": {"candidate": d["candidates"][0]["candidate"], "score": d["candidates"][0]["score"]}, "status": ctx.require_incident(inc["incident_id"])["status"]})


# ---------------------------------------------------------------- S15
def scenario_S15(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    old_gen = ctx.nginx_gen()
    cfg_before = ctx.latest_snapshot(role="config")
    ctx.systemctl("stop", ctx.cfg["service"]["unit"])
    stop_ev = ctx.wait_events(lambda e: e["kind"] == "service.state" and e["service"] == ctx.cfg["service"]["id"]
                              and (e["payload"] or {}).get("active_state") in ("inactive", "failed", "deactivating")
                              and (e["payload"] or {}).get("previous_active_state") in ("active", "reloading", "activating"),
                              since_us=ctx.t_start, timeout=10.0)
    port_ev = ctx.wait_events(lambda e: e["kind"] == "port.state"
                              and any(int(x.get("port", -1)) == int(ctx.cfg["service"]["expected_port"]) for x in ((e["payload"] or {}).get("closed") or [])),
                              since_us=ctx.t_start, timeout=10.0)
    ctx.add_assert("nginx_service_state_active_to_inactive_recorded",
                   (stop_ev["payload"] or {}).get("active_state") == "inactive" and (stop_ev["payload"] or {}).get("previous_active_state") == "active",
                   {"previous": "active", "active": "inactive"}, {"previous": (stop_ev["payload"] or {}).get("previous_active_state"), "active": (stop_ev["payload"] or {}).get("active_state")})
    ctx.add_assert("expected_nginx_port_closed_recorded",
                   any(int(x.get("port", -1)) == int(ctx.cfg["service"]["expected_port"]) for x in ((port_ev["payload"] or {}).get("closed") or [])),
                   {"closed_port": ctx.cfg["service"]["expected_port"]}, (port_ev["payload"] or {}).get("closed"))
    inc_e = _business_incident_for(ctx, "entry", timeout=14.0)
    inc_s = _business_incident_for(ctx, "static", timeout=14.0)
    d_e = _wait_diagnosis(ctx, inc_e["incident_id"], "nginx_stopped", 100, ["service_match", "field_match", "activation", "independent_evidence", "time_proximity"])
    d_s = _wait_diagnosis(ctx, inc_s["incident_id"], "nginx_stopped", 100, ["service_match", "field_match", "activation", "independent_evidence", "time_proximity"])
    d_e = _assert_top(ctx, inc_e["incident_id"], "nginx_stopped", 100)
    d_s = _assert_top(ctx, inc_s["incident_id"], "nginx_stopped", 100)
    top = d_e["candidates"][0]
    ctx.add_assert("no_backend_stopped_candidate", not any(c["candidate"] == "backend_stopped" for c in d_e["candidates"]), "no backend_stopped", [c["candidate"] for c in d_e["candidates"]])
    names_e = [c["candidate"] for c in d_e["candidates"]]
    ctx.add_assert("no_config_change_candidate", not any(x in names_e for x in ("listen_port_changed", "upstream_changed", "config_changed_unrelated")), "no config candidates", names_e)
    time.sleep(1.0)
    ctx.add_assert("backend_direct_still_healthy", ctx.direct("backend")["result"] == "ok", "ok", ctx.direct("backend")["result"])
    ctx.add_assert("entry_and_static_direct_both_fail", ctx.direct("entry")["result"] != "ok" and ctx.direct("static")["result"] != "ok",
                   "entry+static fail", {"entry": ctx.direct("entry")["result"], "static": ctx.direct("static")["result"]})
    ctx.add_assert("no_config_snapshot_created", ctx.latest_snapshot(role="config")["snapshot_id"] == cfg_before["snapshot_id"], cfg_before["snapshot_id"], ctx.latest_snapshot(role="config")["snapshot_id"])
    ctx.add_assert("no_publish_incident", not [i for i in ctx.incidents_since() if i["domain"] == "publish"], [], [i["incident_id"] for i in ctx.incidents_since() if i["domain"] == "publish"])
    ctx.note("nginx_stopped_entry", {"incident_id": inc_e["incident_id"], "top": {"candidate": top["candidate"], "score": top["score"], "classification": top["classification"]}, "reasons": [{"rule_id": r["rule_id"], "points": r["points"], "event_id": r["event_id"], "reason": r["reason"]} for r in top["reasons"]]})
    ctx.note("nginx_stopped_static", {"incident_id": inc_s["incident_id"], "top": {"candidate": d_s["candidates"][0]["candidate"], "score": d_s["candidates"][0]["score"]}, "reasons": [r["rule_id"] for r in d_s["candidates"][0]["reasons"]]})
    ctx.note("stop_state_event", {"event_id": stop_ev["event_id"], "previous": (stop_ev["payload"] or {}).get("previous_active_state"), "active": (stop_ev["payload"] or {}).get("active_state")})
    # restart the Web server; bpf may have been stopped by Requires=lt-nginx, start it after nginx
    ctx.systemctl("start", ctx.cfg["service"]["unit"])
    ctx.wait_nginx_health(10.0)
    try: ctx.systemctl("start", ctx.cfg["service"].get("bpf_unit", "linuxtrace-bpf.service"))
    except Exception as exc: ctx.log(f"bpf restart after nginx start: {exc}")
    ctx.wait("entry incident resolved after nginx restart", lambda: ctx.require_incident(inc_e["incident_id"])["status"] == "resolved", timeout=18.0, interval=0.15)
    ctx.wait("static incident resolved after nginx restart", lambda: ctx.require_incident(inc_s["incident_id"])["status"] == "resolved", timeout=18.0, interval=0.15)
    ctx.wait("entry+static healthy after nginx restart", lambda: ctx.direct("entry")["result"] == "ok" and ctx.direct("static")["result"] == "ok" and ctx._recent_ok("entry", 2) and ctx._recent_ok("static", 2), timeout=12.0, interval=0.2)
    ctx.add_assert("incidents_resolved_after_nginx_start",
                   ctx.require_incident(inc_e["incident_id"])["status"] == "resolved" and ctx.require_incident(inc_s["incident_id"])["status"] == "resolved"
                   and ctx.direct("entry")["result"] == "ok" and ctx.direct("static")["result"] == "ok",
                   "both resolved + healthy", {"entry_inc": ctx.require_incident(inc_e["incident_id"])["status"], "static_inc": ctx.require_incident(inc_s["incident_id"])["status"], "entry": ctx.direct("entry")["result"], "static": ctx.direct("static")["result"]})
    ctx.add_assert("new_nginx_generation_after_start", ctx.nginx_gen() != old_gen, "generation changed", {"old": old_gen[:40], "new": ctx.nginx_gen()[:40]})
    ctx.note("after_restart", {"nginx_gen": ctx.nginx_gen(), "nginx_active": ctx.nginx_active(), "entry": ctx.direct("entry")["result"], "static": ctx.direct("static")["result"]})


# ---------------------------------------------------------------- S16
def scenario_S16(ctx: ScenarioContext):
    ctx.add_assert("baseline_before_action", _stable_health(ctx) and ctx.read_config() == ctx.baseline_text, True, True)
    old_gen = ctx.nginx_gen()
    static_before = ctx.latest_snapshot(role="static")
    cfg_before = ctx.latest_snapshot(role="config")
    bad_text = "linuxtrace-static-BROKEN\n"
    ctx.log(f"overwrite static check.txt with wrong body {bad_text.strip()!r} keeping mode 0644")
    with open(ctx.static_path, "w", encoding="utf-8") as f:
        f.write(bad_text); f.flush(); os.fsync(f.fileno())
    os.chmod(ctx.static_path, 0o644)
    new_static = ctx.wait_new_snapshot(static_before["snapshot_id"], role="static", timeout=6.0)
    ev = ctx.wait_events(lambda e: e["kind"] == "static.changed" and "check.txt" in ((e.get("payload") or {}).get("path") or ""), since_us=ctx.t_start, timeout=6.0)
    ctx.add_assert("new_static_snapshot_content_changed",
                   new_static["sha256"] != static_before["sha256"] and new_static.get("mode") == 0o644 and new_static.get("state") == "present",
                   "new content sha + mode 0644 present", {"sha": (new_static.get("sha256") or "")[:12], "mode": _octal(new_static.get("mode")), "state": new_static.get("state")})
    ctx.add_assert("content_changed_flag", (ev["payload"] or {}).get("content_changed") is True, True, (ev["payload"] or {}).get("content_changed"))
    ctx.add_assert("metadata_mode_unchanged", not [m for m in ((ev["payload"] or {}).get("metadata_changes") or []) if m in ("mode", "uid", "gid")], [], (ev["payload"] or {}).get("metadata_changes"))
    ctx.add_assert("config_snapshot_unchanged", ctx.latest_snapshot(role="config")["snapshot_id"] == cfg_before["snapshot_id"], cfg_before["snapshot_id"], ctx.latest_snapshot(role="config")["snapshot_id"])
    _assert_audit_identity(ctx, ctx.t_start, path_substr="check.txt")
    inc = _business_incident_for(ctx, "static", timeout=14.0)
    d = _wait_diagnosis(ctx, inc["incident_id"], "static_content_changed", 100, ["service_match", "field_match", "activation", "independent_evidence", "time_proximity"])
    d = _assert_top(ctx, inc["incident_id"], "static_content_changed", 100)
    top = d["candidates"][0]
    mismatch_ev = ctx.wait_events(lambda e: e["kind"] == "probe.result" and (e["payload"] or {}).get("target") == "static"
                                  and (e["payload"] or {}).get("result") == "body_mismatch", since_us=ctx.t_start, timeout=10.0)
    ctx.add_assert("static_body_mismatch_probe_observed", mismatch_ev["payload"].get("result") == "body_mismatch" and mismatch_ev["payload"].get("body_match") is False,
                   {"result": "body_mismatch", "body_match": False}, {"result": mismatch_ev["payload"].get("result"), "body_match": mismatch_ev["payload"].get("body_match"), "status": mismatch_ev["payload"].get("status_code")})
    ctx.add_assert("no_other_candidate", [c["candidate"] for c in d["candidates"]] == ["static_content_changed"], ["static_content_changed"], [c["candidate"] for c in d["candidates"]])
    miss = (d.get("summary") or {}).get("missing_sources", [])
    ctx.add_assert("static_change_does_not_require_bpf_evidence", "bpf" not in miss, "no bpf missing", miss)
    time.sleep(1.0)
    de = ctx.direct("entry"); ds = ctx.direct("static")
    ctx.add_assert("entry_still_healthy", de["result"] == "ok", "ok", de["result"])
    ctx.add_assert("static_http200_but_wrong_body", ds.get("status_code") == 200 and ds.get("body_match") is False, {"status": 200, "body_match": False}, {"status": ds.get("status_code"), "body_match": ds.get("body_match"), "result": ds.get("result")})
    ctx.add_assert("nginx_worker_unchanged_no_reload_required", ctx.nginx_gen() == old_gen, old_gen[:40], ctx.nginx_gen()[:40])
    ctx.add_assert("no_entry_incident", not [i for i in ctx.incidents_since() if i["domain"] == "business" and i["target"] == "entry"], [], [i["incident_id"] for i in ctx.incidents_since() if i["domain"] == "business" and i["target"] == "entry"])
    ctx.add_assert("no_publish_incident", not [i for i in ctx.incidents_since() if i["domain"] == "publish"], [], [i["incident_id"] for i in ctx.incidents_since() if i["domain"] == "publish"])
    ctx.note("static_content_incident", {"incident_id": inc["incident_id"], "top": {"candidate": top["candidate"], "score": top["score"], "classification": top["classification"]}, "reasons": [{"rule_id": r["rule_id"], "points": r["points"], "event_id": r["event_id"], "reason": r["reason"]} for r in top["reasons"]], "missing_sources": miss, "before": _snapshot_diff_info(ctx, static_before), "after": _snapshot_diff_info(ctx, new_static), "probe": {"status": mismatch_ev["payload"].get("status_code"), "result": mismatch_ev["payload"].get("result")}})
    # recover the original static content through the guarded CLI restore (role=static, content+metadata)
    rst = restore(ctx.store, ctx.cfg, static_before["snapshot_id"], confirm=True, actor="scenario:S16")
    rd = rst.get("details") or {}
    ctx.add_assert("static_content_restore_via_cli_applied",
                   rst.get("stage") == "applied" and rst.get("ok") is True and rd.get("role") == "static" and rd.get("applied_verified") is True and rd.get("verified_sha256") == static_before["sha256"],
                   {"stage": "applied", "role": "static", "verified_sha256": static_before["sha256"]},
                   {"stage": rst.get("stage"), "role": rd.get("role"), "applied_verified": rd.get("applied_verified"), "verified_sha256": (rd.get("verified_sha256") or "")[:12], "new_mode": _octal(rd.get("new_mode"))})
    ctx.note("static_content_restore", {"stage": rst.get("stage"), "action_id": rst.get("action_id"), "event_id": rst.get("event_id"), "role": rd.get("role"), "candidate_check": rd.get("candidate_check"), "applied_verified": rd.get("applied_verified"), "verified_sha256": rd.get("verified_sha256"), "new_mode": rd.get("new_mode"), "backup": rd.get("backup")})
    ctx.wait("static content incident resolved after guarded restore", lambda: ctx.require_incident(inc["incident_id"])["status"] == "resolved", timeout=16.0, interval=0.15)
    ctx.wait("static direct ok + recent ok after content restore", lambda: ctx.direct("static")["result"] == "ok" and ctx.direct("static").get("body_match") is True and ctx._recent_ok("static", 2), timeout=12.0, interval=0.2)
    ctx.add_assert("static_content_restored_resolves_incident",
                   ctx.require_incident(inc["incident_id"])["status"] == "resolved" and ctx.direct("static")["result"] == "ok" and _read_text(ctx.static_path) == STATIC_TEXT,
                   {"status": "resolved", "static": "ok", "content_baseline": True},
                   {"status": ctx.require_incident(inc["incident_id"])["status"], "static": ctx.direct("static")["result"], "content_equals_baseline": _read_text(ctx.static_path) == STATIC_TEXT})


SCENARIOS = {"S01": scenario_S01, "S02": scenario_S02, "S03": scenario_S03, "S04": scenario_S04, "S05": scenario_S05,
             "S06": scenario_S06, "S07": scenario_S07, "S08": scenario_S08, "S09": scenario_S09, "S10": scenario_S10,
             "S11": scenario_S11, "S12": scenario_S12, "S13": scenario_S13, "S14": scenario_S14, "S15": scenario_S15, "S16": scenario_S16}



def reset_operational_state():
    """Create a clean isolated operational state for one run (acceptance mode).

    Keeps baseline config/static/services healthy; stops collector/web, wipes ONLY
    LinuxTrace runtime state (SQLite+objects+restore-backups+heartbeat), starts
    collector (baseline snapshots are rebuilt), then starts web. Per-run evidence
    is exported to artifacts/runs/<run_id>/ before this is called for the next run.
    Never touches host/system files, audit rules or evidence artifacts.
    """
    cfg = load_config(os.environ.get("LINUXTRACE_CONFIG") or DEFAULT_CONFIG_PATH)
    if os.geteuid() != 0:
        raise ScenarioFailure("reset_operational_state requires root")
    base = render_nginx_config(cfg)
    # stop collector + web to avoid concurrent DB access during reset
    _run(["systemctl", "stop", cfg["service"]["collector_unit"], cfg["service"]["web_unit"], cfg["service"].get("bpf_unit", "linuxtrace-bpf.service")], timeout=20)
    # kill project-owned port holder (identity verified)
    ident = Path(cfg["paths"]["runtime_dir"]) / "port-holder.json"
    try:
        info = json.loads(ident.read_text()); pid = int(info.get("pid", 0)); ticks = info.get("start_ticks")
        if pid > 0 and ticks is not None and _proc_start_ticks(pid) == ticks:
            os.kill(pid, signal.SIGTERM)
            for _ in range(40):
                if not _pid_alive(pid): break
                time.sleep(0.05)
            if _pid_alive(pid):
                try: os.kill(pid, signal.SIGKILL)
                except OSError: pass
    except Exception:
        pass
    for name in ("port-holder.json", "port-holder.pid", "port-holder-ready.json"):
        try: os.unlink(os.path.join(cfg["paths"]["runtime_dir"], name))
        except OSError: pass
    # baseline static content & permissions
    sp = cfg["paths"]["static_file"]
    try:
        os.chmod(sp, 0o644)
        if _read_text(sp) != STATIC_TEXT:
            with open(sp, "w", encoding="utf-8") as f: f.write(STATIC_TEXT)
            os.chmod(sp, 0o644)
    except OSError:
        pass
    # ensure backend/nginx active and config back to baseline (no audit identity implied; this is setup)
    _run(["systemctl", "start", cfg["service"]["backend_unit"]], timeout=15)
    _run(["systemctl", "start", cfg["service"]["unit"]], timeout=15)
    cp = cfg["paths"]["config_file"]
    if _read_text(cp) != base:
        tmp = cp + f".reset.{rand_suffix(4)}.tmp"
        with open(tmp, "w", encoding="utf-8") as f: f.write(base)
        os.chmod(tmp, 0o644); os.replace(tmp, cp)
        _run(["systemctl", "reload", cfg["service"]["unit"]], timeout=15)
        time.sleep(1.0)
    # wipe runtime state only
    db = cfg["paths"]["db_path"]
    for p in [db, db + "-wal", db + "-shm", db + "-journal"]:
        try: os.unlink(p)
        except OSError: pass
    objdir = Path(cfg["paths"]["objects_dir"])
    if objdir.exists():
        for p in objdir.iterdir():
            try:
                if p.is_file() or p.is_symlink(): p.unlink()
            except OSError: pass
    rb = Path(cfg["paths"]["state_dir"]) / "restore-backups"
    if rb.exists():
        for p in rb.iterdir():
            try: p.unlink()
            except OSError: pass
    for _p in (cfg["paths"]["bpf_events"], cfg["paths"]["bpf_events"] + ".heartbeat"):
        try: os.unlink(_p)
        except OSError: pass
    # fresh bpf tracer (if built) then collector → baseline snapshots/probes; fresh web
    if (REPO_ROOT / "bpf" / "lt-bpf-bind").exists():
        _run(["systemctl", "start", cfg["service"].get("bpf_unit", "linuxtrace-bpf.service")], timeout=15)
        time.sleep(0.3)
    _run(["systemctl", "start", cfg["service"]["collector_unit"]], timeout=15)
    _run(["systemctl", "start", cfg["service"]["web_unit"]], timeout=15)
    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline:
        if os.path.exists(db):
            try:
                c = sqlite3.connect(db); c.row_factory = sqlite3.Row
                hb = c.execute("SELECT updated_us FROM checkpoints WHERE source='collector_heartbeat'").fetchone()
                snap = c.execute("SELECT COUNT(*) FROM snapshots WHERE role='config'").fetchone()[0]
                cnt = c.execute("SELECT COUNT(*) FROM probes").fetchone()[0]
                c.close()
                if hb and snap >= 1 and cnt >= 2 and (now_us() - int(hb[0])) < 2_000_000:
                    break
            except sqlite3.Error:
                pass
        time.sleep(0.2)
    return {"reset_at_us": now_us(), "db": db}


# ======================================================================================
# Runner
# ======================================================================================
def make_run_id(case: str, repeat: int) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"{ts}-{case}-r{repeat}-{rand_suffix(4)}"


def run_one(case: str, repeat: int = 1, run_id: str | None = None, seed: int | None = None, reset_state: bool = True) -> dict:
    if case not in SCENARIOS:
        raise ValueError(f"unknown case {case}")
    run_id = run_id or make_run_id(case, repeat)
    if seed is None:
        seed = random.Random(f"{case}:{repeat}:{run_id}").randint(0, 999999)
    print(f"\n========== RUN {run_id} case={case} repeat={repeat} seed={seed} reset_state={reset_state} ==========", flush=True)
    reset_info = None
    if reset_state:
        try:
            reset_info = reset_operational_state()
            print(f"[{iso_utc(now_us())}] operational state reset for independent run: {reset_info}", flush=True)
        except Exception:
            traceback.print_exc()
    ctx = ScenarioContext(case, repeat, run_id, seed)
    ctx.reset_info = reset_info
    error_trace = ""
    try:
        ctx.ensure_lab_baseline()
        SCENARIOS[case](ctx)
    except Exception as exc:
        error_trace = traceback.format_exc()
        ctx.exceptions.append(error_trace)
        ctx.add_assert("scenario_completed_without_exception", False, True, f"{type(exc).__name__}: {exc}")
        print(error_trace, file=sys.stderr, flush=True)
    cleanup_ok = False
    try:
        cinfo = ctx.cleanup_default()
        cleanup_ok = bool(cinfo.get("ok"))
    except Exception as exc:
        error_trace += "\nCLEANUP EXCEPTION:\n" + traceback.format_exc()
        ctx.log(f"cleanup exception: {exc}")
    try:
        summary = ctx.finalize(cleanup_ok, error_trace)
    except Exception as exc:
        print("FINALIZE ERROR:", exc, file=sys.stderr); traceback.print_exc()
        summary = {"run_id": run_id, "case": case, "result": "fail", "cleanup": cleanup_ok, "error": str(exc), "assertions": []}
    print(f"========== RESULT {run_id}: {summary.get('result')} pass={summary.get('passed')} fail={summary.get('failed')} cleanup={cleanup_ok} ==========", flush=True)
    return summary


def write_runs_csv(summaries: list[dict], path: Path | None = None):
    path = path or (ARTIFACTS / "runs.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["run_id", "case_id", "repeat", "mode", "seed", "commit", "rule_version", "expected", "observed", "top1", "alert_ms", "recover_ms", "result", "cleanup", "assertions_pass", "assertions_fail"]
    rows = []
    if path.exists():
        try:
            with open(path, newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    rows.append(r)
        except Exception:
            rows = []
    for s in summaries:
        m = s.get("metrics") or {}
        rows.append({k: m.get(k, "") for k in fields})
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="LinuxTrace live scenario harness")
    ap.add_argument("--case", default="S03", help="S01..S16 or ALL or comma list e.g. S02,S03")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--no-reset", action="store_true", help="do not wipe runtime DB/objects before each run (for sequential demos)")
    args = ap.parse_args(argv)
    if os.geteuid() != 0:
        print("scenario harness must run as root (sudo)", file=sys.stderr); return 2
    cases = CASE_IDS if args.case.upper() == "ALL" else [c.strip().upper() for c in args.case.split(",") if c.strip()]
    for c in cases:
        if c not in SCENARIOS:
            print(f"unknown case {c}", file=sys.stderr); return 2
    summaries = []
    for c in cases:
        for r in range(1, args.repeat + 1):
            rid = args.run_id if (args.run_id and len(cases) == 1 and args.repeat == 1) else None
            s = run_one(c, r, rid, args.seed, reset_state=not args.no_reset)
            summaries.append(s)
            if s.get("result") != "pass" and s.get("cleanup") is not True:
                print("cleanup failed; stopping subsequent runs per plan", file=sys.stderr)
                break
        if summaries and summaries[-1].get("cleanup") is not True:
            break
    write_runs_csv(summaries)
    print(f"\nSummary: {len(summaries)} runs; pass={sum(1 for s in summaries if s.get('result') == 'pass')} fail={sum(1 for s in summaries if s.get('result') != 'pass')}")
    for s in summaries:
        print(f"  {s.get('run_id')}  {s.get('result')}  pass={s.get('passed')} fail={s.get('failed')} cleanup={s.get('cleanup')}")
    return 0 if all(s.get("result") == "pass" for s in summaries) else 1


if __name__ == "__main__":
    raise SystemExit(main())
