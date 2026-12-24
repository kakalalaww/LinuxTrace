# Security Policy

LinuxTrace is a lab and research prototype for a dedicated Ubuntu 24.04 VM. It is not a hardened production control plane. Because it handles root-level collection, audit data, and guarded file restores, security reports are welcome.

## Supported versions

| Version | Status |
|---|---|
| 1.12.x | Current |
| 1.11.x | Security fixes on a best-effort basis |
| 1.10.x | Historical release |
| ≤ 1.9.x | Historical release |

## Reporting a vulnerability

Do not open a public issue for secrets or exploitable findings. Use GitHub **Security → Report a vulnerability** on [kakalalaww/LinuxTrace](https://github.com/kakalalaww/LinuxTrace) and include:

- affected version or commit and environment;
- a minimal reproduction or exact command sequence;
- expected and observed impact;
- whether any credential or real host data was exposed.

Reports are acknowledged on a best-effort basis. Fixes are documented in the changelog. No bug bounty is offered.

## Security model

- **Web UI:** loopback only (`127.0.0.1:18765` by default); GET/HEAD only; no write or restore endpoints; static-file allowlist; CSP, X-Content-Type-Options, X-Frame-Options DENY, Referrer-Policy, Permissions-Policy, Cross-Origin-Resource-Policy; URI length limit; dynamic text rendered through textContent. XSS/CSRF handling over API values is covered at the contract level; treat the UI as a local dashboard.
- **Collector and eBPF:** run as root to read audit.log, socket ownership (`ss -p`), eBPF tracepoints, and project state. Do not expose them to untrusted users. The eBPF loader follows the Nginx cgroup inode and filters `sys_enter/exit_bind` to that cgroup.
- **Restore:** CLI-only, root-only, explicit `--dry-run` then `--confirm`; exact whitelisted paths; content hash, UTF-8, and size checks; symlink/escape rejection; current-version concurrency guard; `nginx -t` candidate validation; atomic replace, backup, rollback, and action log. Static restore verifies SHA-256, mode, uid, and gid. Arbitrary files, services, and multi-host rollouts are out of scope.
- **Retention prune:** removes only old `probe.result` events not referenced by incident evidence. Incidents, candidates, evidence, snapshots, actions, and all non-probe events are kept. `--confirm` writes a consistent SQLite backup first; evidence-referenced events are protected by foreign keys and explicit exclusion.
- **Secrets:** repository scripts and docs do not contain the lab VM password or private keys. The original planning document, kept outside the repository, contains a plaintext lab credential and should be redacted before any public sharing.

## Out of scope

- No TLS, authentication, or multi-user authorization on the Web UI; use an authenticated SSH tunnel.
- No protection against a local root attacker or a compromised VM.
- One Nginx instance, one backend, and one static page are modeled.
- eBPF is verified only on x86_64 Ubuntu 24.04 with kernel 6.8.0-163; tracefs offsets are compile-time checked for that ABI.
- Reboot handling closes old-boot open incidents as unconfirmed; it does not prove recovery.
- Benchmark results apply only to the documented 2 vCPU VM and benchmark scope.
