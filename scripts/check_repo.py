#!/usr/bin/env python3
"""Lightweight repository integrity checks for CI and local make check.

Stdlib only.  Verifies metadata consistency, required docs, config JSON, relative
Markdown links, real acceptance run directories, basic shell syntax and the
absence of obvious private-key/credential literals in tracked text files.
"""
from __future__ import annotations

import csv
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
errors: list[str] = []
notes: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def ok(msg: str) -> None:
    notes.append("OK   " + msg)


def main() -> int:
    # 1) required files
    required = [
        "README.md", "LICENSE", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "AGENTS.md",
        "pyproject.toml", "Makefile", ".gitattributes", "src/linuxtrace/py.typed", "docs/README.md", "docs/DESIGN.md", "docs/EXPERIMENTS.md", "docs/RELEASING.md",
        "docs/development/README.md", "docs/development/UPGRADE2.md", "docs/development/UPGRADE3.md",
        "docs/development/UPGRADE4.md", "docs/development/UPGRADE5.md", "docs/development/UPGRADE6.md",
        "docs/development/UPGRADE7.md", "docs/development/UPGRADE8.md", "docs/development/UPGRADE9.md",
        "docs/development/UPGRADE10.md", "docs/development/PROGRESS.md", "docs/development/WORKLOAD.md",
        "docs/TESTING.md", "docs/TYPECHECK.md", "docs/REFERENCES.md", "docs/DEMO.md",
        "docs/API.md", "docs/OPERATIONS.md", "docs/COVERAGE.md", "tests/test_timeutil.py", "tests/test_journal_tail.py", "tests/test_state_generation.py", "tests/test_overview.py",
        "CODE_OF_CONDUCT.md", ".github/PULL_REQUEST_TEMPLATE.md", ".github/ISSUE_TEMPLATE/bug_report.md",
        ".github/ISSUE_TEMPLATE/feature_request.md", ".github/dependabot.yml", ".github/workflows/release.yml",
        "scripts/ui_e2e.py", "scripts/verify_runs.py", "tests/test_web_ui.py", "tests/test_prune.py", "tests/test_restore_rollback.py",
        "src/linuxtrace/__init__.py", "src/linuxtrace/correlation/engine.py", "tests/test_engine.py", "tests/test_engine_semantics.py",
        "configs/config.json", "configs/systemd/lt-nginx.service", "bpf/bind_trace.bpf.c",
        ".github/workflows/ci.yml", ".github/workflows/live-vm.yml",
    ]
    for rel in required:
        if not (ROOT / rel).exists():
            err("required file missing: " + rel)
    if not errors:
        ok(f"required files present ({len(required)})")

    # 2) version consistency
    try:
        init_s = (ROOT / "src/linuxtrace/__init__.py").read_text(encoding="utf-8")
        py_s = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        m1 = re.search(r'__version__\s*=\s*"([^"]+)"', init_s)
        m2 = re.search(r'^version\s*=\s*"([^"]+)"', py_s, re.M)
        if not m1 or not m2:
            err("version not found in __init__.py or pyproject.toml")
        elif m1.group(1) != m2.group(1):
            err(f"version mismatch: __init__={m1.group(1)} pyproject={m2.group(1)}")
        else:
            ok(f"version consistent: {m1.group(1)}")
    except Exception as exc:  # noqa: BLE001
        err(f"version check failed: {exc}")

    # 3) JSON validity and rule version
    for rel in ["configs/config.json", "artifacts/bpf/summary.json", "artifacts/bench/summary.json",
                "artifacts/upgrade3/reboot_before.json"]:
        p = ROOT / rel
        if p.exists():
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                if rel == "configs/config.json":
                    if obj.get("analysis", {}).get("rule_version") != "v3":
                        err("configs/config.json rule_version is not v3")
                    else:
                        ok("configs/config.json valid JSON, rule_version=v3")
            except Exception as exc:  # noqa: BLE001
                err(f"invalid JSON {rel}: {exc}")

    # 4) acceptance runs: rows -> directories, required files, commit, rule, counts
    runs_csv = ROOT / "artifacts/runs.csv"
    runs_dir = ROOT / "artifacts/runs"
    if runs_csv.exists() and runs_dir.is_dir():
        try:
            rows = list(csv.DictReader(runs_csv.open(encoding="utf-8")))
            dirs = {p.name for p in runs_dir.iterdir() if p.is_dir()}
            ids = {r["run_id"] for r in rows}
            missing_dirs = sorted(ids - dirs)
            extra_dirs = sorted(dirs - ids)
            if missing_dirs:
                err(f"runs.csv has {len(missing_dirs)} ids without directories: {missing_dirs[:3]}")
            if extra_dirs:
                err(f"artifacts/runs has {len(extra_dirs)} dirs not in runs.csv: {extra_dirs[:3]}")
            fails = [r["run_id"] for r in rows if r.get("result") != "pass" or r.get("cleanup") != "ok"]
            if fails:
                err(f"non-passing runs in runs.csv: {fails[:5]}")
            n_assert = sum(int(r.get("assertions_pass") or 0) for r in rows)
            n_fail = sum(int(r.get("assertions_fail") or 0) for r in rows)
            commits = sorted({r.get("commit", "") for r in rows})
            rules = sorted({r.get("rule_version", "") for r in rows})
            for r in rows:
                d = runs_dir / r["run_id"]
                for fn in ("events.jsonl", "assertions.json", "run.json", "environment.json", "commands.log"):
                    if not (d / fn).exists():
                        err(f"run {r['run_id']} missing {fn}")
                        break
            ok(f"acceptance runs: {len(rows)} rows, {len(dirs)} dirs, {n_assert} assertions passed/{n_fail} failed, commits={commits}, rules={rules}")
        except Exception as exc:  # noqa: BLE001
            err(f"acceptance run check failed: {exc}")
    else:
        notes.append("SKIP acceptance run directory not present (source archive)")

    # 5) relative Markdown links
    md_files = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "SECURITY.md", ROOT / "CHANGELOG.md"]
    md_files += sorted((ROOT / "docs").glob("*.md")) + sorted((ROOT / "report").glob("*.md"))
    link_count = 0
    broken = []
    pattern = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)")
    for md in md_files:
        if not md.exists():
            continue
        text = md.read_text(encoding="utf-8", errors="replace")
        for target in pattern.findall(text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            clean = target.split("#", 1)[0].strip("<>")
            if not clean or clean.startswith(("D:", "C:", "/home/")):
                continue
            link_count += 1
            resolved = (md.parent / clean).resolve()
            if not resolved.exists():
                broken.append(f"{md.relative_to(ROOT)} -> {target}")
    if broken:
        err(f"broken relative Markdown links ({len(broken)}): " + "; ".join(broken[:8]))
    else:
        ok(f"relative Markdown links resolve ({link_count})")

    # 5b) GitHub workflow/config YAML parses (guards against invalid workflow files that Actions rejects with 0 jobs)
    try:
        import yaml  # type: ignore[import-not-found]
    except Exception:
        notes.append("SKIP workflow YAML parse (pyyaml not installed)")
    else:
        wf_files = sorted((ROOT / ".github" / "workflows").glob("*.yml")) + [ROOT / ".github" / "dependabot.yml"]
        wf_bad = []
        for wf in wf_files:
            if not wf.exists():
                continue
            try:
                obj = yaml.safe_load(wf.read_text(encoding="utf-8"))
                if wf.parent.name == "workflows":
                    jobs = obj.get("jobs") if isinstance(obj, dict) else None
                    if not isinstance(jobs, dict) or not jobs:
                        wf_bad.append(f"{wf.name}: no jobs")
                    # 'on' must stay a mapping/list (YAML 1.1 may parse unquoted on as True in PyYAML; GitHub uses YAML 1.2)
                    elif not any(k in obj for k in ("on", True)):
                        wf_bad.append(f"{wf.name}: missing trigger")
                elif isinstance(obj, dict) and "updates" not in obj:
                    wf_bad.append(f"{wf.name}: no updates")
            except Exception as exc:  # noqa: BLE001
                wf_bad.append(f"{wf.name}: {str(exc).splitlines()[0][:160]}")
        if wf_bad:
            err("workflow YAML invalid: " + "; ".join(wf_bad))
        else:
            ok(f"workflow/dependabot YAML parses ({len(wf_files)} files, jobs checked)")

    # 6) shell syntax + JS syntax when tools are available
    for sh in sorted(list((ROOT / "deploy").glob("*.sh")) + list((ROOT / "scripts").glob("*.sh"))):
        r = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
        if r.returncode != 0:
            err(f"bash -n failed {sh.relative_to(ROOT)}: {r.stderr.strip()[:200]}")
    ok("bash -n on deploy/scripts")
    node = subprocess.run(["bash", "-lc", "command -v node || true"], capture_output=True, text=True).stdout.strip()
    if node:
        for js in (ROOT / "src/linuxtrace/web/static").glob("*.js"):
            r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
            if r.returncode != 0:
                err(f"node --check failed {js.name}: {r.stderr.strip()[:200]}")
        ok("node --check on web JS")
    else:
        notes.append("SKIP node not available")

    # 7) no obvious credential literals in code/docs (skip archived references & binary outputs)
    bad_patterns = ["BEGIN OPENSSH PRIVATE KEY", "BEGIN RSA PRIVATE KEY", "ghp_", "github_pat_", "密码lh034"]
    skip_dirs = {".git", "artifacts", "references", ".venv", "report"}
    hits = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or any(part in skip_dirs for part in p.parts) or p.name == "check_repo.py":
            continue
        if p.suffix.lower() in {".png", ".jpg", ".pdf", ".docx", ".mhtml", ".sqlite3", ".pyc", ".woff2"}:
            continue
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for pat in bad_patterns:
            if pat in txt:
                hits.append(f"{p.relative_to(ROOT)} contains {pat}")
    if hits:
        err("possible credential literal: " + "; ".join(hits[:5]))
    else:
        ok("no obvious private-key/token literals in source/docs")

    for n in notes:
        print(n)
    if errors:
        print("\nERRORS:")
        for e in errors:
            print("  - " + e)
        return 1
    print("\nrepo-check: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
