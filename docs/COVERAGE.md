# Offline test coverage (measured, not aspirational)

Environment: Ubuntu 24.04 (WSL) non-root, Python 3.12, coverage.py 7.18.0.
Command: PYTHONPATH=src coverage run --source=linuxtrace -m unittest discover -s tests && coverage report -m --fail-under=50
Raw output: artifacts/quality/coverage.txt (full per-line table). Run: 2026-12-24 08:25 CST (v1.9.0, after timeutil/journal/state-generation tests).

**Result: 114 tests run, OK (2 skipped on non-root: inotify/root-only static restore apply). Overall statement coverage 52% (4,949 statements, 2,399 missed). CI gate: --fail-under=50; the Makefile coverage target now also enforces --fail-under=50 (it had been missing despite docs claiming it; fixed in v1.9.0).**

| Area | Coverage | Notes |
|---|---:|---|
| correlation engine | **92%** | pure rule logic, candidates v2, revisions, replay, determinism — heavily unit tested |
| storage / snapshots / parsers | **85–88%** | storage 87%, snapshots 87%, audit parser 85%, nginx log parser 88%, inotify 87% |
| replay / CLI | **100% / 68%** | replay.py 100%; cli.py 68% (status/events/incidents/replay/prune preview+guards/restore/action/bad config) |
| **journal / timeutil / state** | **100% / 100% / 98%** | v1.9: +5 journal-tail tests (cursor init/resume, unit filter, binary MESSAGE, bad ts/priority, 4000 cap, empty poll), +8 time helpers tests, +10 state generation tests (workers/main generation, changed_fields, /proc & systemctl parsing, ports helpers). These back the activation/time-proximity evidence |
| overview / Web server | 81% / 74% | API contracts, security headers, server-side q search, overview branches; 5 static frontend contract tests (no external resources, DOM-safety, responsive/theme CSS/font tokens, routing/search hooks) |
| config / nginx semantics | 78% / 83% | strict validation + semantic diff unit tests |
| collector service loop / probes / actions | 20% / 52% / 19% | **live-only orchestration**: 48 real VM runs S01–S16 ×3; probes tests cover local HTTP success/mismatch/404/refused; check/reload actions require root + real nginx |
| restore.py | 32% (non-root WSL) | live config S03/S05/S13 and static S08/S16 + root VM tests exercise full apply/rollback paths; non-root CI skips root-only apply |
| lab harness (scenarios.py 1,393 lines, backend, port_holder) | 0% offline | exercised by the 48 reproducible VM acceptance runs, not mocked in CI |
| overall | **52%** | 48% → 52% via journal/timeutil/state tests; still dominated by the live-only scenario harness + collector orchestration loops that require the real VM |

Why the number is still around half and what it means: the core correctness logic an expert would inspect (rules, parsers, snapshot diff, restore guards, journal tail, worker generation identity, time helpers) is now covered at 78–100%, while the live orchestration harness and collector loop are covered by **48 reproducible VM acceptance runs** instead of mocks.  A much higher total coverage number would require mocking systemd/nginx/audit/eBPF, which would prove less than the real runs.  This gap is documented as a known limitation: CI does not run the VM acceptance suite; it runs offline tests, lint, syntax, integrity and eBPF object compile.

On the VM as root, the two skipped root-only tests run; VM root test count is recorded in PROGRESS (v1.9.0 root run should be 114 OK).  No coverage exclusions are configured for scenarios; the 52% is honest and unadjusted.  The gate is 50% (CI + Makefile) so a regression fails the build; raise it deliberately when tests are added.

Frontend coverage: Python coverage.py does not measure JS/CSS.  The dashboard is verified by 5 static contract tests (tests/test_web_ui.py), Playwright Chromium + Firefox E2E (**67 checks each**, incl. accessibility/contrast across all five views, Chinese candidate labels, related incidents, command-free/lean shell and action-timeline regression; CI ui-e2e), and developer-side live VM QA (artifacts/quality/ui_qa_v1.4.txt, ui-v1.9 screenshots).  Reported separately and not folded into the 52% Python number.
