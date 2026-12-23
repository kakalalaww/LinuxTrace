# Changelog

All notable changes to LinuxTrace are documented here.  Versions follow the
experiment/acceptance record in docs/EXPERIMENTS.md; rule changes bump
analysis.rule_version independently of the package version.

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
