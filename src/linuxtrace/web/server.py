"""Read-only local HTTP API + static UI for LinuxTrace (stdlib only).

- Binds 127.0.0.1 only; no command/restore endpoints; only GET/HEAD.
- Opens SQLite in read-only mode per request; no writes from web code.
- Same deterministic analyzer as live collector is used for overview and incident responses.
"""
from __future__ import annotations

import base64
import json
import os
import pwd
import signal
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import overload
from urllib.parse import parse_qs, unquote, urlsplit

from .. import __version__
from ..config import load_config
from ..correlation.service import analyze_live
from ..overview import derive_overview
from ..snapshots import diff_snapshots
from ..storage import Store
from ..timeutil import boot_id, iso_utc, local_time, now_us, parse_iso_utc

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
ALLOWED_STATIC = {"index.html", "app.js", "style.css", "favicon.svg",
                  "fonts/inter-latin-wght-normal.woff2", "fonts/jetbrains-mono-latin-wght-normal.woff2",
                  "fonts/Inter-LICENSE.txt", "fonts/JetBrainsMono-LICENSE.txt"}
MIME = {"index.html": "text/html; charset=utf-8", "app.js": "application/javascript; charset=utf-8",
        "style.css": "text/css; charset=utf-8", "favicon.svg": "image/svg+xml",
        "fonts/inter-latin-wght-normal.woff2": "font/woff2", "fonts/jetbrains-mono-latin-wght-normal.woff2": "font/woff2",
        "fonts/Inter-LICENSE.txt": "text/plain; charset=utf-8", "fonts/JetBrainsMono-LICENSE.txt": "text/plain; charset=utf-8"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status; self.code = code; self.message = message


def _qstr(qs: dict, name: str, default: str | None = None) -> str | None:
    vals = qs.get(name)
    if not vals:
        return default
    return vals[0]


@overload
def _qint(qs: dict, name: str, default: int, lo: int, hi: int) -> int: ...
@overload
def _qint(qs: dict, name: str, default: None, lo: int, hi: int) -> int | None: ...
def _qint(qs: dict, name: str, default: int | None, lo: int, hi: int) -> int | None:
    raw = _qstr(qs, name)
    if raw is None or raw == "":
        return default
    try:
        v = int(raw)
    except ValueError:
        raise ApiError(422, "invalid_parameter", f"{name} 必须为整数")
    if v < lo or v > hi:
        raise ApiError(422, "invalid_parameter", f"{name} 必须在 {lo}..{hi} 之间")
    return v


def _qtime(qs: dict, name: str) -> int | None:
    raw = _qstr(qs, name)
    if not raw:
        return None
    try:
        if raw.lstrip("-").isdigit():
            return int(raw)
        return parse_iso_utc(raw)
    except Exception:
        raise ApiError(422, "invalid_parameter", f"{name} 不是合法时间（UTC ISO8601 或微秒整数）")


def _enc_cursor(ts_us: int, event_id: str) -> str:
    return base64.urlsafe_b64encode(f"{ts_us}|{event_id}".encode("utf-8")).decode("ascii").rstrip("=")


def _dec_cursor(value: str) -> tuple[int, str]:
    try:
        pad = "=" * (-len(value) % 4)
        raw = base64.urlsafe_b64decode(value + pad).decode("utf-8")
        ts, eid = raw.split("|", 1)
        return int(ts), eid
    except Exception:
        raise ApiError(422, "invalid_cursor", "cursor 无法解析")


def _audit_operator(store: Store, cur: dict) -> dict:
    """Find Audit file-write records near a snapshot matching its path."""
    lo = int(cur["ts_us"]) - 3_000_000
    hi = int(cur["ts_us"]) + 3_000_000
    rows = store.fetch_events(since_us=lo, until_us=hi, kind="audit.file_write", limit=500)
    matched = []
    for e in rows:
        paths = [str(p.get("name", "")) for p in (e["payload"].get("paths") or [])]
        if cur["path"] in paths or any(os.path.basename(cur["path"]) == os.path.basename(p) for p in paths):
            matched.append(e)
    def _name(uid):
        if uid is None: return None
        try: return pwd.getpwuid(int(uid)).pw_name
        except Exception: return None
    operators = []
    for e in sorted(matched, key=lambda x: (x["ts_us"], x["event_id"])):
        p = e["payload"]
        operators.append({"event_id": e["event_id"], "ts_us": e["ts_us"], "ts_iso": iso_utc(e["ts_us"]),
                          "auid": p.get("auid"), "auid_name": _name(p.get("auid")), "euid": p.get("euid"), "euid_name": _name(p.get("euid")),
                          "uid": p.get("uid"), "exe": p.get("exe"), "comm": p.get("comm"), "pid": p.get("pid"),
                          "syscall": p.get("syscall_name"), "paths": [x.get("name") for x in p.get("paths") or []],
                          "audit_serial": p.get("audit_serial")})
    uniq = {}
    for o in operators:
        key = (o["auid"], o["euid"], o["exe"], o["pid"])
        uniq[key] = o
    return {"operator": operators[-1] if operators else None,
            "all_operators": operators, "distinct": len(uniq), "ambiguous": len(uniq) > 1}


def _incident_detail(store: Store, cfg: dict, incident_id: str, revision: int | None = None) -> dict:
    inc = store.get_incident(incident_id)
    if not inc:
        raise ApiError(404, "not_found", f"incident {incident_id} 不存在")
    rev = revision if revision is not None else inc["revision"]
    cands = store.get_incident_candidates(incident_id, rev)
    if not cands and rev != inc["revision"]:
        raise ApiError(404, "not_found", f"incident {incident_id} 不存在 revision {rev}")
    rows = store.get_incident_evidence(incident_id, rev)
    by_cand: dict[str, list[dict]] = {}
    for r in rows:
        ep = r.pop("event_payload", {}) or {}
        # Normalise evidence rows for both the UI and CLI: points/weight, event time/kind at top level.
        r["points"] = r.get("weight")
        r["ts_us"] = r.get("event_ts_us")
        r["event"] = {"event_id": r["event_id"], "ts_us": r["event_ts_us"], "ts_iso": iso_utc(r["event_ts_us"]),
                      "kind": r["event_kind"], "source": r["event_source"], "payload": ep}
        by_cand.setdefault(r["candidate"], []).append(r)
    for c in cands:
        c["reasons"] = by_cand.get(c["candidate"], [])
    if cands:
        top_score = max(int(c.get("score") or 0) for c in cands)
        top_count = sum(1 for c in cands if int(c.get("score") or 0) == top_score)
        for c in cands:
            c["tied_top"] = top_count > 1 and int(c.get("score") or 0) == top_score
    # related actions after opening (restore/reload/check)
    acts = []
    try:
        raw = store.conn.execute("SELECT * FROM actions WHERE ts_us >= ? ORDER BY ts_us ASC, action_id ASC LIMIT 100", (int(inc["opened_us"]) - 500_000,)).fetchall()
        for r in raw:
            d = dict(r); d["command"] = json.loads(d.pop("command_json") or "[]"); d["payload"] = json.loads(d.pop("payload_json") or "{}")
            d["ts_iso"] = iso_utc(d["ts_us"]); d["ts_local"] = local_time(d["ts_us"], cfg["display"]["timezone"]); acts.append(d)
    except Exception:
        pass
    inc["revision"] = rev
    inc["candidates"] = cands
    inc["evidence"] = rows
    inc["recovery_actions"] = acts
    inc["opened_iso"] = iso_utc(inc["opened_us"]); inc["opened_local"] = local_time(inc["opened_us"], cfg["display"]["timezone"])
    inc["detected_iso"] = iso_utc(inc.get("detected_us")); inc["resolved_iso"] = iso_utc(inc.get("resolved_us"))
    inc["missing_sources"] = (inc.get("summary") or {}).get("missing_sources", [])
    inc["revisions"] = [r[0] for r in store.conn.execute("SELECT DISTINCT revision FROM incident_candidates WHERE incident_id=? ORDER BY revision", (incident_id,)).fetchall()]
    return inc


class Handler(BaseHTTPRequestHandler):
    server_version = "LinuxTraceWeb/1.0"
    cfg: dict = {}
    static_dir: str = STATIC_DIR
    timeout = 15.0  # drop idle/slow clients instead of pinning a handler thread forever

    def log_message(self, fmt, *args):
        if getattr(self.server, "verbose", False):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try: self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError): pass

    def _json(self, status: int, obj: dict):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, status: int, code: str, message: str):
        self._json(status, {"error": {"code": code, "message": message}})

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        self._error(405, "method_not_allowed", "LinuxTrace Web 为只读界面，仅支持 GET/HEAD；恢复请使用本地 CLI")
    def do_PUT(self):
        self.do_POST()
    def do_DELETE(self):
        self.do_POST()
    def do_PATCH(self):
        self.do_POST()
    def do_OPTIONS(self):
        self._error(405, "method_not_allowed", "LinuxTrace Web 为只读界面，仅支持 GET/HEAD；恢复请使用本地 CLI")

    def _store(self) -> Store:
        try:
            return Store(self.cfg["paths"]["db_path"], readonly=True)
        except Exception as exc:
            raise ApiError(503, "storage_unavailable", f"数据库暂不可用: {exc}")

    def do_GET(self):
        try:
            # Loopback binding alone does not stop browser DNS-rebinding: a page can
            # resolve its own hostname to 127.0.0.1 and still send that hostname in Host.
            raw_host = (self.headers.get("Host") or "").strip()
            try:
                hostname = urlsplit("//" + raw_host).hostname if raw_host else None
            except ValueError:
                hostname = None
            allowed_hosts = {"127.0.0.1", "localhost", "::1"}
            cfg_host = str(self.cfg.get("web", {}).get("host", "")).strip().strip("[]").lower()
            if cfg_host:
                allowed_hosts.add(cfg_host)
            if not hostname or hostname.lower() not in allowed_hosts:
                raise ApiError(403, "forbidden_host", "Host 头不在本机允许列表内（仅 127.0.0.1/localhost/::1）")
            if len(self.path) > 4096:
                raise ApiError(414, "uri_too_long", "请求路径过长")
            u = urlsplit(self.path)
            path = unquote(u.path)
            qs = parse_qs(u.query, keep_blank_values=True)
            if path == "/" or path == "/index.html":
                return self._static("index.html")
            if path.startswith("/static/"):
                name = path[len("/static/"):]
                if name not in ALLOWED_STATIC:
                    raise ApiError(404, "not_found", "静态资源不存在")
                return self._static(name)
            if path.startswith("/api/"):
                return self._api(path, qs)
            raise ApiError(404, "not_found", "页面不存在")
        except ApiError as exc:
            self._error(exc.status, exc.code, exc.message)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            traceback.print_exc()
            try: self._error(500, "internal_error", f"服务内部错误: {type(exc).__name__}")
            except Exception: pass

    def _static(self, name: str):
        fp = os.path.join(self.static_dir, name)
        try:
            data = open(fp, "rb").read()
        except OSError:
            raise ApiError(404, "not_found", "静态资源不存在")
        self._send(200, data, MIME.get(name, "application/octet-stream"))

    def _api(self, path: str, qs: dict):
        cfg = self.cfg
        tz = cfg["display"]["timezone"]
        if path == "/api/health":
            st = self._store()
            try:
                boot = boot_id()
                incs = analyze_live(st, cfg, boot=boot)
                ov = derive_overview(st, cfg, incidents=incs)
            finally:
                st.close()
            body = {"ok": True, "version": __version__, "generated_at_us": now_us(), "generated_at_iso": iso_utc(now_us()),
                    "mode": cfg["mode"], "rule_version": cfg["analysis"]["rule_version"],
                    "service": ov["service"], "config_state": ov["config_state"], "config_state_label": ov["config_state_label"],
                    "business": ov["business"], "collector": ov["collector"], "counts": ov["counts"],
                    "disk": ov["disk"], "running": ov["running"], "incidents": ov["incidents"],
                    "probes": ov["probes"]}
            return self._json(200, body)
        if path == "/api/overview":
            st = self._store()
            try:
                boot = boot_id()
                incs = analyze_live(st, cfg, boot=boot)
                ov = derive_overview(st, cfg, incidents=incs)
                ov["version"] = __version__
            finally:
                st.close()
            return self._json(200, ov)
        if path == "/api/events":
            st = self._store()
            try:
                return self._api_events(st, qs, cfg)
            finally:
                st.close()
        if path == "/api/snapshots":
            st = self._store()
            try:
                role = _qstr(qs, "role") or _qstr(qs, "path_id")
                if role not in (None, "", "config", "static"):
                    raise ApiError(422, "invalid_parameter", "role 仅支持 config/static")
                limit = _qint(qs, "limit", 50, 1, 200)
                cursor = _qstr(qs, "cursor")
                offset = 0
                if cursor:
                    try: offset = int(cursor)
                    except ValueError: raise ApiError(422, "invalid_cursor", "cursor 无效")
                q = "SELECT * FROM snapshots WHERE 1=1"; args: list = []
                if role: q += " AND role=?"; args.append(role)
                q += " ORDER BY ts_us DESC, snapshot_id DESC LIMIT ? OFFSET ?"; args += [limit + 1, offset]
                rows = [dict(r) for r in st.conn.execute(q, args).fetchall()]
                more = len(rows) > limit; rows = rows[:limit]
                items = []
                for r in rows:
                    r["ts_iso"] = iso_utc(r["ts_us"]); r["ts_local"] = local_time(r["ts_us"], tz)
                    items.append(r)
                return self._json(200, {"items": items, "next_cursor": str(offset + limit) if more else None, "limit": limit})
            finally:
                st.close()
        if path.startswith("/api/snapshots/") and path.endswith("/diff"):
            sid = path[len("/api/snapshots/"):-len("/diff")]
            st = self._store()
            try:
                cur = st.get_snapshot(sid)
                if not cur:
                    raise ApiError(404, "not_found", f"snapshot {sid} 不存在")
                base_id = _qstr(qs, "base")
                base = None
                if base_id:
                    if base_id == "baseline":
                        base = None
                    else:
                        base = st.get_snapshot(base_id)
                        if not base:
                            raise ApiError(404, "not_found", f"base snapshot {base_id} 不存在")
                else:
                    base = st.get_snapshot(cur["previous_id"]) if cur.get("previous_id") else None
                diff = diff_snapshots(cfg, base, cur)
                audit = _audit_operator(st, cur)
                cur["ts_iso"] = iso_utc(cur["ts_us"]); cur["ts_local"] = local_time(cur["ts_us"], tz)
                if base:
                    base["ts_iso"] = iso_utc(base["ts_us"]); base["ts_local"] = local_time(base["ts_us"], tz)
                return self._json(200, {"snapshot": cur, "base": base, "diff": diff, **audit})
            finally:
                st.close()
        if path == "/api/incidents":
            st = self._store()
            try:
                status = _qstr(qs, "status"); domain = _qstr(qs, "domain"); kind = _qstr(qs, "kind"); service = _qstr(qs, "service")
                limit = _qint(qs, "limit", 100, 1, 500)
                incs = st.list_incidents(status=status or None, domain=domain or None, service=service or None, limit=500)
                if kind:
                    incs = [i for i in incs if i.get("kind") == kind]
                incs = incs[:limit]
                items = []
                for i in incs:
                    s = i.get("summary") or {}
                    item = {k: i.get(k) for k in ("incident_id", "service", "domain", "target", "kind", "title", "opened_us", "detected_us", "resolved_us", "status", "rule_version", "revision")}
                    item["opened_iso"] = iso_utc(item["opened_us"]); item["opened_local"] = local_time(item["opened_us"], tz)
                    item["detected_iso"] = iso_utc(item.get("detected_us")); item["resolved_iso"] = iso_utc(item.get("resolved_us"))
                    item["summary"] = s
                    item["top_candidate"] = s.get("top_candidate"); item["top_score"] = s.get("top_score")
                    item["classification"] = s.get("classification"); item["missing_sources"] = s.get("missing_sources", [])
                    items.append(item)
                return self._json(200, {"items": items, "count": len(items)})
            finally:
                st.close()
        if path.startswith("/api/incidents/"):
            rest = path[len("/api/incidents/"):]
            if "/" in rest or not rest:
                raise ApiError(404, "not_found", "incident 不存在")
            st = self._store()
            try:
                rev = _qint(qs, "revision", None, 1, 1000000)
                inc = _incident_detail(st, cfg, rest, rev)
                return self._json(200, inc)
            finally:
                st.close()
        if path == "/api/actions":
            st = self._store()
            try:
                acts = st.list_actions(limit=_qint(qs, "limit", 50, 1, 200))
                for a in acts:
                    a["ts_iso"] = iso_utc(a["ts_us"]); a["ts_local"] = local_time(a["ts_us"], tz)
                return self._json(200, {"items": acts})
            finally:
                st.close()
        if path == "/api/metrics":
            st = self._store()
            try:
                return self._api_metrics(st, cfg, qs)
            finally:
                st.close()
        raise ApiError(404, "not_found", "API 不存在")

    def _api_events(self, st: Store, qs: dict, cfg: dict):
        tz = cfg["display"]["timezone"]
        limit = _qint(qs, "limit", cfg["web"]["page_size"], 1, cfg["web"]["max_page_size"])
        service = _qstr(qs, "service") or None
        source = _qstr(qs, "source") or None
        kind = _qstr(qs, "kind") or None
        qtext = (_qstr(qs, "q") or "").strip()
        if len(qtext) > 120:
            raise ApiError(422, "invalid_parameter", "q 最多 120 个字符")
        since = _qtime(qs, "from"); until = _qtime(qs, "to")
        cursor = _qstr(qs, "cursor")
        tail = _qstr(qs, "tail") in ("1", "true", "yes")
        q = "SELECT * FROM events WHERE 1=1"; args: list = []
        if service: q += " AND service=?"; args.append(service)
        if source: q += " AND source=?"; args.append(source)
        if kind: q += " AND kind=?"; args.append(kind)
        if since is not None: q += " AND ts_us>=?"; args.append(since)
        if until is not None: q += " AND ts_us<=?"; args.append(until)
        if qtext:
            # Full-history substring search, case-insensitive for ASCII; literal (no LIKE wildcards).
            q += (" AND (instr(lower(COALESCE(payload_json,'')), lower(?))>0"
                  " OR instr(lower(COALESCE(kind,'')), lower(?))>0"
                  " OR instr(lower(COALESCE(source,'')), lower(?))>0"
                  " OR instr(lower(COALESCE(service,'')), lower(?))>0"
                  " OR instr(lower(COALESCE(source_id,'')), lower(?))>0"
                  " OR instr(lower(COALESCE(event_id,'')), lower(?))>0)")
            args.extend([qtext] * 6)
        if cursor and not tail:
            cts, ceid = _dec_cursor(cursor)
            q += " AND (ts_us>? OR (ts_us=? AND event_id>?))"; args += [cts, cts, ceid]
        if tail:
            # convenience for the live timeline: return the newest N events, still in ascending order
            q += " ORDER BY ts_us DESC, event_id DESC LIMIT ?"; args.append(limit)
            rows = list(reversed(st.conn.execute(q, args).fetchall()))
            more = False
        else:
            q += " ORDER BY ts_us ASC, event_id ASC LIMIT ?"; args.append(limit + 1)
            rows = st.conn.execute(q, args).fetchall()
            more = len(rows) > limit
            rows = rows[:limit]
        items = []
        from ..cli import event_summary
        for r in rows:
            d = dict(r); d["payload"] = json.loads(d.pop("payload_json") or "{}")
            d["ts_iso"] = iso_utc(d["ts_us"]); d["ts_local"] = local_time(d["ts_us"], tz)
            try: d["summary"] = event_summary(d)
            except Exception: d["summary"] = ""
            items.append(d)
        next_cursor = _enc_cursor(items[-1]["ts_us"], items[-1]["event_id"]) if more and items else None
        return self._json(200, {"items": items, "next_cursor": next_cursor, "limit": limit, "count": len(items), "q": qtext})

    def _api_metrics(self, st: Store, cfg: dict, qs: dict):
        range_s = _qint(qs, "range", 3600, 1, 7 * 86400)
        step_s = _qint(qs, "step", 60, 1, 3600)
        now = now_us(); since = now - range_s * 1_000_000
        step_us = step_s * 1_000_000
        def bucket(ts: int) -> int:
            return int(ts // step_us * step_s)
        buckets: dict[int, dict] = {}
        def bd(b: int) -> dict:
            return buckets.setdefault(b, {"bucket_us": b * 1_000_000, "events": 0, "probes": 0, "probe_ok": 0,
                                          "probe_errors": 0, "incidents_opened": 0, "nginx_errors": 0})
        rows = st.conn.execute("SELECT ts_us, source, kind FROM events WHERE ts_us>=? ORDER BY ts_us", (since,)).fetchall()
        for r in rows:
            d = bd(bucket(int(r["ts_us"])))
            d["events"] += 1
            if r["kind"] == "probe.result": d["probes"] += 1
            if r["kind"] == "nginx.error": d["nginx_errors"] += 1
        # probe outcome buckets from probes/probe.result (per event)
        for r in st.conn.execute("SELECT e.ts_us AS ts_us, p.result AS result FROM probes p JOIN events e ON e.event_id=p.event_id WHERE e.ts_us>=?", (since,)).fetchall():
            d = bd(bucket(int(r["ts_us"])))
            if r["result"] == "ok": d["probe_ok"] += 1
            else: d["probe_errors"] += 1
        for r in st.conn.execute("SELECT opened_us, status FROM incidents WHERE opened_us>=? AND opened_us<=?", (since, now)).fetchall():
            bd(bucket(int(r["opened_us"])))["incidents_opened"] += 1
        pv = st.conn.execute("SELECT result, COUNT(*) c FROM probes p JOIN events e ON e.event_id=p.event_id WHERE e.ts_us>=? GROUP BY result", (since,)).fetchall()
        probe_results = {r["result"]: int(r["c"]) for r in pv}
        inc = st.conn.execute("SELECT COUNT(*) c, AVG(detected_us-opened_us) a FROM incidents WHERE opened_us>=?", (since,)).fetchone()
        out = []
        for b in sorted(buckets):
            d = buckets[b]
            d["ts_iso"] = iso_utc(d["bucket_us"]); out.append(d)
        return self._json(200, {"range_s": range_s, "step_s": step_s, "since_us": since, "now_us": now,
                                "buckets": out, "probe_results": probe_results,
                                "probe_ok_rate": round(probe_results.get("ok", 0) / max(1, sum(probe_results.values())) * 100.0, 2),
                                "incidents_opened": int(inc["c"]), "avg_detection_delay_ms": round((inc["a"] or 0) / 1000.0, 2)})


def serve(cfg: dict, verbose: bool = True) -> int:
    host = cfg["web"]["host"]; port = int(cfg["web"]["port"])
    handler = type("LinuxTraceHandler", (Handler,), {"cfg": cfg, "static_dir": STATIC_DIR})
    try:
        srv = ThreadingHTTPServer((host, port), handler)
    except OSError as exc:
        print(f"[web] 无法监听 {host}:{port}: {exc}", file=sys.stderr); return 2
    srv.daemon_threads = True
    setattr(srv, "verbose", verbose)
    print(f"[linuxtrace-web] listening on http://{host}:{port} (read-only, module static={STATIC_DIR})", flush=True)

    def _stop(signum, frame):
        # shutdown() must run from another thread; calling it inside the signal
        # handler running on the serve_forever thread deadlocks the process.
        threading.Thread(target=srv.shutdown, daemon=True).start()
    try:
        signal.signal(signal.SIGTERM, _stop); signal.signal(signal.SIGINT, _stop)
    except Exception:
        pass
    try:
        srv.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    cfg = load_config()
    raise SystemExit(serve(cfg))
