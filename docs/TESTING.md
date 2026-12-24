# Testing and quality strategy

LinuxTrace uses four verification layers. Each layer has a defined purpose and a known boundary.

| Layer | Command / CI job | Current result | Covers | Does not cover |
|---|---|---|---|---|
| Offline unit and contract tests | `make test`; CI `offline-checks` | **134 tests** (132 pass + 2 root/bpf skips on WSL; root pass on the VM) | parsers, rule engine v3 (causal cutoff, evidence horizon, independent evidence, tie-aware reporting), cross-boot replay/overview history, audit rotation/partial groups, snapshots, restore guards, storage/prune, API contracts, replay engine, evidence-contract + metamorphic audit, CLI, journal tail, timeutil, worker-generation state, static frontend contract, Host allowlist | live nginx/auditd/eBPF behaviour; JS runtime |
| Browser E2E | `make e2e`; CI `ui-e2e` | **67 checks × Chromium and Firefox**, 0 failures, 0 console/page/API errors | five views, full-history search, hash routing, revisions, JSON downloads, replay playback, related-incident links, zero-candidate state, responsive 390px, all-view accessibility and WCAG AA contrast, local fonts | live collector/services; WebKit; pixel-diff visual regression; full axe ruleset |
| VM acceptance and recorded replay gate | `sudo make acceptance REPEAT=3`; `make replay-check`; CI `offline-checks` | R7 (v1.12.0, commit e098cd6, rule v3): 48/48 runs, 873/873 assertions, cleanup 48/48, reboot test 1 (R3 historical); replay gate: 48 runs, 2,577 events, 33/33 recorded candidate pairs reproduced, 51 candidates pass evidence-contract audit, 192 metamorphic checks pass | real auditd/inotify/nginx/eBPF/service/audit trails and recovery; recorded conclusions re-checked in CI; order/time/source-ablation invariance | replay does not prove live collection or recovery; live acceptance needs the lab VM, not GitHub-hosted runners |
| Static checks and packaging | ruff, mypy, syntax checks, repo-check, build, release workflow | ruff clean; mypy 31 files with zero module exemptions; wheel/sdist include static assets and fonts; Release workflow publishes on tags | lint, types, syntax, repository integrity, packaging, release automation | SAST/DAST, SBOM, provenance, performance regression |

## Offline tests

~~~bash
pip install -e ".[dev]"
make test          # 134 tests; two root/bpf-dependent tests skip when non-root
make lint          # ruff (E/F/I baseline)
make typecheck     # mypy; full package, zero module exemptions
make syntax        # compileall, bash -n, node --check
make repo-check    # required files, version, JSON, R7 integrity, links, YAML, credential scan
make coverage      # coverage.py; fail-under=50
make replay-check  # replay all 48 R7 run logs, compare conclusions, audit evidence contracts + metamorphic checks
~~~

Test count by area:

- Rule engine and replay: `test_engine.py`, `test_engine_v2.py`, `test_engine_semantics.py`, `test_boot_change.py`, `test_replay_engine.py`
- Overview history: `test_overview.py`
- Collector parsers and state: `test_parsers.py`, `test_journal_tail.py`, `test_state_generation.py`, `test_timeutil.py`, `test_tail_resume.py`, `test_inotify.py`
- Snapshots, restore/rollback, pruning: `test_config_snapshots.py`, `test_restore_guards.py`, `test_restore_rollback.py`, `test_prune.py`
- API, CLI, frontend contract: `test_api_cli.py`, `test_cli_commands.py`, `test_web_security.py`, `test_web_ui.py`

Coverage on the non-root WSL environment is **55%** (5,097 statements, 2,273 missed), above the **50%** threshold enforced by CI and `make coverage`. See [COVERAGE.md](COVERAGE.md).

## Browser E2E

Playwright runs the real frontend against a read-only server serving the committed VM snapshot fixture `artifacts/upgrade3/reboot_after.sqlite3`. A temporary copy is used; a small heartbeat writer keeps the collector-freshness check active during the run. One companion incident is inserted into the temporary copy to exercise the same-window related-incident link. The tracked fixture is not modified.

~~~bash
python -m playwright install chromium firefox
make e2e                                  # Chromium
LT_E2E_BROWSER=firefox make e2e           # Firefox
~~~

Coverage of the 67 checks:

- Overview: five views/nav, four probes, six cards, telemetry sources, collector state, hero, recent events, incident summary, pulse summary, layout width, card overflow, dark theme, 390px layout.
- Timeline: 120 rows, source chips, full-history search, payload expand, auto-refresh hold, JSON export (120 events and filters).
- Snapshots: deep link, detail, diff, Audit identity.
- Incidents: deep link, revisions r1/r2, boot-changed notice, five evidence reasons, Chinese candidate label, related incidents and cross-link, JSON download.
- Replay: deep link with 368 events, frozen candidate/evidence, playback, pause, step navigation, auto-refresh freeze.
- Accessibility: single h1, main/nav landmarks, skip link, accessible names for controls, labelled inputs, WCAG AA contrast audit on overview and all five views (539 controls checked).
- Regression: action timeline renders labels and commands without `[object HTMLElement]`.

Reports: `artifacts/ui-e2e/e2e-report.txt` and `artifacts/ui-e2e/e2e-report-firefox.txt`. Screenshots are written under `artifacts/ui-e2e/` and uploaded by CI.

## VM acceptance

~~~bash
sudo make setup
make doctor
make smoke
make scenario CASE=S03                          # single real scenario
sudo make acceptance REPEAT=3                   # S01–S16 × 3: 48 runs, writes artifacts/runs.csv
sudo make acceptance REPEAT=1 CASE=S05          # see `make help` for targets
make replay-check
~~~

Each run executes setup → baseline → action → observe → assert → cleanup and stores its evidence under `artifacts/runs/<run_id>/`: `events.jsonl`, `assertions.json`, `expected.json`, `actual.json`, `metrics.csv`, `probes.csv`, commands log, consistent SQLite backup, and restore backups.

R7 is the current recorded acceptance baseline: v1.12.0, commit `e098cd6`, 48 runs across S01–S16, 873 passed assertions, rule version v3. R6 (v1.11.0) and earlier maintain the historical rule-v3/v2 baselines, early-release notes and failure samples in [EXPERIMENTS.md](EXPERIMENTS.md) and `development/UPGRADE*.md`.


## Self-hosted live VM verification

`.github/workflows/live-vm.yml` is a manual (`workflow_dispatch`) workflow that runs on the registered Ubuntu 24.04 lab VM (`self-hosted`, `Linux`, `X64`, `linuxtrace-vm`). It deploys the dispatched commit to `/home/lh034/LinuxTrace`, runs root unit tests + smoke, optionally runs S01–S16 live acceptance, and uploads raw logs plus `runs.csv`/`SUMMARY.md` as the `live-vm-<run_id>` artifact. It never commits results or modifies rule data on main. Only dispatch it from `main`; the workflow is restricted to the canonical repository and the runner holds no repository write token beyond the checkout read scope.

Runner install is a one-time VM administration step (`actions-runner` under `/home/lh034` as a systemd service); it is not provisioned by this repository and is not needed for offline CI. GitHub-hosted `CI` remains the merge gate; the self-hosted result is an additional on-demand evidence run.

**Verified run (2026-12-24):** first dispatch `51582346111` on `5c001ef` failed 9/16 only on `audit_identity_auid_known`: a systemd-launched runner starts with Linux audit loginuid unset, unlike a human sudo session. The acceptance step now seeds `/proc/self/loginuid` with the lab login uid (uid remains root). Dispatch `51583045583` on `fb220db` succeeded: **16/16 runs, 291/291 assertions, 16/16 cleanup**, artifact `live-vm-51583045583`; accompanying CI `51583023949` also succeeded. The failed run is retained in GitHub Actions history, not deleted or overwritten.

**Correction — eBPF deploy coverage (2026-12-24):** run `51583045583` passed 16/16 but its `rsync --delete` removed the untracked built `bpf/lt-bpf-bind` binary. The pre-existing process kept the old service active for smoke, and repeat=1 acceptance did not assert eBPF evidence, so that run did not cover eBPF. The workflow now excludes `bpf/lt-bpf-bind`, `bpf/*.o`, `bpf/*.skel.h`, restarts collector/web, checks eBPF active after deploy, runs `scripts/bpf_test.py` after acceptance and uploads `lt-live-bpf.log` + `summary.json`. Dispatch `51584936645` on `615be6e` succeeded with **16/16 runs, 291/291 assertions, 16/16 cleanup and eBPF checks PASS** (artifact `live-vm-51584936645`); it includes `lt-live-bpf.log` and `summary.json`.

## CI and release

`.github/workflows/ci.yml` runs on every push and pull request:

1. `offline-checks` — ruff, mypy, syntax checks, 134 tests with coverage gate 50%, R7 replay/evidence-contract/metamorphic gate, repository integrity, wheel/sdist build and static-asset verification.
2. `ui-e2e` — Chromium and Firefox E2E against the fixture; uploads screenshots and reports.
3. `bpf-object-build` — clang compiles the eBPF object (compile check only).

Tag pushes (`v*`) trigger `.github/workflows/release.yml`: verify tag matches package version, build wheel/sdist, run `scripts/export.sh`, create SHA256SUMS, and publish a GitHub Release with all assets.

## Known test boundaries

- Full live acceptance (S01–S16 × 3) runs on the lab VM and is not executed by GitHub-hosted runners.
- E2E uses a historical snapshot fixture, not live services; WebKit and pixel-diff visual regression are not covered.
- The accessibility audit is DOM- and computed-style-based; it is not a full axe-core or screen-reader certification.
- Coverage is dominated by the 1,393-line live scenario harness and collector orchestration, which are exercised on the VM rather than by mocks.
