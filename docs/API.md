# LinuxTrace HTTP API (read-only)

The Web server is a stdlib ThreadingHTTPServer bound to 127.0.0.1:18765 by
default (config web.host/web.port).  It is a **read-only** dashboard: only
GET and HEAD are implemented; POST/PUT/PATCH/DELETE/OPTIONS return HTTP 405
with a JSON error.  Every response carries a no-store Cache-Control, CSP,
X-Content-Type-Options, X-Frame-Options DENY, Referrer-Policy, Permissions-Policy
and Cross-Origin-Resource-Policy header.  Dynamic values are rendered by the
front-end with textContent.

Start locally on the experiment VM: sudo systemctl status linuxtrace-web, or
run make smoke; from a workstation tunnel with SSH: ssh -N -L 18765:127.0.0.1:18765 lh034@<vm>.

## Conventions

- Success bodies are JSON objects (Content-Type application/json; charset=utf-8).
- Errors: {"error": {"code": "invalid_parameter", "message": "..."}} with 404 for
  missing objects/routes, 405 for write methods, 414 for URI > 4096 chars,
  422 for invalid parameters/cursors, 503 if the read-only SQLite store is unavailable.
- Times are stored as integer microseconds since the Unix epoch (ts_us, opened_us,
  detected_us, resolved_us).  Event/snapshot/incident payloads also include ts_iso
  (UTC) and, for list APIs, ts_local in the configured display timezone.
- Events are ordered by (ts_us ASC, event_id ASC).  Cursors are opaque
  base64url strings returned as next_cursor; pass them back unchanged.
- Pagination defaults: events limit 50 (1..200), snapshots 50 (1..200),
  incidents 100 (1..500), actions 50 (1..200).

## Endpoints

### GET /api/health

Liveness/config/top-line summary.  Fields: ok, version, generated_at_us/iso,
mode, rule_version, service, config_state (+label), business, collector
(heartbeat + sources + gaps), counts {events, snapshots, incidents}, disk,
running, incidents {open_total, open_business, open_publish, open[]}, probes.

~~~bash
curl -s http://127.0.0.1:18765/api/health | python3 -m json.tool
~~~

### GET /api/overview

Full dashboard overview: same building blocks as /api/health plus last_reload,
reload_outcomes, probes, collector health and source freshness, and version
(added in v1.4.0 for the dashboard footer).  The live overview uses the bounded
analysis window (analysis.live_lookback_seconds).

### GET /api/events

Query parameters:

| param | meaning |
|---|---|
| from, to | microsecond epoch integer or UTC ISO8601 (e.g. 2026-12-23T12:30:00Z) |
| service, source, kind | exact-match filters (lt-nginx, lt-backend, audit, bpf, probe, nginx_error, ...) |
| limit | page size 1..200 (default 50) |
| cursor | next_cursor from previous page (ascending keyset pagination) |
| tail=1 | convenience for the live UI: return the newest N events, still in ascending order (no next_cursor) |
| q | full-history literal substring search (case-insensitive for ASCII) over payload_json, kind, source, service, source_id, event_id; combines with other filters; max 120 chars; q echoed in the response; q > 120 -> 422 |

Response: {items:[event...], next_cursor, limit, count, q}.  q is "" when no search was requested.  Search is literal (no LIKE wildcards; % and _ are plain characters).  Each event carries
event_id, boot_id, ts_us, ts_iso, ts_local, source, source_id, service, kind,
payload, raw_ref, summary.

~~~bash
curl -s 'http://127.0.0.1:18765/api/events?source=bpf&limit=5'
curl -s 'http://127.0.0.1:18765/api/events?kind=probe.result&limit=3&tail=1'
curl -s 'http://127.0.0.1:18765/api/events?q=connection_refused&limit=20'
curl -s 'http://127.0.0.1:18765/api/events?q=audit&source=audit&kind=audit.file_write'
~~~

### GET /api/snapshots and /api/snapshots/{id}/diff

- /api/snapshots?role=config|static&limit=&cursor= (cursor is an offset string)
  returns {items, next_cursor, limit}; items are snapshot rows with ts_iso/local.
- /api/snapshots/{id}/diff?base=<snapshot_id|baseline> returns {snapshot, base,
  diff, operator, operator_candidates, ambiguous}.  Without base it diffs
  against previous_id.  diff includes semantic_diff (listen/upstream),
  metadata_changes, text_diff (unified), content_changed.  operator is derived
  from Audit file-write events for that path (auid/euid -> username); never
  inferred from inotify.

### GET /api/incidents and /api/incidents/{id}

- /api/incidents?status=open|resolved&domain=business|publish&kind=&service=&limit=
  returns incident rows with summary; list order is newest first (opened_us DESC).
- /api/incidents/{id}?revision=N returns the incident with candidates (ranked,
  score, classification, runtime_evidence, summary, counter_evidence,
  missing_evidence), reasons (normalised points/weight and ts_us/event_ts_us,
  each bound to an event_id plus event summary), recovery_actions after opening
  and revisions.  revision defaults to the latest.  Missing -> 404.

~~~bash
curl -s http://127.0.0.1:18765/api/incidents | python3 -m json.tool
curl -s http://127.0.0.1:18765/api/incidents/<incident_id> | python3 -m json.tool
~~~

### GET /api/actions

Recent action.check/action.reload/action.restore records (command, rc, duration,
stdout/stderr tails, config sha, actor), newest first: {items}.

### GET /api/metrics

Query range (seconds, 1..604800, default 3600) and step (seconds, 1..3600,
default 60).  Returns time buckets with events, probes, probe_ok,
probe_errors, nginx_errors, incidents_opened; plus overall probe_results,
probe_ok_rate, incidents_opened, avg_detection_delay_ms.  Incident buckets are
computed from the incidents table (not from a non-existent event kind).

### Static assets

GET / and /static/{index.html,app.js,style.css} are served from the package
static directory through an allowlist; any other path (including traversal
attempts such as /static/../x) returns 404.  The v1.4 dashboard is a single
self-contained HTML/CSS/JS app (no external fonts/scripts/CDNs) and renders
dynamic values through text nodes/textContent.

## Not exposed

No restore/action/collector mutation endpoints.  Recovery is CLI-only
(linuxtrace restore --dry-run then --confirm, root required).  Retention pruning
is CLI-only (linuxtrace prune).  See docs/OPERATIONS.md.

## Dashboard deep links (v1.5.0+)

The read-only dashboard uses hash routes so a view can be refreshed, shared or
restored with browser back/forward:

- #/overview — state overview
- #/timeline — event timeline (filters are not encoded in the hash)
- #/snapshots/<snapshot_id> — snapshot diff, e.g. #/snapshots/static-0003
- #/incidents/<incident_id> — incident detail with evidence/revisions, e.g. #/incidents/inc-entry-1798028493228666 (revision defaults to latest; r1/r2 buttons load older revisions via ?revision=N)
- #/replay/<incident_id> — frozen read-only replay for that incident

Navigation and item selection use history.pushState; browser back/forward is
handled via popstate.  The timeline search box calls /api/events?q= (debounced
320ms); the "导出 JSON" button downloads the current result set with its filters
entirely client-side.
