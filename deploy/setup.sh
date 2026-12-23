#!/usr/bin/env bash
# LinuxTrace lab setup (run as root on the designated course VM only).
# Idempotent: creates users/dirs/venv, installs configs/units/audit rules,
# resets the controlled baseline config/static file, starts the four units.
set -euo pipefail

REPO_PATH="${LT_REPO:-/home/lh034/LinuxTrace}"
if [ "$(id -u)" -ne 0 ]; then echo "setup.sh must run as root (sudo)"; exit 1; fi
if [ ! -f "$REPO_PATH/configs/config.json" ]; then echo "repo not found at $REPO_PATH"; exit 1; fi
cd "$REPO_PATH"

echo "== LinuxTrace setup $(date -Ins) repo=$REPO_PATH =="

# 1) runtime symlink + traversal
ln -sfn "$REPO_PATH" /opt/linuxtrace
chmod o+x /home/lh034 2>/dev/null || true
chmod -R a+rX "$REPO_PATH" 2>/dev/null || true

# 2) dedicated system users (nologin)
for u in lt-nginx lt-backend lt-web; do
  if ! id -u "$u" >/dev/null 2>&1; then
    useradd --system --no-create-home --shell /usr/sbin/nologin --user-group "$u"
    echo "created user $u"
  fi
done
# ensure shared group for web/collector state access
if ! getent group lt-web >/dev/null; then groupadd --system lt-web; fi
usermod -a -G lt-web lt-web 2>/dev/null || true

# 3) directory topology
install -d -m 755 -o root -g root /etc/linuxtrace-lab /etc/linuxtrace
install -d -m 755 -o root -g root /var/log/linuxtrace-lab
install -d -m 755 -o root -g root /var/lib/linuxtrace-lab
install -d -m 755 -o root -g root /var/lib/linuxtrace-lab/www /var/lib/linuxtrace-lab/www/static
install -d -m 775 -o root -g lt-web /var/lib/linuxtrace /var/lib/linuxtrace/objects /var/lib/linuxtrace/exports
install -d -m 700 -o root -g root /var/lib/linuxtrace/restore-backups
install -d -m 755 -o root -g root /run/linuxtrace-lab
install -d -m 775 -o lt-nginx -g lt-nginx /run/linuxtrace-lab/nginx
for d in client_body proxy fastcgi uwsgi scgi; do install -d -m 775 -o lt-nginx -g lt-nginx "/run/linuxtrace-lab/nginx/$d"; done

# 4) controlled baseline files (only within lab paths)
printf 'linuxtrace-static-ok\n' > /var/lib/linuxtrace-lab/www/static/check.txt
chown root:root /var/lib/linuxtrace-lab/www/static/check.txt
chmod 644 /var/lib/linuxtrace-lab/www/static/check.txt

# 5) python venv + CLI wrapper (stdlib-only; no network required)
if [ ! -x "$REPO_PATH/.venv/bin/python" ]; then
  python3 -m venv "$REPO_PATH/.venv"
fi
cat > "$REPO_PATH/.venv/bin/linuxtrace" <<'WRAP'
#!/bin/sh
export PYTHONPATH=/opt/linuxtrace/src
exec /opt/linuxtrace/.venv/bin/python -m linuxtrace "$@"
WRAP
chmod 755 "$REPO_PATH/.venv/bin/linuxtrace"
chmod -R a+rX "$REPO_PATH/.venv" 2>/dev/null || true

# 6) configs
cp configs/config.json /etc/linuxtrace/config.json
chmod 644 /etc/linuxtrace/config.json

# 7) stop current LinuxTrace units before resetting baseline (best effort)
systemctl stop linuxtrace-web.service linuxtrace-collector.service linuxtrace-bpf.service lt-nginx.service lt-backend.service 2>/dev/null || true
systemctl disable --now nginx.service 2>/dev/null || true

# refuse to clobber unknown listeners on lab ports (cleanup should have happened)
for p in 18080 18081 19090 18765; do
  if ss -ltnH "( sport = :$p )" | grep -q .; then
    echo "ERROR: port $p is still occupied by an unknown/leftover process; refusing to start"
    ss -ltnpH "( sport = :$p )" || true
    exit 3
  fi
done

# render baseline config with the same renderer the scenarios use
PYTHONPATH="$REPO_PATH/src" python3 - <<'PY'
import sys
from linuxtrace.config import load_config
from linuxtrace.lab.nginx_config import render_nginx_config
cfg = load_config('/etc/linuxtrace/config.json')
open('/etc/linuxtrace-lab/nginx.conf', 'w').write(render_nginx_config(cfg))
PY
chown root:root /etc/linuxtrace-lab/nginx.conf
chmod 644 /etc/linuxtrace-lab/nginx.conf
# clear stale error log from previous deploys only on explicit LT_TRUNCATE_LOGS=1
if [ "${LT_TRUNCATE_LOGS:-1}" = "1" ]; then : > /var/log/linuxtrace-lab/error.log; : > /var/log/linuxtrace-lab/access.log; fi
chmod 644 /var/log/linuxtrace-lab/error.log /var/log/linuxtrace-lab/access.log

# 8) audit rules (only our key; never flush unknown rules)
install -m 644 configs/linuxtrace-lab.rules /etc/audit/rules.d/linuxtrace-lab.rules
augenrules --load >/tmp/lt_augenrules.out 2>&1 || { echo "augenrules --load failed:"; cat /tmp/lt_augenrules.out; auditctl -R configs/linuxtrace-lab.rules || true; }
if ! auditctl -l 2>/dev/null | grep -q 'linuxtrace_lab'; then
  echo "WARN: audit rules not visible after augenrules; trying auditctl -R"
  auditctl -R configs/linuxtrace-lab.rules || true
fi
echo "audit rules:"; auditctl -l 2>/dev/null | grep linuxtrace_lab || true

# 9) systemd units
install -m 644 configs/systemd/lt-backend.service /etc/systemd/system/lt-backend.service
install -m 644 configs/systemd/lt-nginx.service /etc/systemd/system/lt-nginx.service
install -m 644 configs/systemd/linuxtrace-collector.service /etc/systemd/system/linuxtrace-collector.service
install -m 644 configs/systemd/linuxtrace-web.service /etc/systemd/system/linuxtrace-web.service
install -m 644 configs/systemd/linuxtrace-bpf.service /etc/systemd/system/linuxtrace-bpf.service
systemctl daemon-reload
systemctl reset-failed linuxtrace-collector.service linuxtrace-web.service lt-nginx.service lt-backend.service 2>/dev/null || true
systemctl enable lt-backend.service lt-nginx.service linuxtrace-collector.service linuxtrace-web.service linuxtrace-bpf.service >/dev/null 2>&1 || true
# build eBPF tracer if toolchain available (optional capability, basic core works without)
if command -v clang >/dev/null 2>&1 && command -v bpftool >/dev/null 2>&1; then
  echo "building eBPF bind tracer..."
  make -C "$REPO_PATH/bpf" all >/tmp/lt_bpf_setup_build.log 2>&1 || { echo "WARN: eBPF build failed:"; tail -5 /tmp/lt_bpf_setup_build.log; }
else
  echo "WARN: clang/bpftool missing; eBPF optional build skipped"
fi

wait_http() { # url expected_body seconds
  local url="$1" expect="$2" secs="${3:-15}" i=0
  while [ $i -lt $((secs*5)) ]; do
    if curl -fsS --max-time 1 "$url" 2>/dev/null | grep -qF "$expect"; then return 0; fi
    i=$((i+1)); sleep 0.2
  done
  return 1
}

# 10) start in dependency order
systemctl restart lt-backend.service
wait_http http://127.0.0.1:19090/health linuxtrace-ok 15 || { echo "backend failed"; journalctl -u lt-backend -n 20 --no-pager; exit 4; }
systemctl restart lt-nginx.service
wait_http http://127.0.0.1:18080/health linuxtrace-ok 15 || { echo "nginx failed"; tail -30 /var/log/linuxtrace-lab/error.log || true; exit 5; }
wait_http http://127.0.0.1:18080/static/check.txt linuxtrace-static-ok 10 || { echo "static failed"; exit 6; }
if [ -x "$REPO_PATH/bpf/lt-bpf-bind" ]; then
  systemctl restart linuxtrace-bpf.service 2>/dev/null || echo "WARN: bpf service failed to start (optional)"
  sleep 0.8
fi
systemctl restart linuxtrace-collector.service
sleep 2
systemctl is-active linuxtrace-collector.service || { echo "collector failed"; journalctl -u linuxtrace-collector -n 40 --no-pager; exit 7; }
systemctl restart linuxtrace-web.service
sleep 1
if ! wait_http http://127.0.0.1:18765/api/health '"ok"' 10; then
  echo "web health failed"; curl -sS --max-time 2 http://127.0.0.1:18765/api/health || true; journalctl -u linuxtrace-web -n 30 --no-pager; exit 8
fi

echo "== listen ports =="; ss -ltnpH | grep -E '18080|18081|19090|18765' || true
echo "== service states =="; systemctl is-active lt-backend.service lt-nginx.service linuxtrace-bpf.service linuxtrace-collector.service linuxtrace-web.service 2>&1 || true
echo "== LinuxTrace setup OK $(date -Ins) =="
