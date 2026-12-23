#!/usr/bin/env python3
"""Generate a small reproducible summary from artifacts (no invented numbers)."""
import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts"
OUT = ART / "SUMMARY.md"


def main():
    rows = []
    p = ART / "runs.csv"
    if p.exists():
        with open(p, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    by = defaultdict(list)
    for r in rows:
        by[r.get("case_id", "?")].append(r)
    lines = ["# LinuxTrace 实测结果摘要（自动生成）", "", f"来源：artifacts/runs.csv（{len(rows)} 行）", "", "| 场景 | 运行数 | 通过 | 断言通过 | 断言失败 | top1 | 检测延迟 ms 中位数 | 恢复延迟 ms 中位数 |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for case in sorted(by):
        rs = by[case]
        passes = sum(1 for r in rs if r.get("result") == "pass")
        ap = sum(int(r.get("assertions_pass") or 0) for r in rs)
        af = sum(int(r.get("assertions_fail") or 0) for r in rs)
        top1 = [r.get("top1") for r in rs if r.get("top1") != ""]
        alert = [float(r["alert_ms"]) for r in rs if r.get("alert_ms") not in ("", None)]
        rec = [float(r["recover_ms"]) for r in rs if r.get("recover_ms") not in ("", None)]
        lines.append(f"| {case} | {len(rs)} | {passes} | {ap} | {af} | {','.join(top1) if top1 else '—'} | {statistics.median(alert):.1f} | {statistics.median(rec):.1f} |" if alert and rec else f"| {case} | {len(rs)} | {passes} | {ap} | {af} | {','.join(top1) if top1 else '—'} | — | — |")
    lines += ["", "详细每 run：artifacts/runs/<run_id>/；原始表 artifacts/runs.csv。", ""]
    b = ART / "bpf" / "summary.json"
    if b.exists():
        try:
            d = json.loads(b.read_text(encoding="utf-8"))
            lines += ["## eBPF 证据摘要", "", f"- ok={d.get('ok')}；S03 run={d.get('s03',{}).get('run_id')}；S05 run={d.get('s05',{}).get('run_id')}；S05 EADDRINUSE 次数={d.get('s05',{}).get('eadrrinuse_count')}", ""]
        except Exception:
            pass
    lines += ["## 阅读口径", "", "- 分数是规则排序权重，不是概率；结果只代表本实验 VM / 本规则版本 / 本场景。", "- 不能把任何内容当作未实测的性能提升；benchmark 见 artifacts/bench。", ""]
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
