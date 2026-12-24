"""SQLite persistence layer for LinuxTrace.

Design goals (see docs/DESIGN.md):
- WAL journal, foreign keys, busy timeout, transactional writes.
- Stable event identity: UNIQUE(boot_id, source, source_id) + deterministic event_id.
- Snapshot content objects are content-addressed files; DB references only.
- Versioned schema via PRAGMA user_version.
- Extra tables beyond the plan minimum: actions, incident_candidates.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from typing import Any

from .timeutil import json_dumps, stable_event_id

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS events (
  event_id TEXT PRIMARY KEY,
  boot_id TEXT NOT NULL,
  ts_us INTEGER NOT NULL,
  ingest_mono_ns INTEGER NOT NULL,
  source TEXT NOT NULL,
  source_id TEXT NOT NULL,
  service TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  raw_ref TEXT,
  UNIQUE(boot_id, source, source_id)
);
CREATE INDEX IF NOT EXISTS event_lookup ON events(service, ts_us, event_id);
CREATE INDEX IF NOT EXISTS event_source ON events(source, ts_us);
CREATE INDEX IF NOT EXISTS event_kind ON events(kind, ts_us);
CREATE INDEX IF NOT EXISTS event_boot ON events(boot_id, ts_us);

CREATE TABLE IF NOT EXISTS snapshots (
  snapshot_id TEXT PRIMARY KEY,
  event_id TEXT REFERENCES events(event_id),
  path TEXT NOT NULL,
  role TEXT NOT NULL,
  previous_id TEXT REFERENCES snapshots(snapshot_id),
  ts_us INTEGER NOT NULL,
  sha256 TEXT,
  object_ref TEXT,
  uid INTEGER,
  gid INTEGER,
  mode INTEGER,
  size_bytes INTEGER,
  mtime_us INTEGER,
  state TEXT NOT NULL CHECK(state IN ('present','deleted','unreadable')),
  gap INTEGER NOT NULL DEFAULT 0,
  detected_us INTEGER
);
CREATE INDEX IF NOT EXISTS snapshot_history ON snapshots(path, ts_us);
CREATE INDEX IF NOT EXISTS snapshot_role ON snapshots(role, ts_us);

CREATE TABLE IF NOT EXISTS probes (
  event_id TEXT PRIMARY KEY REFERENCES events(event_id),
  target TEXT NOT NULL,
  status_code INTEGER,
  elapsed_ms REAL,
  result TEXT NOT NULL,
  body_match INTEGER,
  error_kind TEXT,
  detail TEXT
);
CREATE INDEX IF NOT EXISTS probe_target ON probes(target, event_id);

CREATE TABLE IF NOT EXISTS incidents (
  incident_id TEXT PRIMARY KEY,
  service TEXT NOT NULL,
  domain TEXT NOT NULL DEFAULT 'business',
  target TEXT NOT NULL,
  kind TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  opened_us INTEGER NOT NULL,
  detected_us INTEGER,
  resolved_us INTEGER,
  status TEXT NOT NULL CHECK(status IN ('open','resolved')),
  rule_version TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1,
  summary_json TEXT
);
CREATE INDEX IF NOT EXISTS incident_status ON incidents(status, domain, service);
CREATE INDEX IF NOT EXISTS incident_time ON incidents(opened_us);

CREATE TABLE IF NOT EXISTS incident_candidates (
  incident_id TEXT NOT NULL REFERENCES incidents(incident_id),
  revision INTEGER NOT NULL,
  candidate TEXT NOT NULL,
  rank INTEGER NOT NULL,
  score INTEGER NOT NULL,
  max_score INTEGER NOT NULL DEFAULT 100,
  classification TEXT NOT NULL CHECK(classification IN ('strong','moderate','insufficient')),
  runtime_evidence INTEGER NOT NULL DEFAULT 0,
  summary TEXT NOT NULL DEFAULT '',
  counter_json TEXT NOT NULL DEFAULT '[]',
  missing_json TEXT NOT NULL DEFAULT '[]',
  PRIMARY KEY(incident_id, revision, candidate)
);
CREATE INDEX IF NOT EXISTS candidate_rank ON incident_candidates(incident_id, revision, rank);

CREATE TABLE IF NOT EXISTS incident_evidence (
  incident_id TEXT NOT NULL REFERENCES incidents(incident_id),
  revision INTEGER NOT NULL,
  candidate TEXT NOT NULL,
  event_id TEXT NOT NULL REFERENCES events(event_id),
  rule_id TEXT NOT NULL,
  weight INTEGER NOT NULL,
  reason TEXT NOT NULL,
  PRIMARY KEY(incident_id, revision, candidate, event_id, rule_id)
);
CREATE INDEX IF NOT EXISTS evidence_candidate ON incident_evidence(incident_id, revision, candidate);

CREATE TABLE IF NOT EXISTS checkpoints (
  source TEXT PRIMARY KEY,
  cursor_json TEXT NOT NULL,
  updated_us INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS actions (
  action_id TEXT PRIMARY KEY,
  event_id TEXT REFERENCES events(event_id),
  ts_us INTEGER NOT NULL,
  ingest_mono_ns INTEGER NOT NULL,
  service TEXT NOT NULL,
  kind TEXT NOT NULL,
  command_json TEXT NOT NULL DEFAULT '[]',
  rc INTEGER,
  duration_ms REAL,
  ok INTEGER NOT NULL DEFAULT 0,
  stdout_tail TEXT NOT NULL DEFAULT '',
  stderr_tail TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  actor TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS action_time ON actions(ts_us, action_id);
"""


def _row_to_event(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["payload"] = json.loads(d.pop("payload_json") or "{}")
    return d


class Store:
    """Thin transactional wrapper around SQLite.

    A single writer (collector/scenario/CLI) is expected at a time.  Web
    readers open their own connection; see `open_readonly`.
    """

    def __init__(self, db_path: str, readonly: bool = False):
        self.db_path = db_path
        self.readonly = readonly
        if not readonly:
            os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        if readonly:
            self.conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30.0)
        else:
            self.conn = sqlite3.connect(db_path, timeout=30.0)
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=15000")
        if not readonly:
            self.init_schema()

    # ------------------------------------------------------------------ schema
    def init_schema(self) -> None:
        ver = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if ver > SCHEMA_VERSION:
            raise RuntimeError(f"数据库 user_version={ver} 高于本程序支持版本 {SCHEMA_VERSION}")
        if ver < SCHEMA_VERSION:
            with self.conn:
                self.conn.executescript(SCHEMA_SQL)
                # executescript commits implicitly; set version after.
                self.conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        else:
            # Idempotent re-run (also repairs an empty DB with user_version set by hand)
            self.conn.executescript(SCHEMA_SQL)
        # ensure WAL mode survives
        self.conn.execute("PRAGMA journal_mode=WAL")

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass

    @contextmanager
    def transaction(self):
        with self.conn:
            yield self.conn

    # ------------------------------------------------------------------ events
    def add_event(self, event: dict) -> str | None:
        """Insert a normalised event; return event_id if newly inserted else None.

        Event dict may carry an explicit event_id.  source_id + boot_id + source
        are the idempotency key.  payload is stored as canonical JSON.
        """
        source = event["source"]
        source_id = str(event["source_id"])
        boot = event["boot_id"]
        event_id = event.get("event_id") or stable_event_id(boot, source, source_id)
        payload = event.get("payload", {})
        payload_json = payload if isinstance(payload, str) else json_dumps(payload)
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO events(event_id, boot_id, ts_us, ingest_mono_ns, source, source_id, service, kind, payload_json, raw_ref) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (event_id, boot, int(event["ts_us"]), int(event.get("ingest_mono_ns", 0)), source, source_id,
             event["service"], event["kind"], payload_json, event.get("raw_ref")),
        )
        return event_id if cur.rowcount else None

    def get_event(self, event_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchone()
        return _row_to_event(row) if row else None

    def fetch_events(self, boot_id: str | None = None, since_us: int | None = None, until_us: int | None = None,
                     service: str | None = None, source: str | None = None, kind: str | None = None,
                     limit: int | None = None, ascending: bool = True) -> list[dict]:
        q = "SELECT * FROM events WHERE 1=1"
        args: list[Any] = []
        if boot_id is not None:
            q += " AND boot_id=?"; args.append(boot_id)
        if since_us is not None:
            q += " AND ts_us>=?"; args.append(since_us)
        if until_us is not None:
            q += " AND ts_us<=?"; args.append(until_us)
        if service is not None:
            q += " AND service=?"; args.append(service)
        if source is not None:
            q += " AND source=?"; args.append(source)
        if kind is not None:
            q += " AND kind=?"; args.append(kind)
        q += " ORDER BY ts_us " + ("ASC" if ascending else "DESC") + ", event_id " + ("ASC" if ascending else "DESC")
        if limit is not None:
            q += " LIMIT ?"; args.append(int(limit))
        return [_row_to_event(r) for r in self.conn.execute(q, args).fetchall()]

    def count_events(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])

    # ---------------------------------------------------------------- snapshots
    def add_snapshot(self, row: dict) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO snapshots(snapshot_id,event_id,path,role,previous_id,ts_us,sha256,object_ref,uid,gid,mode,size_bytes,mtime_us,state,gap,detected_us) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (row["snapshot_id"], row.get("event_id"), row["path"], row.get("role", "config"), row.get("previous_id"),
             int(row["ts_us"]), row.get("sha256"), row.get("object_ref"), row.get("uid"), row.get("gid"),
             row.get("mode"), row.get("size_bytes"), row.get("mtime_us"), row.get("state", "present"),
             int(row.get("gap", 0)), row.get("detected_us")),
        )

    def get_snapshot(self, snapshot_id: str) -> dict | None:
        r = self.conn.execute("SELECT * FROM snapshots WHERE snapshot_id=?", (snapshot_id,)).fetchone()
        return dict(r) if r else None

    def latest_snapshot(self, role: str | None = None, path: str | None = None) -> dict | None:
        q = "SELECT * FROM snapshots WHERE 1=1"; args: list[Any] = []
        if role is not None:
            q += " AND role=?"; args.append(role)
        if path is not None:
            q += " AND path=?"; args.append(path)
        q += " ORDER BY ts_us DESC, snapshot_id DESC LIMIT 1"
        r = self.conn.execute(q, args).fetchone()
        return dict(r) if r else None

    def list_snapshots(self, role: str | None = None, limit: int = 50) -> list[dict]:
        q = "SELECT * FROM snapshots"; args: list[Any] = []
        if role is not None:
            q += " WHERE role=?"; args.append(role)
        q += " ORDER BY ts_us DESC, snapshot_id DESC LIMIT ?"; args.append(limit)
        return [dict(r) for r in self.conn.execute(q, args).fetchall()]

    def next_snapshot_seq(self, role: str) -> int:
        r = self.conn.execute("SELECT COUNT(*) FROM snapshots WHERE role=?", (role,)).fetchone()
        return int(r[0]) + 1

    # ------------------------------------------------------------------ probes
    def add_probe(self, event_id: str, p: dict) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO probes(event_id,target,status_code,elapsed_ms,result,body_match,error_kind,detail) VALUES (?,?,?,?,?,?,?,?)",
            (event_id, p["target"], p.get("status_code"), p.get("elapsed_ms"), p["result"],
             1 if p.get("body_match") else 0, p.get("error_kind"), p.get("detail")),
        )

    def get_probe(self, event_id: str) -> dict | None:
        r = self.conn.execute("SELECT * FROM probes WHERE event_id=?", (event_id,)).fetchone()
        return dict(r) if r else None

    # ----------------------------------------------------------------- actions
    def add_action(self, action: dict) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO actions(action_id,event_id,ts_us,ingest_mono_ns,service,kind,command_json,rc,duration_ms,ok,stdout_tail,stderr_tail,payload_json,actor) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (action["action_id"], action.get("event_id"), int(action["ts_us"]), int(action.get("ingest_mono_ns", 0)),
             action.get("service", "lt-nginx"), action["kind"], json.dumps(action.get("command", []), ensure_ascii=False),
             action.get("rc"), action.get("duration_ms"), 1 if action.get("ok") else 0,
             action.get("stdout_tail", ""), action.get("stderr_tail", ""), json_dumps(action.get("payload", {})),
             action.get("actor", "")),
        )

    def get_action(self, action_id: str) -> dict | None:
        r = self.conn.execute("SELECT * FROM actions WHERE action_id=?", (action_id,)).fetchone()
        if not r:
            return None
        d = dict(r); d["command"] = json.loads(d.pop("command_json")); d["payload"] = json.loads(d.pop("payload_json")); return d

    def list_actions(self, limit: int = 50) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM actions ORDER BY ts_us DESC, action_id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r); d["command"] = json.loads(d.pop("command_json")); d["payload"] = json.loads(d.pop("payload_json")); out.append(d)
        return out

    # -------------------------------------------------------------- checkpoints
    def get_checkpoint(self, source: str) -> dict | None:
        r = self.conn.execute("SELECT * FROM checkpoints WHERE source=?", (source,)).fetchone()
        if not r:
            return None
        d = dict(r); d["cursor"] = json.loads(d.pop("cursor_json") or "{}"); return d

    def set_checkpoint(self, source: str, cursor: dict, updated_us: int) -> None:
        self.conn.execute(
            "INSERT INTO checkpoints(source,cursor_json,updated_us) VALUES (?,?,?) "
            "ON CONFLICT(source) DO UPDATE SET cursor_json=excluded.cursor_json, updated_us=excluded.updated_us",
            (source, json_dumps(cursor), int(updated_us)),
        )

    def list_checkpoints(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM checkpoints ORDER BY source").fetchall()
        out = []
        for r in rows:
            d = dict(r); d["cursor"] = json.loads(d.pop("cursor_json") or "{}"); out.append(d)
        return out

    # ---------------------------------------------------------------- incidents
    def get_incident(self, incident_id: str) -> dict | None:
        r = self.conn.execute("SELECT * FROM incidents WHERE incident_id=?", (incident_id,)).fetchone()
        if not r:
            return None
        d = dict(r); d["summary"] = json.loads(d.pop("summary_json") or "{}"); return d

    def list_incidents(self, status: str | None = None, domain: str | None = None, service: str | None = None,
                       limit: int = 100) -> list[dict]:
        q = "SELECT * FROM incidents WHERE 1=1"; args: list[Any] = []
        if status is not None:
            q += " AND status=?"; args.append(status)
        if domain is not None:
            q += " AND domain=?"; args.append(domain)
        if service is not None:
            q += " AND service=?"; args.append(service)
        q += " ORDER BY opened_us DESC, incident_id DESC LIMIT ?"; args.append(limit)
        out = []
        for r in self.conn.execute(q, args).fetchall():
            d = dict(r); d["summary"] = json.loads(d.pop("summary_json") or "{}"); out.append(d)
        return out

    def get_incident_candidates(self, incident_id: str, revision: int | None = None) -> list[dict]:
        if revision is None:
            inc = self.get_incident(incident_id)
            if not inc:
                return []
            revision = inc["revision"]
        rows = self.conn.execute(
            "SELECT * FROM incident_candidates WHERE incident_id=? AND revision=? ORDER BY rank, candidate",
            (incident_id, revision)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["runtime_evidence"] = bool(d.get("runtime_evidence"))
            d["counter_evidence"] = json.loads(d.pop("counter_json") or "[]")
            d["missing_evidence"] = json.loads(d.pop("missing_json") or "[]")
            out.append(d)
        return out

    def get_incident_evidence(self, incident_id: str, revision: int | None = None) -> list[dict]:
        if revision is None:
            inc = self.get_incident(incident_id)
            if not inc:
                return []
            revision = inc["revision"]
        rows = self.conn.execute(
            "SELECT e.*, ev.ts_us AS event_ts_us, ev.kind AS event_kind, ev.source AS event_source, ev.payload_json AS event_payload_json "
            "FROM incident_evidence e JOIN events ev ON ev.event_id=e.event_id "
            "WHERE e.incident_id=? AND e.revision=? ORDER BY e.candidate, e.weight DESC, e.rule_id",
            (incident_id, revision)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["event_payload"] = json.loads(d.pop("event_payload_json") or "{}")
            out.append(d)
        return out

    def close_stale_open_incidents(self, now_us: int, reason: str) -> list[str]:
        """Close incidents still open when the host boot id changes.

        A reboot is not a confirmed recovery: the old boot's probes stop, so the
        normal recover_count path cannot run.  Mark them resolved for bookkeeping
        and keep an explicit unconfirmed marker in summary (resolved_by=boot_changed).
        Evidence/candidates/revisions are preserved.  Returns closed incident ids.
        """
        rows = self.conn.execute("SELECT incident_id, summary_json FROM incidents WHERE status='open'").fetchall()
        closed: list[str] = []
        if not rows:
            return closed
        with self.conn:
            for r in rows:
                try:
                    summary = json.loads(r["summary_json"] or "{}")
                except Exception:
                    summary = {}
                if not isinstance(summary, dict):
                    summary = {}
                summary["resolved_by"] = "boot_changed"
                summary["resolution_confirmed"] = False
                summary["resolved_reason"] = reason
                self.conn.execute(
                    "UPDATE incidents SET status='resolved', resolved_us=?, summary_json=? WHERE incident_id=? AND status='open'",
                    (int(now_us), json_dumps(summary), r["incident_id"]))
                closed.append(r["incident_id"])
        return closed

    def insert_incident_revision(self, incident: dict, candidates: list[dict], evidence: list[dict], revision: int) -> None:
        """Persist one revision of an incident. Does not commit; caller wraps txn."""
        self.conn.execute(
            "INSERT INTO incidents(incident_id, service, domain, target, kind, title, opened_us, detected_us, resolved_us, status, rule_version, revision, summary_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(incident_id) DO UPDATE SET service=excluded.service, domain=excluded.domain, target=excluded.target, kind=excluded.kind, title=excluded.title, "
            "opened_us=excluded.opened_us, detected_us=excluded.detected_us, resolved_us=excluded.resolved_us, status=excluded.status, rule_version=excluded.rule_version, revision=excluded.revision, summary_json=excluded.summary_json",
            (incident["incident_id"], incident["service"], incident.get("domain", "business"), incident.get("target", ""),
             incident["kind"], incident.get("title", ""), int(incident["opened_us"]), incident.get("detected_us"),
             incident.get("resolved_us"), incident["status"], incident.get("rule_version", "v1"), revision,
             json_dumps(incident.get("summary", {}))),
        )
        for c in candidates:
            self.conn.execute(
                "INSERT OR REPLACE INTO incident_candidates(incident_id,revision,candidate,rank,score,max_score,classification,runtime_evidence,summary,counter_json,missing_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (incident["incident_id"], revision, c["candidate"], int(c["rank"]), int(c["score"]), int(c.get("max_score", 100)),
                 c["classification"], 1 if c.get("runtime_evidence") else 0, c.get("summary", ""),
                 json_dumps(c.get("counter_evidence", [])), json_dumps(c.get("missing_evidence", []))),
            )
        for e in evidence:
            self.conn.execute(
                "INSERT OR IGNORE INTO incident_evidence(incident_id,revision,candidate,event_id,rule_id,weight,reason) VALUES (?,?,?,?,?,?,?)",
                (incident["incident_id"], revision, e["candidate"], e["event_id"], e["rule_id"], int(e["points"]), e["reason"]),
            )

    # --------------------------------------------------------------- maintenance
    def _db_bytes(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                total += os.path.getsize(self.db_path + suffix)
            except OSError:
                pass
        return total

    def prune_probe_history(self, cutoff_us: int, dry_run: bool = False, vacuum: bool = False) -> dict:
        """Delete old probe.result events not referenced by any incident evidence.

        Keeps all incident evidence (FK-protected), candidates, incidents, snapshots,
        actions, audit/bpf/log/state events; only high-volume probe rows are pruned.
        This is the bounded-retention path for long-running deployments.  Callers that
        need a rollback copy should call backup_to() before running with dry_run=False.
        """
        if self.readonly:
            raise RuntimeError("prune requires a writable Store")
        cutoff_us = int(cutoff_us)
        # Counter-evidence lives inside incident_candidates.counter_json rather than
        # incident_evidence.  Those event IDs are still visible evidence references
        # (e.g. a failed backend probe used as anti-evidence), so prune must keep
        # them too.  json_valid guards against old/corrupt rows.
        evidence_ref = "EXISTS (SELECT 1 FROM incident_evidence ie WHERE ie.event_id = e.event_id)"
        counter_ref = ("EXISTS (SELECT 1 FROM incident_candidates ic, json_each("
                       "CASE WHEN json_valid(ic.counter_json) THEN ic.counter_json ELSE '[]' END) je "
                       "WHERE json_extract(je.value, '$.event_id') = e.event_id)")
        any_ref = f"({evidence_ref} OR {counter_ref})"
        candidate_sql = ("SELECT e.event_id FROM events e WHERE e.kind='probe.result' AND e.ts_us < ? "
                         f"AND NOT {any_ref}")
        protected_sql = ("SELECT COUNT(*) FROM events e WHERE e.kind='probe.result' AND e.ts_us < ? "
                         f"AND {any_ref}")
        old_total = int(self.conn.execute("SELECT COUNT(*) FROM events WHERE kind='probe.result' AND ts_us < ?", (cutoff_us,)).fetchone()[0])
        protected = int(self.conn.execute(protected_sql, (cutoff_us,)).fetchone()[0])
        deletable = int(self.conn.execute("SELECT COUNT(*) FROM (" + candidate_sql + ")", (cutoff_us,)).fetchone()[0])
        non_probe_old = int(self.conn.execute("SELECT COUNT(*) FROM events WHERE kind<>'probe.result' AND ts_us < ?", (cutoff_us,)).fetchone()[0])
        stats: dict = {
            "cutoff_us": cutoff_us, "dry_run": bool(dry_run), "vacuum": bool(vacuum),
            "old_probe_events": old_total, "protected_evidence_probe_events": protected,
            "deletable_probe_events": deletable, "old_non_probe_events_kept": non_probe_old,
            "events_before": int(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]),
            "probes_before": int(self.conn.execute("SELECT COUNT(*) FROM probes").fetchone()[0]),
            "incidents_before": int(self.conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]),
            "db_bytes_before": self._db_bytes(),
            "deleted_probe_events": 0, "deleted_probe_rows": 0, "events_after": None, "probes_after": None,
            "incidents_after": None, "db_bytes_after": None,
        }
        if dry_run or deletable == 0:
            stats["events_after"] = stats["events_before"]; stats["probes_after"] = stats["probes_before"]
            stats["incidents_after"] = stats["incidents_before"]; stats["db_bytes_after"] = stats["db_bytes_before"]
            return stats
        with self.conn:
            # delete child rows first, then parent events; evidence-referenced events are excluded above
            cur = self.conn.execute("DELETE FROM probes WHERE event_id IN (" + candidate_sql + ")", (cutoff_us,))
            stats["deleted_probe_rows"] = int(cur.rowcount or 0)
            cur = self.conn.execute("DELETE FROM events WHERE event_id IN (" + candidate_sql + ")", (cutoff_us,))
            stats["deleted_probe_events"] = int(cur.rowcount or 0)
        stats["events_after"] = int(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
        stats["probes_after"] = int(self.conn.execute("SELECT COUNT(*) FROM probes").fetchone()[0])
        stats["incidents_after"] = int(self.conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0])
        try:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        if vacuum:
            try:
                self.conn.execute("VACUUM")
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error as exc:
                stats["vacuum_error"] = str(exc)
        stats["db_bytes_after"] = self._db_bytes()
        return stats

    def backup_to(self, dest_path: str) -> None:
        """Consistent SQLite backup (WAL-safe), not a file copy."""
        os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
        if os.path.exists(dest_path):
            os.remove(dest_path)
        dst = sqlite3.connect(dest_path)
        try:
            self.conn.backup(dst)
        finally:
            dst.close()

    def latest_event_ts(self) -> int | None:
        r = self.conn.execute("SELECT MAX(ts_us) FROM events").fetchone()
        return int(r[0]) if r and r[0] is not None else None
