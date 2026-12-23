#!/usr/bin/env bash
# Stop LinuxTrace services only; evidence/DB/artifacts/logs are preserved.
set -uo pipefail
if [ "$(id -u)" -ne 0 ]; then echo "run as root (sudo)"; exit 1; fi
# stop only project-owned helper if its identity file matches
if [ -f /run/linuxtrace-lab/port-holder.json ]; then
  python3 - <<'PY'
import json, os, signal, time
try:
    info=json.load(open('/run/linuxtrace-lab/port-holder.json'))
    pid=int(info.get('pid',0)); ticks=info.get('start_ticks')
    raw=open(f'/proc/{pid}/stat').read(); cur=int(raw[raw.rindex(')')+2:].split()[19])
    if ticks is not None and cur == ticks:
        os.kill(pid, signal.SIGTERM); time.sleep(0.3)
        print('stopped own port holder', pid)
except Exception as e:
    print('no owned port holder to stop:', e)
PY
  rm -f /run/linuxtrace-lab/port-holder.json /run/linuxtrace-lab/port-holder.pid /run/linuxtrace-lab/port-holder-ready.json
fi
systemctl stop linuxtrace-web.service linuxtrace-collector.service linuxtrace-bpf.service lt-nginx.service lt-backend.service 2>/dev/null || true
echo "LinuxTrace services stopped (evidence preserved in /var/lib/linuxtrace and artifacts/)."
