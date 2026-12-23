# Security Policy

LinuxTrace is a **lab / research prototype**, not a hardened production control
plane.  It is designed for a dedicated Ubuntu 24.04 VM with a read-only local
Web UI.  Still, it handles root-level collection, audit data and guarded file
restores, so security reports are welcome.

## Supported versions

| Version | Status |
|---|---|
| 1.4.x | Current |
| 1.3.x | Security fixes considered on best effort |
| 1.2.x | Historical artifacts only |
| 1.0-1.1 | Historical artifacts only |

## Reporting a vulnerability

Please **do not open a public issue** for secrets or exploitable findings.
Use GitHub **Security -> Report a vulnerability** (privately) on
[kakalalaww/LinuxTrace](https://github.com/kakalalaww/LinuxTrace) and include:

- affected version/commit and environment;
- a minimal reproduction or exact command sequence;
- expected vs observed impact;
- whether any credential or real host data was exposed.

We aim to acknowledge reports within a few days and will document fixes in the
changelog.  This is a course project maintained on a best-effort basis; no bug
bounty is offered.

## Threat model and security posture

- **Web:** loopback only (127.0.0.1:18765 by default), read-only GET/HEAD,
  no write/restore endpoints, static file allowlist, CSP,
  X-Content-Type-Options, X-Frame-Options DENY, Referrer-Policy no-referrer,
  Permissions-Policy, Cross-Origin-Resource-Policy; URI length limit; dynamic
  text rendered with textContent.  XSS/CSRF injection via API values is still
  tested at the contract level only; treat the UI as a local dashboard.
- **Collector/eBPF:** run as root to read audit.log, ss -p, eBPF tracepoints and
  project state; do not expose them to untrusted users.  eBPF loader follows the
  nginx cgroup inode and filters sys_enter/exit_bind to that cgroup.
- **Restore:** CLI-only, root-only, explicit --dry-run then --confirm; exact
  whitelisted paths, content hash/UTF-8/size checks, symlink/escape rejection,
  current-version concurrency guard, nginx -t for config candidates, atomic
  replace, backup, rollback, action log.  Static restore verifies sha and
  mode/uid/gid.  Not covered: arbitrary files, services or multi-host rollouts.
- **Retention prune:** removes only old probe.result events not referenced by
  incident evidence; keeps incidents/candidates/evidence/snapshots/actions and
  all non-probe events.  --confirm writes a consistent SQLite backup first;
  evidence-referenced probe events are FK-protected and explicitly excluded.
- **Secrets:** repository scripts/docs never contain the lab VM password or
  private keys.  The original plan document (outside the repo) does and should
  be redacted before any public sharing.

## Known limitations / out of scope

- No TLS, authentication or multi-user authorization on the Web (loopback-only
  by design; use an authenticated SSH tunnel).
- No protection against a local root attacker or compromised host/VM.
- Only one Nginx instance, one backend and one static page are modelled.
- eBPF is x86_64 + Ubuntu 24.04 / 6.8.0-163 verified only; tracefs offsets are
  compile-time checked for that ABI.
- Reboot handling closes old-boot open incidents as unconfirmed; it does not
  prove recovery.
- Benchmark claims are limited to the documented 2 vCPU VM / shortened scope.
