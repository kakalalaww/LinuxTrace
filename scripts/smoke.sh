#!/usr/bin/env bash
# LinuxTrace smoke check (run after setup / make start). Exits nonzero on failure.
set -uo pipefail
CONFIG="${CONFIG:-/etc/linuxtrace/config.json}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLI="$ROOT/.venv/bin/linuxtrace"
pass=0; fail=0
ok(){ echo "  [PASS] $1"; pass=$((pass+1)); }
bad(){ echo "  [FAIL] $1"; fail=$((fail+1)); }
echo "== LinuxTrace smoke $(date -Ins) =="
for u in lt-backend lt-nginx linuxtrace-collector linuxtrace-web; do
  if [ "$(systemctl is-active $u.service 2>/dev/null)" = "active" ]; then ok "service $u active"; else bad "service $u not active"; fi
done
[ "$(systemctl is-active linuxtrace-bpf.service 2>/dev/null)" = "active" ] && ok "optional eBPF service active" || echo "  [INFO] optional eBPF service not active"
for u in http://127.0.0.1:19090/health http://127.0.0.1:18080/health http://127.0.0.1:18080/static/check.txt; do
  code=$(curl -sS --max-time 2 -o /tmp/lt_smoke_body -w '%{http_code}' "$u" 2>/dev/null || echo 000)
  if [ "$code" = "200" ]; then ok "HTTP 200 $u ($(head -c 40 /tmp/lt_smoke_body | tr '\n' ' '))"; else bad "HTTP $code $u"; fi
done
if curl -fsS --max-time 2 http://127.0.0.1:18765/api/health | grep -q '"ok": true'; then ok "web /api/health ok"; else bad "web /api/health failed"; fi
if "$CLI" --config "$CONFIG" status >/tmp/lt_smoke_status 2>/tmp/lt_smoke_status_err; then ok "CLI status works"; else bad "CLI status failed: $(head -c 200 /tmp/lt_smoke_status_err)"; fi
if "$CLI" --config "$CONFIG" doctor >/tmp/lt_smoke_doc 2>&1; then ok "CLI doctor ok"; else echo "  [INFO] CLI doctor reports missing optional items (see make doctor)"; fi
echo "smoke: pass=$pass fail=$fail"
[ $fail -eq 0 ]
