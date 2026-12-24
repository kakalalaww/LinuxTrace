# Testing & quality strategy

LinuxTrace uses four different evidence layers because no single kind of test
can prove a local audit/fault-localization tool works.  Each layer is labelled
with what it does and does not prove.

| layer | command / job | count / result | what it proves | what it does NOT prove |
|---|---|---|---|---|
| 1. Offline unit + contract tests | make test; CI offline-checks | **114 tests** (WSL 112 pass + 2 root/bpf skip; v1.9.0 root VM run recorded in PROGRESS) | parsers, rule engine v2, snapshots, guards, storage/prune, API contracts, **replay engine (100%)**, **CLI (68%)**, **journal tail (100%)**, **timeutil (100%)**, **worker-generation/state (98%)**, static frontend contract (tests/test_web_ui.py) | live nginx/auditd/eBPF behaviour; JS runtime behaviour |
| 2. Real-browser E2E (Playwright Chromium + Firefox) | make e2e; CI ui-e2e | **67 checks × 2 browsers, 0 failed**, 0 console/page/API errors | dashboard works in Chromium and Firefox against a real committed VM DB snapshot: five views, full-history search, deep links/back, revisions, downloads, replay 368-event playback, themes, responsive 390px, **all-five-view DOM accessibility + WCAG AA contrast sweep**, related-incident cross links, honest zero-candidate UI, **Inter/JetBrains Mono local fonts** | live services/collector; visual pixel diff; WebKit; full axe audit |
| 3. VM acceptance + recorded replay gate | sudo make acceptance REPEAT=3; make replay-check; CI offline-checks | R3: 48/48 runs, 873/873 assertions, cleanup 48/48; reboot test 1; **replay gate**: 48 R3 runs replay deterministically & reproduce 33/33 recorded candidate/score pairs; smoke 11/11 | live auditd/inotify/nginx/eBPF/service/audit trails and recovery; **recorded conclusions are continuously re-checked in offline CI** | replay does not prove live collection/recovery; full live acceptance still needs a dedicated root VM runner (not in GitHub Actions yet) |
| 4. Static/quality gates | ruff, mypy, compileall, bash -n, node --check, check_repo.py, package build, Release workflow | ruff clean; **mypy 31 files clean, zero module exemptions**; wheel static assets; release.yml builds+checksums+publishes on tag | lint/type/format/integrity/release packaging/release automation | SAST/DAST/CodeQL, SBOM, PyPI provenance, performance |

## Offline tests (fast, no root/VM)

~~~bash
pip install -e ".[dev]"
make test          # 114 tests; WSL non-root skips 2 root/bpf-dependent tests
make lint          # ruff E/F/I baseline
make typecheck     # mypy full package, zero module exemptions (see TYPECHECK.md)
make repo-check    # metadata, JSON, 48 run integrity, links, syntax, credential scan
make coverage      # coverage.py, fail-under=50 (CI + Makefile); current: 52% overall
make replay-check  # replay all 48 R3 run logs through rule engine + compare recorded conclusions
~~~

Coverage (2026-12-24 08:25 CST, non-root WSL): **52% overall** — 4,949 statements,
2,399 missed.  Engine 92%, storage 87%, snapshots 87%, audit parser 85%, logs
88%, inotify 87%, server 74%, overview 81%, **replay 100%, CLI 68%, journal 100%,
timeutil 100%, state 98%**; restore 32% non-root (root paths live-tested);
lab/scenarios.py and collector orchestration loops are live-only.
Gate: --fail-under=50 in CI and Makefile.  See docs/UPGRADE10.md for the v1.9
journal/timeutil/state test additions.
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
- scripts/ui_e2e.py copies it to a temp dir, runs a tiny heartbeat writer thread that refreshes only the collector heartbeat timestamp every 0.5s (so the dashboard's 3s staleness check stays alive; real events/snapshots/incidents are untouched), loads
  configs/config.json (snapshot paths stay identical, so disk-vs-running state is
  derived naturally) and serves the standard read-only Handler on an ephemeral
  loopback port.  No network, no VM, no root.
- 60 assertions per browser (Chromium + Firefox) cover: overview counts/cards/hero/sidebar; timeline 120 rows +
  browser-side q search for audit (10 historical matches outside the latest 120,
  proving server search); expand/payload; export JSON download; deep link
  #/snapshots/static-0003; deep link #/incidents/<entry> notice/revisions/JSON
  download; static incident candidate + action; push/back routing; replay deep
  link 368 events + play/pause/next + frozen indicator; theme/pause/keyboard;
  390px all five views no overflow + top nav; zero console/page/API errors.
- Added in v1.6: accessibility/contrast audit (single h1, main/nav landmarks, skip link, accessible names for buttons/links, labelled inputs/selects, WCAG AA contrast for 18 key overview text selectors) and Firefox run via LT_E2E_BROWSER=firefox; sr-only h1 added.
- Added in v1.7: modern UI redesign (Inter + JetBrains Mono self-hosted fonts, new tokens); +4 palette checks -> 61 per browser; sidebar width 240; dark bg rgb(9,11,16); contrast re-tuned. (v1.7 was historical; see next.)
- Added/removed in v1.8 (anti-overdesign audit, see docs/UPGRADE9.md): **Command Palette removed** (−4 E2E checks) because 5 nav items + shortcuts do not justify it; +3 checks: collector card shows five telemetry sources once (sidebar duplicate removed), no palette/eyebrow ornaments, plain-Chinese candidate label (“后端进程停止”); +1 regression: action timeline must read “恢复配置 …” and contain no [object HTMLElement] (real-VM bug fixed); total 60 per browser.
- Added in v1.9 (trustworthy-evidence depth, see docs/UPGRADE10.md): +1 same-window related incident shown (temp fixture copy seeds one companion; tracked fixture unchanged), +1 related-incident click/list/hash sync, +5 all-view a11y+contrast sweeps (overview/timeline/snapshots/incidents/replay; every visible text element checked against computed background, plus visible control names and input labels) = 67 per browser. The sweep caught and we fixed 3 real contrast issues (KPI dot as text, state-icon white on bright semantic color, replay-active row faint timestamps on accent-soft).
- Outputs: artifacts/ui-e2e/e2e-report.txt (Chromium, tracked) and e2e-report-firefox.txt; screenshots prefixed firefox-* for that run, uploaded as the ui-e2e-screenshots GitHub artifact (local WSL screenshots may lack CJK fonts — CI installs fonts-noto-cjk).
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

Tag v* also triggers **.github/workflows/release.yml** (v1.6.0+): check tag == package
version -> build wheel/sdist -> scripts/export.sh -> stage ASCII-named report assets +
SHA256SUMS.txt -> gh release create --generate-notes with zip/tar/wheel/sdist/pdf/docx/checksums.
The first tag-triggered run is v1.6.0 (see docs/UPGRADE7.md §4).

Observed v1.5: first push (68cb7aa) failed before starting any job because an unquoted
colon in a step name made the workflow YAML invalid (run 51351988652).  Fixed in
1499372; check_repo.py now parses workflow/dependabot YAML.  Run 51352404895 passed
all three jobs, including the first Playwright Chromium run in Actions.
Observed v1.6: run 51358793898 passed offline/bpf and Chromium E2E but failed the
Firefox E2E on `collector pill reports alive` — the fixture heartbeat had aged past
the 3s staleness threshold during cold start.  Fixed in 4a17952 with a 0.5s heartbeat
writer thread; run **51359720753** then passed all three jobs, with Chromium **and**
Firefox both 57/57 in GitHub Actions (incl. a11y/contrast), plus mypy/91 tests/R3 replay/
packaging.  v1.6.0 tags trigger the new release.yml workflow.

CI deliberately does not claim to run the root/VM acceptance suite; see
docs/UPGRADE6.md for the honest gap list and roadmap (self-hosted VM runner).

## Test discipline

- Every bug fix gets a regression test (see E2E-discovered request race below).
- Rule/scenario changes require rule_version bump + unit tests + fresh VM
  acceptance; v1.5.0 changes only UI/API search/routing/process, so R3 remains the
  latest rule acceptance record.
- Failure messages should include reproducible IDs/paths, never VM passwords or
  private keys.  See docs/TYPECHECK.md for the mypy baseline/exemption.
