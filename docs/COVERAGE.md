# Test coverage

Measured on Ubuntu 24.04 (WSL), non-root, Python 3.12, coverage.py 7.18.0.

~~~bash
PYTHONPATH=src coverage run --source=linuxtrace -m unittest discover -s tests
coverage report -m --fail-under=50
~~~

Raw table: `artifacts/quality/coverage.txt`. Last run: 2026-12-24, v1.12.1.

**Result: 134 tests, OK (2 root/bpf tests skipped when non-root). Statement coverage 55% — 5,097 statements, 2,273 missed. Threshold: 50% in CI and Makefile.**

| Area | Coverage | Notes |
|---|---:|---|
| correlation/engine.py | 93% | candidate rules v3, causal cutoff, evidence horizon, revisions, counter/missing evidence, replay determinism; per-boot (v1.9.2) |
| storage / snapshots / parsers | 85–88% | storage 87%, snapshots 87%, audit parser 85%, nginx log parser 88%, inotify 87% |
| replay.py / cli.py | 100% / 68% | replay tests; CLI commands (status/events/incidents/replay/prune/restore/action) |
| journal.py / timeutil.py / state.py | 100% / 100% / 98% | journal tail cursor and payload handling; time/ID helpers; worker generation and port state |
| overview.py / web/server.py | 91% / 74% | overview states and cross-boot applied reload history; API contracts, security headers, server-side search, static frontend contract |
| config.py / nginx_semantics.py | 78% / 83% | config validation and semantic diff |
| probes.py / actions.py | 52% / 19% | local HTTP probe tests; check/reload require root and real nginx |
| collector.py / restore.py | 20% / 67% | restore apply/rollback failure paths now fault-injected offline; live orchestration remains on the VM; two root tests skip non-root |
| lab/scenarios.py, lab/backend.py, lab/port_holder.py | 0% offline | covered by the 48 recorded VM acceptance runs, not by mocks |

The lower totals come from the live orchestration layer: the scenario harness and collector loop run against systemd, Nginx, auditd, and eBPF on the lab VM instead of being mocked. Core logic — rules, parsers, snapshot diff, journal tail, worker generation state, replay — is covered at 78–100%.

Root tests on the VM run two additional cases and are reported separately in [development/PROGRESS.md](development/PROGRESS.md). No coverage exclusions are configured for scenarios.

Frontend code is not measured by coverage.py. It is covered by the static contract tests (tests/test_web_ui.py) and 67 Playwright checks in Chromium and Firefox; see [TESTING.md](TESTING.md).
