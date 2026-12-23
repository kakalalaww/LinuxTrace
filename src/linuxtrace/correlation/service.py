"""Live analysis loading with a bounded lookback window.

The offline replay API/CLI still accepts a full event list; live collector,
web overview and CLI status use a 15-minute default lookback (configurable via
analysis.live_lookback_seconds) to stay fast as the event history grows.
Any still-open incident pulls its evidence window back into scope so long-lived
incidents are still resolved correctly. Stored incidents older than the live
window remain untouched (they were resolved or are not re-evaluated); use the
full artifacts/events.jsonl and replay for arbitrary offline re-analysis.
"""
from __future__ import annotations

from ..storage import Store
from ..timeutil import boot_id as current_boot_id
from ..timeutil import now_us
from .engine import analyze


def live_window_bounds(store: Store, cfg: dict, now: int | None = None) -> tuple[int, int]:
    now = now_us() if now is None else int(now)
    lookback_us = int(cfg["analysis"].get("live_lookback_seconds", 900)) * 1_000_000
    since = now - lookback_us
    window_us = int(cfg["analysis"]["window_seconds"]) * 1_000_000
    row = store.conn.execute("SELECT MIN(opened_us) FROM incidents WHERE status='open'").fetchone()
    if row is not None and row[0] is not None:
        since = min(since, int(row[0]) - window_us)
    return since, now


def load_live_events(store: Store, cfg: dict, boot: str | None = None, now: int | None = None) -> list[dict]:
    since, until = live_window_bounds(store, cfg, now)
    return store.fetch_events(boot_id=boot, since_us=since, until_us=until)


def analyze_live(store: Store, cfg: dict, boot: str | None = None, now: int | None = None) -> list[dict]:
    boot = boot or current_boot_id()
    return analyze(load_live_events(store, cfg, boot=boot, now=now), cfg, boot=boot)
