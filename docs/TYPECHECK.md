# Type checking — full package, zero module exemptions (v1.6.0)

LinuxTrace is not yet "strict" typed, but since v1.6.0 **every module under
src/linuxtrace is type-checked with mypy and no file is exempted**.  The prior
v1.5 exemption for the live scenario harness has been removed.

## How to run

~~~bash
pip install -e ".[dev]"     # includes mypy>=1.10
mypy                        # uses [tool.mypy] in pyproject.toml
make typecheck
~~~

Config: python_version = "3.12", ignore_missing_imports = true,
files = ["src/linuxtrace"].  There are no [[tool.mypy.overrides]] and no
ignore_errors anywhere.  CI offline-checks runs mypy before tests.

## History / measured baseline

| version | scope | errors | exemptions |
|---|---|---:|---|
| v1.4.0 initial audit | whole package, no config | **145** in 7 files | none configured yet |
| v1.5.0 | core 41 fixes; scenarios 104 exempted | 0 reported | 1 module (lab/scenarios.py, 104 hidden errors) |
| **v1.6.0** | core 41 + scenarios 104 fixed | **0** | **none** — mypy: Success, no issues found in 31 source files |

### What v1.6 changed in lab/scenarios.py (104 errors -> 0)

- Added non-Optional wrappers on ScenarioContext: latest_snapshot() -> dict,
  require_snapshot(id) -> dict, require_incident(id) -> dict.  They raise
  ScenarioFailure when the object is missing (same success-path behaviour,
  clearer failure than a raw TypeError).
- wait_new_snapshot/wait_events/wait_probe/wait_incident return dict instead of
  inferred Optional/Any; baseline_sha, baseline_worker_gen, reset_info have
  explicit Optional annotations; cleanup info dict, get_incident_detail dict,
  incs_detail list and local variables typed; csv writer and backup-file loop
  variables no longer shadow each other.
- restore() in linuxtrace.restore now accepts snapshot_id: str | None and raises
  a structured RestoreError("not_found") for empty/None instead of failing later;
  callers passing a stored Optional id type-check without ignores.
- No # type: ignore and no per-module overrides are used in src/linuxtrace.
- Behaviour verified: 114 offline tests pass (v1.9.0), ruff clean, R3 replay gate 48/48
  deterministic & 33/33 candidate pairs reproduced.  The real-VM 48-run
  acceptance was not re-run for this type-only change (R3 artifacts remain the
  latest rule record; see docs/UPGRADE7.md roadmap for the R4/live-VM trigger).

## What is still not covered (honest boundary)

- Not strict: no disallow_untyped_defs / strict = true; many functions still
  have untyped parameters (pred lambdas in scenario contexts etc.).  This is a
  "all package modules mypy-clean" gate, not "fully strict typed".
- tests/ and scripts/ are not in mypy files (linted by ruff instead).
- ignore_missing_imports=true (no third-party stubs); runtime only stdlib.
- No pyright/mypy duplicate run; no type coverage metric.

## Next steps

Enable a strict-mode subset incrementally (engine, storage, restore first), add
tests/scripts to mypy, and consider pyright in CI only after the above is clean.
The larger P0 remains splitting lab/scenarios.py by scenario family; it is now
fully typed, which makes that refactor safer.
