# Changelog

All notable changes to LinuxTrace are documented here.  Versions follow the
experiment/acceptance record in docs/EXPERIMENTS.md; rule changes bump
analysis.rule_version independently of the package version.

## [1.9.0] — 2026-12-24 (trustworthy evidence depth: related incidents, honest zero-candidate, all-view a11y, 114 tests / 52% coverage)

### Added
- **Related incidents**: incident detail now lists other incidents opened within ±15 s ("同时间窗的其他故障（可能同一根因）") with status, Chinese top-candidate and score; clicking opens it and syncs list/hash. On real VM data this immediately explains why one port change produced four incidents (entry + static + post-restore transients).
- **Honest zero-candidate incidents**: when no candidate reaches the evidence threshold, the UI no longer prints a misleading "首位 无候选 0/100"; it shows "未生成达到门槛的候选", explains two possible reasons (no matching config/service change in window, or startup/recovery transient) and points to read-only replay; “证据不足，不等于系统正常”. Incident list cards and mini lists hide fake 0/100 scores for such rows (show — / 未生成达到门槛的候选).
- **All-view accessibility/contrast sweep** in E2E: after the overview audit, every view (overview/timeline/snapshots/incidents/replay) is scanned for every visible text element's computed WCAG AA contrast (>=4.5 normal / >=3.0 large), accessible names on buttons/links, and labels on inputs/selects. It found and fixed 3 real contrast issues: KPI status dot rendered as colored "●" text (now a CSS dot, no text); state-banner ✓ icon white on bright semantic green/amber/red (now darker #067647/#b54708/#b42318); replay-active row faint timestamps 4.39:1 on accent-soft (now muted token). Result: 0 violations across all five views.
- **New offline tests: +23 (91 → 114)**: tests/test_timeutil.py (8: ISO/UTC/local/TZ fallback, stable ids/hashes, JSON helpers, nginx time, /proc stat parsing edges, boot_id fallback); tests/test_journal_tail.py (5: spawn/timeout/nonzero/bad-JSON handling, tail cursor init without replay, unit filtering, binary MESSAGE bytes, bad timestamp/priority, 4000-char cap, cursor persistence/resume, empty polls); tests/test_state_generation.py (10: worker/main generation identity, worker add/remove changed_fields, backend main-start generation, /proc table & child workers, systemctl property parsing/errors, port parse/flatten/no-change, collect_ports fallback). Coverage **48% → 52%** (4,949 statements / 2,399 missed; journal 100%, timeutil 100%, state 98%); gate **47 → 50** now enforced in BOTH CI and Makefile (Makefile previously lacked --fail-under; fixed).
- Real-VM v1.9 evidence screenshots: artifacts/screenshots/ui-v1.9-incidents-1440.png and ui-v1.9-incident-zero-candidate-1440.png (captured on rebooted VM; data: 4 resolved incidents incl. 2 zero-candidate transients; related links, Chinese labels, restored action timeline verified).
- docs/UPGRADE10.md (trustworthiness audit + why these were chosen over more visual churn); README/TESTING/COVERAGE/CHANGELOG/TYPECHECK/report updated for v1.9.0.

### Changed
- E2E 60 → **67 checks × Chromium + Firefox** (+1 related incident shown, +1 related click sync, +5 all-view a11y/contrast sweeps; temp fixture copy seeds one same-window companion incident only for the E2E run — tracked fixture unchanged).
- CI job/step labels refreshed: 114 tests, coverage gate 50%, mypy full-package zero-exemption label (was stale "gradual gate/core modules exempt"), Chromium 67 checks.
- Version 1.8.0 → 1.9.0; backend rule semantics/API contracts unchanged; report 30 pages updated with v1.9 compact paragraph.

## [1.8.0] — 2026-12-23 (anti-overdesign audit: lean task-first console, freshman usability)

### Removed (over-design / redundancy pruned)
- Removed the v1.7 Command Palette (HTML, ~130 lines JS, CSS, 4 E2E checks, README/docs current claims). With 5 nav items + 2 incidents + 4 snapshots and existing 1–5 and slash shortcuts, it was a big-tech ornament, not a daily need.
- Removed non-functional decoration: fake "workspace" chip (not clickable), English uppercase eyebrows on all cards/pages (PROBES/CONFIGURATION/… and view heads), duplicate sidebar telemetry card (collector alive/five sources/counts duplicated the overview collector card and pills), duplicate sidebar mode/rule pill (rule already in hero meta), topbar clock (hero/footer show update time), duplicate brand in breadcrumb, hero kicker + radial glow, sidebar keyboard-hint block, generic "Operations Console" English subtitle → Chinese "变更追踪 · 故障归因".
- Removed dead CSS rules for the above and stale updateClock call; test contract now asserts these ornaments stay gone.

### Changed (task-first layout & plain-Chinese evidence)
- Overview order now 故障态势 → 最近动态 → 业务探测 → 版本与生效状态 → 采集链路 → 系统活动: open incidents are visible above the fold instead of below it; sidebar still gives health, open-fault badge.
- Removed duplicate pulse "峰值" stat (peak stays on the chart), duplicate mini-incident score (meta now Chinese candidate + strength, score shown once on the right), shortened config "生效判据" copy.
- Candidate cards: plain-Chinese label primary ("后端进程停止", "Nginx 监听端口变更", …) with raw rule id kept as small mono tag for traceability; incident list/mini list show Chinese top-candidate; static/config roles show Chinese suffix; Audit actor label explains "登录用户 → 有效用户".
- Evidence rows redesigned human-first: +points + Chinese reason primary; rule_id + bound event id/time demoted to a compact secondary meta line; counter-evidence heading dropped raw rule ids (kept in title/JSON). Raw cand-name identifiers remain for tests/API traceability.
- Topbar Refresh becomes a normal secondary button (auto-refresh is the primary loop; no fake primary CTA); sidebar footer adds a one-line real onboarding hint: run sudo make scenario CASE=S03, then open 故障分析.
- E2E: **60 checks × Chromium + Firefox** (61 − 4 palette + 2 declutter: collector card shows five sources once & no palette/eyebrow ornaments; +1 Chinese candidate label; +1 recovery action timeline regression: reads “恢复配置 …” and contains no [object HTMLElement]) all pass; a11y/contrast still 0 violations.
- **Fixed real-VM bug found during v1.8 audit:** action timeline concatenated a DOM node with strings, rendering “[object HTMLElement]” instead of the action label; now renders Chinese action labels (校验配置 / 重载 Nginx / 恢复配置) + real command + action id, and is locked by the new E2E assertion. Fixture had not asserted action text before.

### Notes
- Version 1.7.0 → 1.8.0; backend API/rules/scenarios unchanged; 91 tests still pass. docs/UPGRADE9.md records the full KEEP/REMOVE/MERGE audit and the freshman workflow; report 30 pages updated (10.9). v1.7 Command Palette and some decorations are intentionally gone — see UPGRADE9 for why.

## [1.7.0] — 2026-12-23 (modern enterprise UI redesign)

### Added
- Complete visual redesign: "Modern Enterprise Console" — near-black #0b0e14 sidebar with indigo→violet brand gradient, cool neutral #f5f6f8 canvas, pure white cards with hairline #e6e9ef borders, restrained indigo #4f46e5 accent, semantic colors used only as small signals; light + refined dark theme re-tuned to neutral slate tokens.
- Bundled self-hosted fonts (SIL OFL): Inter variable (latin, 48KB) + JetBrains Mono variable (latin, 40KB) in src/linuxtrace/web/static/fonts/ with licenses, @font-face + preload; Chinese falls back to PingFang SC / Microsoft YaHei UI / Noto Sans CJK. Added fonts to static allowlist, MIME, package-data, wheel assertion, check_repo binary skip.
- New shell: 240px sidebar (brand, environment chip, icon nav with open-incident badge, bottom telemetry card + compact status pills + version/read-only), 56px sticky topbar (breadcrumb, command trigger, live indicator, clock, theme, pause, primary refresh).
- Command palette (Ctrl/⌘ K or topbar trigger): searches pages, incidents, snapshots with grouped results, ↑/↓/Enter/Esc and backdrop close; opens incident/snapshot deep links directly. E2E 61 checks per browser (added palette tests).
- Overview redesign: clean status hero (single concise narrative), refined KPI cards, role-labelled probe tiles with semantic icon tiles (no gradient floods), config version cards, collector source pills, modern SVG area/line activity chart (gradient area + 2px line + error/incident markers + hover titles) replacing bars, minimal incident/recent lists; card eyebrows de-numbered and copy tightened.
- Typography system: Inter display/sans (no serif), tabular numerals for values/timestamps, 10-26px deliberate scale, tighter letter-spacing on headings; raised light-theme muted/faint contrast (#5c687a/#667085) to pass WCAG AA on canvas/surface; 240px sidebar width documented in tests/docs.
- E2E compatibility: Chromium + Firefox 61/61 each, a11y/contrast audit zero violations, palette flow covered; docs/UPGRADE8.md; new real-VM screenshots ui-v1.7-*.

### Changed
- Version 1.6.1 -> 1.7.0; no backend API/rules/scenarios changes. Report 30-page draft unchanged in content (UI redesign documented in UPGRADE8/README/CHANGELOG).
- Brand favicon updated to indigo/violet gradient mark.

## [1.6.1] — 2026-12-23 (CI flake fix)

### Fixed
- Timeline auto-refresh race found by Firefox CI (run 51360424356): an in-flight silent refresh could finish after a row was expanded (or a search started) and overwrite the "展开中，列表自动刷新暂缓" meta with "每 2 秒自动拉取最新". loadEvents now (a) does not update meta on unchanged silent responses while expanded/searching, and (b) discards in-flight silent results when expanded/search state is active. User-visible behaviour otherwise unchanged; Chromium + Firefox E2E now stable (57/57 each).
- Version bumped 1.6.0 -> 1.6.1; release workflow validates tag v1.6.1 == package version.

## [1.6.0] — 2026-12-23 (full typing, replay gate, coverage, cross-browser, release automation)

### Added
- Recorded R3 replay gate in CI/Makefile: scripts/verify_runs.py replays all 48 R3 formal-run event logs (45 live logs + 3 S12 offline-replay fixtures; 2,538 events) through the deterministic rule engine twice, asserts identical summaries and reproduces 33 recorded candidate/score/classification conclusions from actual.json (48/48, 0 failures). Evidence artifacts/quality/replay_runs_r3.txt.
- tests/test_replay_engine.py (5 tests) and tests/test_cli_commands.py (7 tests): replay fixtures/determinism/missing audit/loader errors; CLI status/events/incidents/replay/prune preview & guards/restore/action/bad config. Test count 79 -> 91; coverage 45% -> 48% (4,949 statements / 2,584 missed; cli 68%, replay 100%, engine 92%); CI/Makefile coverage gate 44 -> 47.
- Cross-browser Playwright E2E: scripts/ui_e2e.py selects browser via LT_E2E_BROWSER (chromium/firefox/webkit); CI ui-e2e installs Chromium + Firefox and runs both; 57 checks per browser (51 functional + 6 accessibility/contrast).
- Accessibility: DOM audit for lang, single h1, main/nav landmarks, skip link, accessible names for buttons/links, labelled inputs/selects, and computed WCAG AA contrast for 18 key overview text selectors; added sr-only h1; darkened light-theme muted (#5c6861) and faint (#626e66) tokens to meet >=4.5:1 on canvas/surface.
- Release automation: .github/workflows/release.yml triggered by tags v*: verify tag == package version, build wheel/sdist, run scripts/export.sh, stage ASCII-named report PDF/DOCX + SHA256SUMS, create GitHub Release with --generate-notes and upload all assets via gh.
- docs/UPGRADE7.md (deep iteration audit + updated P0/P1/P2 roadmap); docs/TYPECHECK.md updated to full-package zero-exemption gate; docs/TESTING.md updated with replay gate, dual-browser E2E, release workflow.
- pyproject dev includes pyyaml; check_repo validates workflow/dependabot YAML and requires UPGRADE7/release.yml/verify_runs.py.

### Fixed
- Removed the last mypy exemption: fixed all 104 errors in lab/scenarios.py (typed ScenarioContext wrapper methods latest_snapshot/require_snapshot/require_incident, wait_* return types, explicit Optional annotations, restore() accepts snapshot_id: str | None with structured RestoreError, csv/backup variable shadowing); [tool.mypy.overrides] deleted -> mypy reports Success on all 31 source files with zero module exemptions.
- E2E a11y regex string is now raw (removed Python 3.12 invalid-escape SyntaxWarning).
- Light-theme muted/faint text contrast raised from 3.56-4.29:1 to 4.60-5.73:1 on canvas/surface for WCAG AA.

### Changed
- Version 1.5.0 -> 1.6.0; rule/scenario/engine behavior unchanged (R3 48 runs / 873 assertions remain the latest rule acceptance record; replay gate now continuously checks recorded conclusions).
- CI job names: offline-checks now lint + mypy + 91 tests + R3 replay + integrity + packaging; ui-e2e runs Chromium + Firefox.
- Remaining P0 debt explicitly unchanged: live VM acceptance not in GitHub Actions; lab/scenarios.py still a 1.7k-line file (though fully type-checked now); see docs/UPGRADE7.md section 5.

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
