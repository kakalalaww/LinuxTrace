# Type checking (gradual, measured)

LinuxTrace uses Python 3.12 type annotations but is not yet a fully strict-typed
codebase.  v1.5.0 introduces a **real, enforced mypy gate** for all core modules
and explicitly tracks the one exempt file instead of claiming full coverage.

## How to run

~~~bash
pip install -e ".[dev]"     # includes mypy>=1.10
mypy                        # uses [tool.mypy] in pyproject.toml
make typecheck              # same command
~~~

CI offline-checks runs mypy before tests.  Config: python_version 3.12,
ignore_missing_imports=true, files=["src/linuxtrace"], and one documented
override: module linuxtrace.lab.scenarios -> ignore_errors=true.

## Baseline audit (2026-12-23 21:55 CST, v1.4.0 code)

First mypy run: **145 errors in 7 files** (no config, ignore_missing_imports):

| file | errors | outcome in v1.5.0 |
|---|---:|---|
| src/linuxtrace/lab/scenarios.py | 104 | exempted, tracked below (live-only dynamic harness) |
| src/linuxtrace/web/server.py | 20 | **fixed** (overload _qint; typed args list; setattr for verbose) |
| src/linuxtrace/restore.py | 10 | **fixed** (role str, optional candidate temp str, Optional local annotations, optional old_generation signature) |
| src/linuxtrace/snapshots.py | 7 | **fixed** (annotate base dict as dict) |
| src/linuxtrace/cli.py | 2 | **fixed** (metadata_changes or [], dict annotation) |
| src/linuxtrace/timeutil.py | 1 | **fixed** (zone: datetime.tzinfo) |
| src/linuxtrace/storage.py | 1 | **fixed** (stats: dict) |
| **total outside scenarios** | **41** | **0 remaining** |

Current run (v1.5.0): mypy -> **Success: no issues found in 31 source files**.
No runtime behaviour changed: 79 offline tests pass, ruff clean.

## Known gap (not hidden)

- src/linuxtrace/lab/scenarios.py (104 errors): live-only scenario harness uses
  a dynamic ScenarioContext (attributes such as ctx.add_assert created at
  runtime), heterogeneous assertion/history lists and some untyped lambdas.
  It is explicitly exempted via [[tool.mypy.overrides]] and NOT type-checked.
  This is the same 1.7k-line monolith documented as the main architecture debt.
- The 41 fixes are practical typing (Optional narrowing, overloads, container
  annotations), not a blanket ignore.  No other module may be added to the
  override list without updating this document and a review note.
- Not yet: strict mode (disallow_untyped_defs), typing tests/, Protocol for
  ScenarioContext, pyright/mypy on scripts/.  Planned sequence: extract a typed
  ScenarioContext protocol -> split scenario families -> enable mypy on the
  harness and scripts.

## Why this matters

A green mypy gate on the core (engine, storage, snapshots, restore, server, CLI,
timeutil, overview, collectors) catches Optional/contract regressions before
they reach the VM.  The exemption is intentionally visible in config and docs so
reviewers can judge the residual risk themselves.
