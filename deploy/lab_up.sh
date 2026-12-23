#!/usr/bin/env bash
# Start only the lab data-plane (backend + independent nginx); does not reset config/state.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then echo "run as root (sudo)"; exit 1; fi
systemctl start lt-backend.service lt-nginx.service
for i in $(seq 1 50); do
  a=$(curl -fsS --max-time 1 http://127.0.0.1:19090/health 2>/dev/null || true)
  b=$(curl -fsS --max-time 1 http://127.0.0.1:18080/health 2>/dev/null || true)
  if [ "$a" = "linuxtrace-ok" ] && [ "$b" = "linuxtrace-ok" ]; then echo "lab-up OK: backend 19090 + independent nginx 18080"; exit 0; fi
  sleep 0.2
done
echo "lab-up failed"; systemctl status lt-backend.service lt-nginx.service --no-pager -l || true; tail -20 /var/log/linuxtrace-lab/error.log || true; exit 1
