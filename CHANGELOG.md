# Changelog

All notable changes to LinuxTrace are documented here.  Versions follow the
experiment/acceptance record in docs/EXPERIMENTS.md; rule changes bump
analysis.rule_version independently of the package version.

## [1.5.0] — 2026-12-23 (verification, search, deep links, gates)

### Added
- Server-side full-history event search: GET /api/events?q= (literal case-insensitive substring over payload_json/kind/source/service/source_id/event_id; combines with source/kind/from/to/cursor/tail; q echoed in response; >120 chars -> 422). UI search now queries the full store (320ms debounce) instead of filtering only loaded rows; '/' focuses search, Esc clears.
- URL hash deep-link routing: #/overview, #/timeline, #/snapshots/<id>, #/incidents/<id>, #/replay/<id>; pushState on navigation/selection, popstate back/forward, direct load/reload resolution, replaceState canonicalisation; replay deep links no longer auto-scroll away from the banner.
- Timeline "Export JSON" button: downloads current result set + filters/count/timestamps via client-side Blob (no write endpoint).
- Playwright Chromium browser E2E in GitHub Actions (new ui-e2e job): scripts/ui_e2e.py runs 51 checks against the real committed VM DB snapshot artifacts/upgrade3/reboot_after.sqlite3 (temp copy + heartbeat timestamp seed only; no VM/root/network); covers five views, full-history search, deep links/back, revisions, JSON downloads, 368-event replay playback, themes, 390px responsiveness, zero console/page/API errors; uploads 8 screenshots + report.
- Packaging gate in CI: build sdist+wheel, assert static/index.html, app.js, style.css and console entry in wheel, install wheel and check linuxtrace --version; upload dist + coverage.xml.
- Gradual mypy gate: first audit 145 errors; fixed all 41 outside live scenario harness; mypy reports success on 31 source files; only linuxtrace.lab.scenarios exempted (104 dynamic-ctx errors) and tracked in docs/TYPECHECK.md. Makefile typecheck + check updated.
- Coverage gate --fail-under=44 in CI and Makefile; measured coverage 45% (4,931 statements, 2,725 missed; 79 tests).
- Community health: CODE_OF_CONDUCT (Contributor Covenant 2.1), bug/feature issue templates, PR template, Dependabot (pip + github-actions weekly).
- docs/TESTING.md (four verification layers, CI jobs, fixture description, limits), docs/TYPECHECK.md (baseline, 41 fixes, 104-error exemption, plan), docs/UPGRADE6.md (deep audit + P0/P1/P2 roadmap).
- Test: tests/test_api_cli.test_event_search_full_history (payload match, literal %, empty, semantic-diff match, AND with source+kind, q length bound); frontend contract test strengthened for routing/search/export hooks.

### Fixed
- Search response race: stale unfiltered events response could overwrite newer q-search results; added eventsReqSeq guard (found by E2E).
- Replay deep link initial focus scrolled the page away from the banner (setReplayIndex(0,true) -> false).
- mypy issues in server (overload _qint, typed query args, setattr verbose), restore (Optional narrowing/candidate path), snapshots dict annotation, CLI, timeutil, storage; no runtime behavior change.
- pyproject PEP 639 license metadata (MIT string + license-files), removed deprecated License classifier warning.

### Changed
- Version 1.4.0 -> 1.5.0; rule/scenario/engine behavior unchanged (rule v2; R3 48 runs / 873 assertions remain the latest rule acceptance record).
- CI offline job now runs lint + mypy + syntax + 79 tests + coverage gate + repo-check + packaging; README preview notes v1.5 keeps v1.4 visual design.
- Roadmap: live-VM acceptance in CI and scenarios.py split/full typing remain explicit P0 debt (docs/UPGRADE6.md §5).

## [1.4.0] — 2026-12-23 (UI/UX redesign)

### Added
- Warm editorial operations desk UI: 252px deep-forest sidebar, warm ivory canvas, teal accent with semantic green/amber/red/blue/violet, serif headings + monospace data; light/dark themes via CSS variables + localStorage.
- Persistent five-view navigation (overview / timeline / snapshots / incidents / replay) with contextual topbar, live/sync/paused/replay indicator, theme toggle, keyboard shortcuts (1–5, P, R, T, Space/arrow keys in replay).
- Overview: state-driven Hero narrative, four KPIs, four probes with role labels, disk-vs-running config cards + effectiveness criteria, collector health/sources/gaps, real 60-minute SVG pulse chart from /api/metrics (events bars + nginx error dots + incident markers), incident summary (open + resolved/unconfirmed-boot), latest 7 events.
- Timeline: source chips, kind/order/limit controls, live client search over loaded events, expandable raw payload, incremental silent prepend refresh; auto-refresh held while hovering/expanded/searching.
- Incident detail: candidate comparison pills, score rings, revision history buttons (r1/r2), boot_changed/unconfirmed notice, detection delay, action timeline, JSON evidence download, jump-to-replay; stable list DOM across auto refresh.
- Replay: first/prev/play/next/last controls + range slider + 850ms auto-step + focused event payload; fetchEventsRange cursor pagination fixes old 200-event truncation (entry incident now replays all 368 events).
- Snapshot detail: Audit operator identity, SHA/mode/uid/gid, semantic chips, text diff; actor-unknown and metadata-only states.
- API: /api/overview now includes version (used by UI and tests).
- Tests: tests/test_web_ui.py (5 frontend contract tests) + overview version test -> 78 offline tests; docs/UPGRADE5.md, docs/images/ui-v1.4/ (9 images), QA evidence artifacts/quality/ui_qa_v1.4.txt.

### Fixed
- CSS class collision ev-src "probe" vs .probe card styles.
- Pulse chart bucket timestamp unit (bars were 0 despite data).
- Revision "latest" badge wrong when viewing older revision (API returns selected revision).
- Auto-refresh DOM churn detaching click targets; mobile 390px sidebar overflow; clipped rule ids/recent timestamps; uneven overview card row heights.

### Changed
- Version 1.3.0 -> 1.4.0; rule/scenario behavior unchanged (rule v2; R3 48 runs / 873 assertions remain the latest rule acceptance record).
- README preview now uses v1.4 screenshots; CI job name updated to 78 tests.

## [1.3.0] — 2026-12-23 (engineering hardening)

### Added
- MIT LICENSE, contributor/security guides, changelog, API and operations docs, pyproject metadata and console entry point.
- GitHub Actions CI: offline unit tests, ruff lint, compileall, bash/node syntax, repository integrity check and a compile-only eBPF job.
- scripts/check_repo.py integrity checker (metadata/version, JSON, relative links, formal run integrity, no obvious credential literals).
- Safe probe-history retention: Store.prune_probe_history + linuxtrace prune (--dry-run/--confirm/--vacuum); evidence-referenced probe events are protected; CLI writes a consistent backup before deleting.
- Web security contract tests (static allowlist/traversal, headers, HEAD, write-method 405, OPTIONS, oversized URI -> 414); Permissions-Policy / Cross-Origin-Resource-Policy headers and URI length limit.
- README screenshots/visual preview and badges; dev tooling targets lint/coverage/check/repo-check/prune-dryrun.
- docs/COVERAGE.md with actual offline coverage measurement and honest breakdown (scenario harness is covered by live VM acceptance, not offline unit tests).

### Changed
- Version 1.2.0 -> 1.3.0. No rule or scenario behaviour changed in this release; analysis.rule_version remains v2 and R3 formal artifacts (commit a3f1500, 48 runs / 873 assertions) remain the acceptance record.
- Removed dead code/unused imports flagged by ruff; no user-visible behaviour change.

## [1.2.0] — 2026-12-23 (rule v2, real reboot validation)

### Added
- Candidate nginx_stopped (S15): lt-nginx active->inactive, expected port closed, target failure, backend direct healthy -> 100 strong.
- Candidate static_content_changed (S16): static content sha/deleted change + body mismatch/missing -> 100 strong; guarded static restore recovers content.
- eBPF loader heartbeat file + collector freshness check so bpf health becomes false when the loader is dead.
- Store.close_stale_open_incidents + collector _handle_boot_change: old-boot open incidents are marked resolved_by=boot_changed/unresolved-confirmed, collector.boot_changed and gap(boot_changed=true) are emitted.
- S15/S16 scenarios; tests test_engine_v2 (6) and test_boot_change (2); cleanup_default self-healing (restart nginx/bpf, guarded static restore).
- Real system reboot verification: 6 services enabled+active, audit rules loaded, bpf cgroup 2734, old incident unconfirmed-closed, history/snapshots preserved (artifacts/upgrade3).

### Changed
- rule_version v1 -> v2; missing_sources no longer demands bpf for static-only changes; ScenarioContext evidence rows normalised with points/ts_us.
- Version 1.1.0 -> 1.2.0; S01-S16 formal acceptance R3: 48/48 runs, 873/873 assertions.

## [1.1.0] — 2026-12-23 (round-2 optimization)

### Added
- Bounded live analysis window analysis.live_lookback_seconds=900 + correlation/service.py; still-open old incidents are pulled back by opened-window; offline replay remains full.
- Guarded static-page restore (role=static): content+metadata, backup, atomic install, sha/mode/uid/gid verification, rollback; S08 uses it.
- eBPF cgroup auto-follow (0.25s stat refresh) and tracefs offset static asserts.
- Collector heartbeat tails + overview healthy/tail_active/last_poll_* /api/metrics bucket fixes; CLI incident detail points/ts_us and --json.
- Regression tests for tail resume (audit/nginx_error/bpf), live window, API/CLI contract; 57 tests.
- Keep-alive benchmark v2 (--no-keepalive reproduces v1); scripts/profile_live.py + make profile-live.

### Changed
- Version 1.0.0 -> 1.1.0; R2: 42/42 runs, 744 assertions.

## [1.0.0] — 2026-12-23 (initial delivery)

- Core collector/correlation/SQLite snapshot store, read-only Web, guarded config restore, 14 live scenarios S01-S14, optional eBPF bind tracer, MHTML references and report draft.
- R1: 42/42 runs, 741 assertions; R2/R3 later extended the rule engine.
