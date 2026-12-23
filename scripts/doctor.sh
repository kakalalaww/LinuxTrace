#!/usr/bin/env bash
# LinuxTrace doctor: environment / services / ports / BPF capability self-check.
# Read-only. Run with sudo for full audit/BPF detail: sudo bash scripts/doctor.sh
set -uo pipefail
fail=0
say() { printf '%s\n' "$*"; }
check_cmd() {
  local c="$1" req="$2"
  if command -v "$c" >/dev/null 2>&1; then say "  [OK]   $c: $(command -v "$c")"; else say "  [MISS] $c ($req)"; [ "$req" = "required" ] && fail=1; fi
}
say "== LinuxTrace doctor $(date -Ins) =="
say "-- OS / kernel / resources --"
if [ -r /etc/os-release ]; then . /etc/os-release; say "  $PRETTY_NAME | kernel $(uname -r) | $(uname -m) | PID1=$(ps -p 1 -o comm= | tail -1)"; fi
say "  cpu=$(nproc) mem_total_kib=$(awk '/MemTotal/{print $2}' /proc/meminfo) root=$(df -h / | awk 'NR==2{print $4" free of "$2}')"
say "-- required commands --"
for c in python3 systemctl nginx auditctl ausearch augenrules journalctl ss curl; do check_cmd "$c" required; done
say "-- optional commands --"
for c in clang gcc make bpftool sqlite3 git; do check_cmd "$c" optional; done
say "-- LinuxTrace files --"
for p in /etc/linuxtrace/config.json /etc/linuxtrace-lab/nginx.conf /var/lib/linuxtrace-lab/www/static/check.txt /var/log/linuxtrace-lab/error.log /var/lib/linuxtrace/linuxtrace.sqlite3 /opt/linuxtrace/bpf/lt-bpf-bind; do
  if [ -e "$p" ]; then say "  [OK]   $p"; else say "  [WARN] $p missing"; fi
done
say "-- systemd units --"
for u in lt-backend.service lt-nginx.service linuxtrace-bpf.service linuxtrace-collector.service linuxtrace-web.service; do
  printf '  %-32s %s\n' "$u" "$(systemctl is-active "$u" 2>/dev/null || true)"
done
say "-- listening ports --"
ss -ltnH 2>/dev/null | awk '{print $4}' | grep -E ':(18080|18081|19090|18765)$' | sed 's/^/  /' || say "  (none of 18080/18081/19090/18765 listening)"
say "-- HTTP contract --"
for u in http://127.0.0.1:19090/health http://127.0.0.1:18080/health http://127.0.0.1:18080/static/check.txt; do
  printf '  %-58s -> %s\n' "$u" "$(curl -sS --max-time 2 -o /tmp/lt_doc_body -w '%{http_code}' "$u" 2>/dev/null || echo ERR) $(head -c 40 /tmp/lt_doc_body 2>/dev/null | tr '\n' ' ')"
done
say "-- audit rules (our key only) --"
if auditctl -l >/tmp/lt_doc_audit 2>/dev/null; then grep linuxtrace_lab /tmp/lt_doc_audit | sed 's/^/  /' || say "  [WARN] no linuxtrace_lab rules visible"; else say "  [SKIP] auditctl requires root (rerun with sudo)"; fi
say "-- BPF capability --"
if [ -r /sys/kernel/btf/vmlinux ]; then say "  [OK]   BTF readable"; else say "  [WARN] BTF missing"; fi
if [ -d /sys/kernel/tracing/events/syscalls ]; then say "  [OK]   tracefs syscall events visible"; elif [ "$(id -u)" -eq 0 ]; then say "  [WARN] tracefs syscall listing missing"; else say "  [SKIP] tracefs listing needs root"; fi
if [ -x /opt/linuxtrace/bpf/lt-bpf-bind ]; then say "  [OK]   lt-bpf-bind built"; else say "  [WARN] eBPF binary not built (optional; make bpf-build)"; fi
if [ "$(id -u)" -eq 0 ]; then
  say "-- auditd / kernel audit detail --"
  auditctl -s 2>&1 | head -6 | sed 's/^/  /'
  say "-- bpf service state (optional) --"
  systemctl is-active linuxtrace-bpf.service >/dev/null 2>&1 && say "  [OK]   linuxtrace-bpf active" || say "  [WARN] linuxtrace-bpf not active"
fi
if [ "$fail" -eq 0 ]; then say "== doctor: REQUIRED OK =="; else say "== doctor: MISSING REQUIRED ITEMS =="; fi
exit "$fail"
