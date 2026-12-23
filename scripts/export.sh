#!/usr/bin/env bash
# Build a submission-style, sanitized bundle under artifacts/exports/.
# The original 项目开发计划书 (contains a plaintext VM password) is intentionally NOT copied.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
NAME="LinuxTrace_submission_${STAMP}"
OUT="$ROOT/artifacts/exports/$NAME"
mkdir -p "$OUT/1.实验报告" "$OUT/2.参考资料" "$OUT/3.项目文件" "$OUT/4.其他/artifacts"
echo "== export $NAME =="
# 1. report draft (docx/pdf/md)
if [ -d "$ROOT/report" ]; then cp -a "$ROOT/report"/. "$OUT/1.实验报告"/; fi
# 2. references (Chrome-saved MHTML + references doc)
if [ -d "$ROOT/references" ]; then cp -a "$ROOT/references"/. "$OUT/2.参考资料"/; fi
cp -a "$ROOT/docs/REFERENCES.md" "$OUT/2.参考资料/REFERENCES.md" 2>/dev/null || true
# 3. source project (no .git/.venv/build outputs/env; keep tests/fixtures/docs/configs/deploy)
rsync -a   --exclude '.git' --exclude '.github' --exclude '.venv' --exclude '__pycache__' --exclude '*.pyc' --exclude '.pytest_cache'   --exclude 'artifacts' --exclude '.dev' --exclude 'bpf/lt-bpf-bind' --exclude 'bpf/*.o' --exclude 'bpf/*.skel.h'   "$ROOT/" "$OUT/3.项目文件/"
mkdir -p "$OUT/3.项目文件/.github/workflows"
cp -a "$ROOT/.github/workflows/ci.yml" "$OUT/3.项目文件/.github/workflows/ci.yml" 2>/dev/null || true
cp -a "$ROOT/.github/workflows/release.yml" "$OUT/3.项目文件/.github/workflows/release.yml" 2>/dev/null || true
cp -a "$ROOT/.github/dependabot.yml" "$OUT/3.项目文件/.github/dependabot.yml" 2>/dev/null || true
# 4. other evidence: all formal runs, screenshots, bpf, bench, csv/summary
cp -a "$ROOT/artifacts/runs" "$OUT/4.其他/artifacts/runs"
cp -a "$ROOT/artifacts/screenshots" "$OUT/4.其他/artifacts/screenshots"
cp -a "$ROOT/artifacts/bpf" "$OUT/4.其他/artifacts/bpf" 2>/dev/null || true
cp -a "$ROOT/artifacts/bench" "$OUT/4.其他/artifacts/bench" 2>/dev/null || true
cp -a "$ROOT/artifacts/perf" "$OUT/4.其他/artifacts/perf" 2>/dev/null || true
cp -a "$ROOT/artifacts/upgrade3" "$OUT/4.其他/artifacts/upgrade3" 2>/dev/null || true
cp -a "$ROOT/artifacts/quality" "$OUT/4.其他/artifacts/quality" 2>/dev/null || true
cp -a "$ROOT/artifacts/ui-e2e" "$OUT/4.其他/artifacts/ui-e2e" 2>/dev/null || true
for f in runs.csv SUMMARY.md; do [ -f "$ROOT/artifacts/$f" ] && cp -a "$ROOT/artifacts/$f" "$OUT/4.其他/artifacts/$f"; done
# 5. manifest + credential sanity
{
  echo "LinuxTrace submission bundle: $NAME"
  echo "generated_at_utc: $(date -u -Ins)"
  echo "git_commit: $(git -c safe.directory="$ROOT" -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "note: report draft is NOT laid out in the official 学生实验报告格式 - 期末大作业.doc template; current 24级 notice/deadline still to confirm."
  echo "note: the original plan markdown with plaintext VM credentials is intentionally excluded."
  echo "note: .venv, .git, per-host secrets are not included; bpf built outputs are rebuilt by sudo make setup / make bpf-build."
  echo "--- top-level files ---"
  (cd "$OUT" && find . -maxdepth 2 -type f | sort | sed 's#^./##' | head -120)
} > "$OUT/MANIFEST.txt"
# basic check: no obvious local admin temp files / env secrets
if find "$OUT" -type f \( -name '.lt_vm_pass' -o -name 'lt_ed25519' -o -name '.env' -o -name '*.pem' \) | grep -q .; then
  echo "WARN: potential secret-like file found in export bundle:"; find "$OUT" -type f \( -name '.lt_vm_pass' -o -name 'lt_ed25519' -o -name '.env' -o -name '*.pem' \); exit 3
fi
ARCHIVE="$ROOT/artifacts/exports/${NAME}.tar.gz"
tar -C "$ROOT/artifacts/exports" -czf "$ARCHIVE" "$NAME"
echo "bundle dir: $OUT"
echo "archive: $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"
if command -v zip >/dev/null 2>&1; then
  (cd "$ROOT/artifacts/exports" && zip -qr "${NAME}.zip" "$NAME") && echo "zip: $ROOT/artifacts/exports/${NAME}.zip"
fi
