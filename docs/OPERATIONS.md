# Operations guide

This guide covers the day-2 operations of the LinuxTrace experiment VM:
services, artifacts, backups, retention pruning, reboot semantics and smoke
checks.  The design and safety rules are in DESIGN.md / SECURITY.md.

## Services

| unit | role | user |
|---|---|---|
| lt-backend.service | Python backend on 127.0.0.1:19090 | lt-web-like low-privilege user |
| lt-nginx.service | independent Nginx instance, 18080 with 18081 fallback, proxy to 19090 | root master + lt-nginx workers |
| linuxtrace-bpf.service | optional eBPF bind tracer, cgroup-filtered to lt-nginx; Requires=lt-nginx | root |
| linuxtrace-collector.service | probes/snapshots/audit/log/journal/bpf tail + correlation + DB writes | root (Group lt-web) |
| linuxtrace-web.service | read-only API/UI on 127.0.0.1:18765 | lt-web |
| auditd | system service; LinuxTrace adds only its own key=linuxtrace_lab watch rules | root |

~~~bash
systemctl is-active lt-backend lt-nginx linuxtrace-bpf linuxtrace-collector linuxtrace-web auditd
sudo make doctor
make smoke
make status
~~~

The Web UI is not exposed on the network; from a workstation use
ssh -N -L 18765:127.0.0.1:18765 lh034@192.168.41.159 and open
http://127.0.0.1:18765/ .  The HTTP API is documented in docs/API.md.

## Data layout and backups

- State DB: /var/lib/linuxtrace/linuxtrace.sqlite3 (WAL).  Objects: objects/.
  Restore backups: restore-backups/.  Exports: exports/.
- Every formal scenario run writes artifacts/runs/<run_id>/ with events.jsonl,
  assertions.json, expected/actual.json, commands.log, metrics.csv,
  probes.csv, a consistent db.sqlite3 backup and restore-backups/ copies.
- Consistent SQLite backup (WAL-safe): Store.backup_to() uses the SQLite backup
  API; restore commands and prune write backups before mutation.
- Run artifacts are the evidence of record; do not edit them.  The repository
  keeps events/assertions/run logs; large db.sqlite3 files remain local/VM only
  by default (.gitignore).

## Retention / pruning old probe events

Probe events are >90% of event volume and are the only high-churn data
intentionally pruned.  The command removes only probe.result events older than
--older-than-days that are **not referenced by any incident evidence**; all
incidents, candidates, evidence, snapshots, actions, audit/bpf/nginx/log/state
events are kept.  FK constraints and an explicit NOT EXISTS guard protect
evidence.

~~~bash
# preview only (no writes)
sudo ./.venv/bin/linuxtrace --config /etc/linuxtrace/config.json prune --older-than-days 7 --dry-run
# execute: writes exports/prune-backups/linuxtrace-pre-prune-<UTC>.sqlite3 first, then prunes
sudo ./.venv/bin/linuxtrace prune --older-than-days 7 --confirm --vacuum
# machine-readable
sudo ./.venv/bin/linuxtrace prune --older-than-days 7 --dry-run --json
~~~

make prune-dryrun previews the default 7-day retention.  Deletion is idempotent;
a second run reports 0 deletable events.  --vacuum compacts the SQLite file and
can take a few seconds; run in low-traffic periods.  A cron/systemd-timer
example (not enabled by default):

~~~cron
17 3 * * * cd /home/lh034/LinuxTrace && sudo ./.venv/bin/linuxtrace prune --older-than-days 7 --confirm --vacuum >> /var/log/linuxtrace-prune.log 2>&1
~~~

The boundary is explicit: old solved incidents outside the live lookback window
are no longer revised by late evidence (offline replay over events.jsonl remains
full).  Open incidents are always pulled into the live window by opened-window.

## Restore

Only the CLI can restore, root only, exact whitelisted config/static paths:

~~~bash
sudo ./.venv/bin/linuxtrace restore --snapshot config-0001 --dry-run
sudo ./.venv/bin/linuxtrace restore --snapshot config-0001 --confirm
sudo ./.venv/bin/linuxtrace restore --snapshot static-0001 --confirm
~~~

config: content+metadata, candidate nginx -t, backup, atomic replace, HUP,
new worker generation verified, rollback on failure.  static: content+metadata,
no nginx -t/reload, sha/mode/uid/gid verified, rollback on failure.  Every
attempt writes an action.restore event.  Web has no restore endpoint.

## Reboot behaviour (v1.2.0+)

On a boot_id change the collector starts with gap=True, emits collector.gap
(boot_changed=true) and collector.boot_changed, closes still-open incidents from
the previous boot as resolved with summary.resolved_by=boot_changed and
resolution_confirmed=false (evidence/revisions retained), and continues with a
fresh real-time window for the new boot.  This is unconfirmed bookkeeping, not
a claim of recovery.  Old-boot evidence remains queryable; replay works over
saved events.jsonl.  Verified by a real systemctl reboot on 2026-12-23
(artifacts/upgrade3/, docs/development/UPGRADE3.md section 4).

## Incident response / troubleshooting

- make smoke fails: run sudo make doctor; check journalctl -u linuxtrace-{collector,web,bpf} -b and /var/log/linuxtrace-lab/error.log.
- Web returns 500/503: check linuxtrace-web logs and DB permissions (lt-web needs
  read access to state DB/WAL; directory group lt-web).  API 422 means invalid
  parameter/cursor; 404 means unknown object/route.
- Collector gap/warnings: check collector.gap / collector.warning events via
  CLI or /api/events?source=collector.  After stopping lt-nginx, Requires stops
  bpf too; start linuxtrace-bpf after lt-nginx is back (cleanup_default does this).
- eBPF unhealthy but file exists: loader heartbeat (bpf-events.jsonl.heartbeat)
  is older than 2.5s -> service dead/stale; restart linuxtrace-bpf.  cgroup id
  auto-follows inode changes; --all/--cgroup-id disable it.
- Whole-lab rollback: sudo make lab-down stops units but keeps state/evidence;
  LT_PURGE_STATE=1 sudo bash deploy/uninstall.sh removes project state as well.
- Do not stop auditd; do not delete artifacts/runs, upgrade3 or dev-runs
  (the evidence chain and reports refer to them).
