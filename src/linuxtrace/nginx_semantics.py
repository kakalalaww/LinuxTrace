"""Small, deliberately bounded Nginx config semantics extractor.

We do NOT implement a full Nginx parser.  For the controlled single-file lab
config we extract only direct `listen` ports and `proxy_pass` upstreams.  Any
unsupported constructs stay visible in the raw diff; this module never claims
to understand includes or variables.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

_LISTEN_RE = re.compile(r"^\s*listen\s+([^;]+);", re.I)
_PROXY_RE = re.compile(r"^\s*proxy_pass\s+([^;]+);", re.I)


def _strip_comment(line: str) -> str:
    """Strip a # comment outside single/double quotes (best effort)."""
    out = []
    quote = None
    for ch in line:
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
        elif ch == "#":
            break
        else:
            out.append(ch)
    return "".join(out)


def _port_from_listen(token: str) -> int | None:
    token = token.strip()
    if not token or token.startswith("unix:"):
        return None
    if token.startswith("["):
        m = re.match(r"^\[[^\]]+\]:(\d+)$", token)
        return int(m.group(1)) if m else None
    if token.isdigit():
        return int(token)
    if ":" in token:
        tail = token.rsplit(":", 1)[1]
        return int(tail) if tail.isdigit() else None
    return None


def extract_semantics(text: str | None) -> dict:
    """Extract the minimal semantics used for field-match evidence."""
    if text is None:
        return {"listen_ports": [], "upstreams": [], "lines": 0, "parsed": False}
    listen_ports: set[int] = set()
    upstreams: set[str] = set()
    for raw in text.splitlines():
        line = _strip_comment(raw).strip()
        if not line:
            continue
        m = _LISTEN_RE.match(line)
        if m:
            parts = m.group(1).split()
            if parts:
                port = _port_from_listen(parts[0])
                if port is not None:
                    listen_ports.add(port)
            continue
        m = _PROXY_RE.match(line)
        if m:
            target = m.group(1).strip().strip("'\"")
            try:
                u = urlsplit(target)
                host = u.hostname
                port = u.port or (443 if u.scheme == "https" else 80)
                if host:
                    upstreams.add(f"{host}:{port}")
            except ValueError:
                upstreams.add(target)
            continue
    return {
        "listen_ports": sorted(listen_ports),
        "upstreams": sorted(upstreams),
        "lines": len(text.splitlines()),
        "parsed": True,
    }


def semantic_diff(before: dict | None, after: dict | None) -> dict:
    before = before or {"listen_ports": [], "upstreams": []}
    after = after or {"listen_ports": [], "upstreams": []}
    b_listen = list(before.get("listen_ports", []))
    a_listen = list(after.get("listen_ports", []))
    b_up = list(before.get("upstreams", []))
    a_up = list(after.get("upstreams", []))
    listen_changed = b_listen != a_listen
    upstream_changed = b_up != a_up
    changed_fields: list[str] = []
    if listen_changed:
        changed_fields.append("listen")
    if upstream_changed:
        changed_fields.append("upstream")
    return {
        "listen_changed": listen_changed,
        "upstream_changed": upstream_changed,
        "listen_before": b_listen,
        "listen_after": a_listen,
        "upstream_before": b_up,
        "upstream_after": a_up,
        "semantic_changed": bool(listen_changed or upstream_changed),
        "changed_fields": changed_fields,
    }
