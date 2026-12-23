# Testing & quality strategy

LinuxTrace uses four different evidence layers because no single kind of test
can prove a local audit/fault-localization tool works.  Each layer is labelled
with what it does and does not prove.

| layer | command / job | count / result | what it proves | what it does NOT prove |
|---|---|---|---|---|
| 1. Offline unit + contract tests | make test; CI offline-checks | **79 tests** (WSL 77 pass + 2 root/bpf skip; VM root **79 OK** measured 2026-12-23 22:05 CST) | parsers, rule engine v2, snapshots, guards, storage/prune, API contracts, CLI, static frontend contract (tests/test_web_ui.py) | live nginx/auditd/eBPF behaviour; JS runtime behaviour |
| 2. Real-browser E2E (Playwright Chromium) | make e2e; CI ui-e2e | **51 checks, 0 failed**, 0 console/page/API errors | dashboard works in an actual browser against a real committed VM DB snapshot: five views, full-history search, deep links/back, revisions, downloads, replay 368-event playback, themes, responsive 390px | live services/collector; visual pixel diff; non-Chromium browsers |
| 3. VM acceptance + live verification | sudo make acceptance REPEAT=3; make smoke/doctor | R3: S01–S16 ×3 = 48/48 runs, 873/873 assertions, cleanup 48/48; reboot test 1; smoke 11/11 | real auditd/inotify/nginx/eBPF/service/audit trails and recovery on the lab VM | CI reproducibility (needs dedicated root VM runner; not in GitHub Actions yet) |
| 4. Static/quality gates | ruff, mypy, compileall, bash -n, node --check, check_repo.py, package build | ruff clean; mypy 31 files clean (1 exempt module, see TYPECHECK.md); wheel contains static assets | lint/type/format/integrity/release packaging | performance, security (SAST), accessibility beyond static contracts |

## Offline tests (fast, no root/VM)

~~~bash
pip install -e ".[dev]"
make test          # 79 tests; WSL non-root skips 2 root/bpf-dependent tests
make lint          # ruff E/F/I baseline
make typecheck     # mypy (gradual; see TYPECHECK.md)
make repo-check    # metadata, JSON, 48 run integrity, links, syntax, credential scan
make coverage      # coverage.py, fail-under=44; current: 45% overall
~~~

Coverage (2026-12-23 22:00 CST, non-root WSL): **45% overall** — 4,931 statements,
2,725 missed.  Engine 92%, storage 85%, snapshots 87%, audit parser 85%, logs
88%, inotify 87%, server 74%, overview 79%; restore 32% non-root (root paths are
live-tested); lab/scenarios.py and collector/journal loops are live-only.
coverage.py does not measure JS/CSS; the dashboard is covered by layer 2 instead.
See docs/COVERAGE.md and artifacts/quality/coverage.txt for the raw table.

## Playwright browser E2E (new in v1.5.0, runs in CI)

~~~bash
python -m pip install playwright
python -m playwright install --with-deps chromium
PYTHONPATH=src python3 scripts/ui_e2e.py    # or make e2e with a dev venv
~~~

- Fixture: **artifacts/upgrade3/reboot_after.sqlite3** — a real snapshot of the lab
  VM production DB after the 2026-12-23 reboot test: 528 events, 4 snapshots,
  2 incidents with two revisions each, 20 evidence rows, 1 action record.
- scripts/ui_e2e.py copies it to a temp dir, changes only the collector heartbeat
  timestamp/cycle (so the dashboard shows live collection state), loads
  configs/config.json (snapshot paths stay identical, so disk-vs-running state is
  derived naturally) and serves the standard read-only Handler on an ephemeral
  loopback port.  No network, no VM, no root.
- 51 assertions cover: overview counts/cards/hero/sidebar; timeline 120 rows +
  browser-side q search for audit (10 historical matches outside the latest 120,
  proving server search); expand/payload; export JSON download; deep link
  #/snapshots/static-0003; deep link #/incidents/<entry> notice/revisions/JSON
  download; static incident candidate + action; push/back routing; replay deep
  link 368 events + play/pause/next + frozen indicator; theme/pause/keyboard;
  390px all five views no overflow + top nav; zero console/page/API errors.
- Outputs: artifacts/ui-e2e/e2e-report.txt (tracked), 8 screenshots
  (artifacts/ui-e2e/*.png, uploaded as the ui-e2e-screenshots GitHub artifact;
  local WSL screenshots may lack CJK fonts — CI installs fonts-noto-cjk).
- Limits: fixture is a historical snapshot, so the 60-minute pulse chart has no
  events in-window (harness allows the explicit empty state); E2E does not exercise
  live services or collector writes; only Chromium is run; no pixel baseline.
  When API/UI contracts change, update the harness and/or regenerate the fixture
  from a fresh real VM snapshot.

## CI jobs (GitHub Actions, ubuntu-24.04)

1. **offline-checks** — ruff, mypy, compileall/bash -n/node --check, 79 tests with
   coverage gate 44%, check_repo.py, wheel/sdist build + assert static assets in
   wheel + linuxtrace --version; uploads coverage.xml + dist.
2. **ui-e2e** — install Playwright/Chromium + fonts-noto-cjk, run scripts/ui_e2e.py,
   upload screenshots + report.
3. **bpf-object-build** — clang + libbpf-dev compile bind_trace.bpf.o (compile-only;
   full libbpf/ringbuf execution is verified on the VM by S03/S05).

Observed: first push (68cb7aa) failed before starting any job because an unquoted
colon in a step name made the workflow YAML invalid (run 51351988652).  Fixed in
1499372 by quoting/removing it and by adding workflow/dependabot YAML parsing to
scripts/check_repo.py.  The next run **51352404895** passed all three jobs,
including the first real Playwright Chromium run in GitHub Actions
(https://github.com/kakalalaww/LinuxTrace/actions/runs/51352404895).

CI deliberately does not claim to run the root/VM acceptance suite; see
docs/UPGRADE6.md for the honest gap list and roadmap (self-hosted VM runner).

## Test discipline

- Every bug fix gets a regression test (see E2E-discovered request race below).
- Rule/scenario changes require rule_version bump + unit tests + fresh VM
  acceptance; v1.5.0 changes only UI/API search/routing/process, so R3 remains the
  latest rule acceptance record.
- Failure messages should include reproducible IDs/paths, never VM passwords or
  private keys.  See docs/TYPECHECK.md for the mypy baseline/exemption.
