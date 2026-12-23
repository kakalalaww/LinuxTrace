# Offline test coverage (measured, not aspirational)

Environment: Ubuntu 24.04 (WSL) non-root, Python 3.12, coverage.py 7.18.0.
Command: PYTHONPATH=src coverage run --source=linuxtrace -m unittest discover -s tests && coverage report -m
Raw output: artifacts/quality/coverage.txt (full per-line table). Run: 2026-12-23 22:00 CST (v1.5.0, after server-side q search + deep links + E2E work + 1 new API test).

**Result: 79 tests run, OK (2 skipped on non-root: inotify/root-only static restore apply). Overall statement coverage 45% (4,931 statements, 2,725 missed). CI/Makefile gate: --fail-under=44.**

| Area | Coverage | Notes |
|---|---:|---|
| correlation engine | **92%** | pure rule logic, candidates v2, revisions, replay, determinism — heavily unit tested |
| storage / snapshots / parsers | **85–88%** | storage 85%, snapshots 87%, audit parser 85%, nginx log parser 88%, inotify 87% |
| overview / Web server | 79% / 74% | API contracts, security headers/405/404/422/414, incident evidence shape, overview version field, server-side q search (payload/kind/source/service/source_id/event_id, literal instr, q length bound, combined filters), events request sequence race guard; tests/test_web_ui.py adds 5 static frontend contract tests (views, module hooks, no external resources, DOM-safety, responsive/theme CSS, routing/search hooks) |
| config / nginx semantics | 78% / 83% | strict validation + semantic diff unit tests |
| collector service loop / journal / lab harness | 20% / 12% / 0% | **live-only**: 48 real VM runs S01–S16 ×3; not executed in offline CI |
| restore.py | 32% (non-root WSL) | live config S03/S05/S13 and static S08/S16 + root VM unit tests exercise full apply/rollback paths; non-root CI skips root-only apply |
| overall | **45%** | dominated by 1,377-line scenario harness + collector/journal loops that require the real VM; +1 API test raised 44->45 |

Why the number is low and what it means: the core correctness logic an
expert would inspect (rules, parsers, snapshot diff, restore guards) is covered
at 85–92%, while the live orchestration harness and collector loop are covered
by **48 reproducible VM acceptance runs** instead of mocks.  A high total
coverage number would require mocking systemd/nginx/audit/eBPF, which would
prove less than the real runs.  This gap is documented as a known limitation:
CI does not run the VM acceptance suite; it runs offline tests, lint, syntax,
integrity and eBPF object compile.

On the VM as root, the two skipped root-only tests run (total 79 OK, measured
VM 22:05 CST); coverage in that run would be slightly higher (static
restore apply + inotify).  No coverage exclusions are configured for scenarios;
the 45% is honest and unadjusted.  The CI gate is 44% so a small regression fails the build; raise it deliberately when tests are added.


Frontend coverage: Python coverage.py does not measure JS/CSS.  The v1.4/v1.5 dashboard is verified by 5 static contract tests (tests/test_web_ui.py), developer-side Playwright QA on the live VM (artifacts/quality/ui_qa_v1.4.txt), and — since v1.5.0 — a real Playwright Chromium E2E job in GitHub Actions (scripts/ui_e2e.py, 51 checks against the committed VM DB fixture; see docs/TESTING.md).  This is reported separately and not folded into the 45% Python number.
