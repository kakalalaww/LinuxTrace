# Offline test coverage (measured, not aspirational)

Environment: Ubuntu 24.04 (WSL) non-root, Python 3.12, coverage.py 7.18.0.
Command: PYTHONPATH=src coverage run --source=linuxtrace -m unittest discover -s tests && coverage report -m
Raw output: artifacts/quality/coverage.txt (full per-line table). Run: 2026-12-23 21:40 CST (v1.4.0, after UI rewrite + 6 new tests).

**Result: 78 tests run, OK (2 skipped on non-root: inotify/root-only static restore apply). Overall statement coverage 44% (4,923 statements, 2,736 missed).**

| Area | Coverage | Notes |
|---|---:|---|
| correlation engine | **92%** | pure rule logic, candidates v2, revisions, replay, determinism — heavily unit tested |
| storage / snapshots / parsers | **85–88%** | storage 85%, snapshots 87%, audit parser 85%, nginx log parser 88%, inotify 87% |
| overview / Web server | 79% / 74% | API contracts, security headers/405/404/422/414, incident evidence shape, overview version field; new tests/test_web_ui.py adds 5 static frontend contract tests (views, module hooks, no external resources, DOM-safety, responsive/theme CSS) |
| config / nginx semantics | 78% / 83% | strict validation + semantic diff unit tests |
| collector service loop / journal / lab harness | 20% / 12% / 0% | **live-only**: 48 real VM runs S01–S16 ×3; not executed in offline CI |
| restore.py | 32% (non-root WSL) | live config S03/S05/S13 and static S08/S16 + root VM unit tests exercise full apply/rollback paths; non-root CI skips root-only apply |
| overall | **44%** | dominated by 1,377-line scenario harness + collector/journal loops that require the real VM |

Why the number is low and what it means: the core correctness logic an
expert would inspect (rules, parsers, snapshot diff, restore guards) is covered
at 85–92%, while the live orchestration harness and collector loop are covered
by **48 reproducible VM acceptance runs** instead of mocks.  A high total
coverage number would require mocking systemd/nginx/audit/eBPF, which would
prove less than the real runs.  This gap is documented as a known limitation:
CI does not run the VM acceptance suite; it runs offline tests, lint, syntax,
integrity and eBPF object compile.

On the VM as root, the two skipped root-only tests run (total 78 OK, measured
VM 21:36 CST); coverage in that run would be slightly higher (static
restore apply + inotify).  No coverage exclusions are configured for scenarios;
the 44% is honest and unadjusted.


Frontend coverage: Python coverage.py does not measure JS/CSS.  The v1.4 dashboard is verified by 5 static contract tests (tests/test_web_ui.py) plus real-browser Playwright QA on the VM (artifacts/quality/ui_qa_v1.4.txt: console 0 errors, 7 viewport sizes, 5 views, live interactions).  This is reported separately and not folded into the 44% Python number.
