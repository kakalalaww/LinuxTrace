#!/usr/bin/env bash
# Remove ONLY LinuxTrace-owned units/rules/dirs; preserve artifacts/exports by default.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then echo "uninstall.sh must run as root"; exit 1; fi
echo "== LinuxTrace uninstall $(date -Ins) =="
systemctl disable --now linuxtrace-web.service linuxtrace-collector.service linuxtrace-bpf.service lt-nginx.service lt-backend.service 2>/dev/null || true
for u in lt-backend.service lt-nginx.service linuxtrace-collector.service linuxtrace-web.service linuxtrace-bpf.service; do
  rm -f "/etc/systemd/system/$u"
done
systemctl daemon-reload
rm -f /etc/audit/rules.d/linuxtrace-lab.rules
augenrules --load >/dev/null 2>&1 || true
# remove our rules directly too (only exact rules with our key)
for rule in '-w /etc/linuxtrace-lab/ -p wa -k linuxtrace_lab' '-w /var/lib/linuxtrace-lab/www/static/ -p wa -k linuxtrace_lab'; do
  auditctl -d $rule 2>/dev/null || true
done
rm -rf /opt/linuxtrace
rm -rf /etc/linuxtrace-lab /etc/linuxtrace /var/log/linuxtrace-lab /var/lib/linuxtrace-lab /run/linuxtrace-lab
if [ "${LT_PURGE_STATE:-0}" = "1" ]; then rm -rf /var/lib/linuxtrace; fi
for u in lt-nginx lt-backend lt-web; do userdel "$u" 2>/dev/null || true; done
echo "uninstalled (state preserved at /var/lib/linuxtrace unless LT_PURGE_STATE=1)"
echo "NOTE: /home/lh034/LinuxTrace repo and its artifacts were preserved."
