# Contributing to LinuxTrace

Thank you for your interest in LinuxTrace. This project is a small, safety-focused tool for Linux configuration-change auditing and incident analysis. Contributions should be reproducible, tested, and honest about what was verified.

## Development setup

~~~bash
git clone git@github.com:kakalalaww/LinuxTrace.git
cd LinuxTrace
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
make test                        # 118 offline tests (2 root/bpf tests skipped when non-root)
make lint typecheck syntax
make coverage                    # coverage.py; fail-under=50
make check                       # lint + types + syntax + tests + repo-check + replay-check
~~~

The runtime (collector, restore, Web, systemd units) targets Ubuntu 24.04 LTS on a dedicated VM. Offline tests need no VM, root, or network. Browser E2E uses the committed snapshot fixture and requires Playwright Chromium and Firefox:

~~~bash
python -m playwright install chromium firefox
make e2e
LT_E2E_BROWSER=firefox make e2e
~~~

## Ground rules

1. **Numbers must be traceable.** Performance, coverage, and accuracy statements must reference an artifact in `artifacts/` or a recorded command. Do not present planned or estimated values as results.
2. **Pure logic stays offline-testable.** Parsers, rule engine, snapshots, restore guards, and prune belong in `tests/`. Changes touching the VM require a scenario or a documented manual procedure.
3. **Rule changes require a rule version bump.** New candidates, weights, thresholds, or window semantics need a new `analysis.rule_version`, updated unit tests, a recorded live acceptance run where relevant, and a CHANGELOG entry. Existing artifacts keep their original rule version.
4. **Safety boundaries stay intact.** Restores are CLI-only, root-only, preview-then-confirm, with backup, candidate validation, and rollback. The Web UI remains read-only and loopback-only. Do not stop the system `auditd` or touch unrelated services.
5. **No secrets.** Do not commit VM passwords, private keys, tokens, or personal data. Run `python3 scripts/check_repo.py` before pushing.
6. **Small, focused commits.** One topic per commit; use `feat|fix|docs|test|chore|ci(scope): summary`. Update `CHANGELOG.md` for user-visible changes.
7. **Keep the baseline green.** Run `make check` before opening a PR; add a regression test for every bug fix.

## Pull request checklist

- [ ] `make check` passes and coverage does not regress below the gate
- [ ] Behaviour changes are reflected in README, docs, or CHANGELOG
- [ ] Rule/version implications considered; existing artifacts untouched unless intentionally regenerated
- [ ] No secrets or private data added
- [ ] Verification claims include machine, command, and artifact path

## Reporting issues

Use GitHub Issues for reproducible bugs and feature requests. For security matters, follow [SECURITY.md](SECURITY.md).
