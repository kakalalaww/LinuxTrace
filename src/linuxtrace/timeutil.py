"""Time, ID and small shared helpers for LinuxTrace."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import secrets
import time
from zoneinfo import ZoneInfo

UTC = _dt.timezone.utc


def now_us() -> int:
    return time.time_ns() // 1000


def mono_ns() -> int:
    return time.monotonic_ns()


def boot_id() -> str:
    try:
        return open("/proc/sys/kernel/random/boot_id", encoding="utf-8").read().strip()
    except OSError:
        return "unknown-boot"


def iso_utc(ts_us: int | None) -> str | None:
    if ts_us is None:
        return None
    return _dt.datetime.fromtimestamp(ts_us / 1_000_000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_iso_utc(value: str) -> int:
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = _dt.datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1_000_000)


def local_time(ts_us: int | None, tz: str = "Asia/Shanghai") -> str | None:
    if ts_us is None:
        return None
    zone: _dt.tzinfo
    try:
        zone = ZoneInfo(tz)
    except Exception:
        zone = UTC
    return _dt.datetime.fromtimestamp(ts_us / 1_000_000, tz=zone).strftime("%Y-%m-%d %H:%M:%S")


def stable_event_id(boot_id_value: str, source: str, source_id: str) -> str:
    h = hashlib.sha1(f"{boot_id_value}|{source}|{source_id}".encode("utf-8")).hexdigest()
    return "evt-" + h[:20]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def short_hash(value: str, n: int = 10) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:n]


def rand_suffix(n: int = 4) -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(n))


def json_dumps(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def json_loads(text: str | None, default: object = None) -> object:
    if text is None or text == "":
        return default
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default


def parse_nginx_time(value: str) -> int:
    """Parse Nginx error-log local time (YYYY/MM/DD HH:MM:SS) as UTC unix us.

    The lab VM runs in UTC; a timezone-aware conversion is intentionally not
    guessed. The raw string is kept in the event payload as evidence.
    """
    dt = _dt.datetime.strptime(value, "%Y/%m/%d %H:%M:%S").replace(tzinfo=UTC)
    return int(dt.timestamp() * 1_000_000)


def uptime_clock_ticks(pid: int) -> tuple[int, int] | None:
    """Return (starttime_ticks, ppid) from /proc/<pid>/stat or None."""
    try:
        raw = open(f"/proc/{pid}/stat", encoding="utf-8").read()
    except OSError:
        return None
    # comm may contain spaces/parentheses; split after the final ')'.
    try:
        after = raw[raw.rindex(")") + 2:].split()
        ppid = int(after[1])
        starttime = int(after[19])
    except (ValueError, IndexError):
        return None
    return starttime, ppid
