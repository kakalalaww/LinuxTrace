# Contributing to LinuxTrace

Thanks for considering a contribution.  LinuxTrace is a small, safety-oriented
tools project: **evidence over claims**.  Please keep changes reproducible and
honest about what was verified, on which machine, and in which environment.

## Development setup

~~~bash
git clone git@github.com:kakalalaww/LinuxTrace.git
cd LinuxTrace
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"          # optional tools: ruff, coverage
make test                        # 78 offline tests (WSL/Linux: 2 root/bpf-dependent skips; VM root: all pass)
make lint
make check                       # lint + syntax + tests + repo integrity
make coverage
~~~

Runtime (collector/restore/Web/systemd) targets Ubuntu 24.04 LTS on a dedicated
VM; see README and deploy/setup.sh.  Offline tests require no VM, no root and no
network.

## Ground rules

1. **No fabricated numbers.**  Performance or accuracy claims must trace to a
   committed artifact under artifacts/ (or the documented VM acceptance
   record).  Planned/estimated values are not results.
2. **Live fast, offline safe.**  Pure logic (parsers, engine, snapshots, restore
   guards, prune) belongs in unit tests under tests/.  Anything that touches the
   VM must have a matching scenario or a clearly documented manual command.
3. **Rule changes.**  Changing candidates, weights, thresholds or window
   semantics requires: a new analysis.rule_version, new/updated unit tests, a
   PROGRESS entry and a fresh live acceptance run if the change affects
   S01-S16.  Old artifacts keep their original rule_version.
4. **Safety first.**  Restores are CLI-only, root-only, preview-then-confirm,
   with backup, candidate validation and rollback.  Web stays read-only and
   loopback-only.  Never stop the system auditd or touch unrelated services.
5. **No secrets.**  Never commit VM passwords, private keys, tokens or
   unredacted personal data.  The original plan file with a plaintext lab VM
   password is kept outside the repository; do not copy it in.  Use
   scripts/check_repo.py before pushing.
6. **Small, explainable commits.**  One cohesive topic per commit, imperative
   subject (feat/fix/docs/test/chore/ci(scope): summary).  Update CHANGELOG.md
   for user-visible changes and docs/PROGRESS.md for substantive work.
7. **Keep the test baseline green.**  Run make test and make lint before a PR;
   CI runs the same checks.  Add a regression test for every bug fix.

## Pull request checklist

- [ ] make check passes (and coverage did not materially regress)
- [ ] New/changed behaviour documented (README/docs/CHANGELOG)
- [ ] Rule/version implications considered; artifacts untouched or freshly regenerated
- [ ] No secrets, no credentials, no private personal data added
- [ ] Live claims include machine, commands and artifact paths

## Reporting issues

Use GitHub Issues for reproducible bugs/feature requests.  For security
problems follow SECURITY.md (do not open a public issue for sensitive details).
