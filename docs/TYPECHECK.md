# Type checking

Since v1.6.0 every module under `src/linuxtrace` is checked by mypy with no module exemptions. The package is mypy-clean; it is not yet strict-mode typed.

~~~bash
pip install -e ".[dev]"
mypy
make typecheck
~~~

Configuration in `pyproject.toml`: `python_version = "3.12"`, `ignore_missing_imports = true`, `files = ["src/linuxtrace"]`. There are no `[[tool.mypy.overrides]]` entries and no `# type: ignore` comments in the package. Since v1.11.0 the wheel/sdist ship `linuxtrace/py.typed` (PEP 561), and CI asserts that marker is present.

## Current result

`mypy` → `Success: no issues found in 31 source files` (v1.12.2, 134 offline tests passing).

## History

| Version | Scope | Reported errors | Exemptions |
|---|---|---:|---|
| 1.4.0 | initial audit | 145 in 7 files | none configured |
| 1.5.0 | core modules fixed; scenarios excluded | 0 | lab/scenarios.py (104 suppressed) |
| 1.6.0+ | full package | 0 | none |

The v1.6 change fixed the remaining 104 errors in `lab/scenarios.py` and removed the override:

- Added typed helpers on the scenario context: `latest_snapshot()`, `require_snapshot(id)`, `require_incident(id)`, returning plain dicts and raising `ScenarioFailure` when an object is missing.
- Typed `wait_*` return values, optional baseline fields, cleanup and incident-detail payloads, and loop variables used for CSV and backup handling.
- `restore()` now accepts `snapshot_id: str | None` and rejects an empty value with a structured `RestoreError("not_found")` before any side effect.

## Boundaries

- Not strict mode: untyped parameters exist; tests and scripts are not included in the mypy file set.
- `ignore_missing_imports` is enabled; the runtime is stdlib-only.
- No pyright or type-coverage metric is reported.
