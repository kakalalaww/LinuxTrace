"""HTTP probe collector (new connection per probe, no redirects, loopback only)."""
from __future__ import annotations

import concurrent.futures
import http.client
import socket
import time
from urllib.parse import urlsplit

from ..storage import Store
from ..timeutil import boot_id, mono_ns, now_us, stable_event_id


def target_specs(cfg: dict) -> list[dict]:
    s = cfg["service"]
    return [
        {"target": "entry", "url": s["expected_entry"]["url"], "expected_body": s["expected_entry"]["expected_body"],
         "business": True, "service": s["id"]},
        {"target": "static", "url": s["static_probe"]["url"], "expected_body": s["static_probe"]["expected_body"],
         "business": True, "service": s["id"]},
        {"target": "candidate", "url": s["candidate_entry"]["url"], "expected_body": s["candidate_entry"]["expected_body"],
         "business": False, "service": s["id"]},
        {"target": "backend", "url": s["backend_probe"]["url"], "expected_body": s["backend_probe"]["expected_body"],
         "business": False, "service": s["backend_id"]},
    ]


def probe_once(spec: dict, timeout_ms: int) -> dict:
    """Probe one HTTP GET on a fresh connection; never follows redirects."""
    url = spec["url"]
    u = urlsplit(url)
    host = u.hostname or "127.0.0.1"
    port = u.port or (443 if u.scheme == "https" else 80)
    path = u.path or "/"
    if u.query:
        path += "?" + u.query
    timeout = max(0.05, timeout_ms / 1000.0)
    t0 = time.monotonic()
    result = {"target": spec["target"], "url": url, "business": bool(spec.get("business")),
              "status_code": None, "elapsed_ms": None, "result": "error", "body_match": False,
              "error_kind": None, "detail": "", "body_preview": "", "body_length": 0}
    conn = None
    try:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.request("GET", path, headers={"Host": f"{host}:{port}", "User-Agent": "LinuxTrace-probe/1.0",
                                           "Accept": "*/*", "Connection": "close"})
        resp = conn.getresponse()
        body = resp.read(8192)
        status = resp.status
        text = body.decode("utf-8", "replace")
        match = (text.strip() == spec["expected_body"].strip())
        result["status_code"] = int(status)
        result["body_match"] = bool(match)
        result["body_length"] = len(body)
        result["body_preview"] = text[:240]
        if status == 200 and match:
            result["result"] = "ok"; result["error_kind"] = None
        elif status == 200:
            result["result"] = "body_mismatch"; result["error_kind"] = "body_mismatch"
        else:
            result["result"] = "http_error"; result["error_kind"] = f"http_{status}"
    except (socket.timeout, TimeoutError) as exc:
        result["result"] = "timeout"; result["error_kind"] = "timeout"; result["detail"] = str(exc)[:200]
    except ConnectionRefusedError as exc:
        result["result"] = "conn_refused"; result["error_kind"] = "connection_refused"; result["detail"] = str(exc)[:200]
    except ConnectionResetError as exc:
        result["result"] = "conn_reset"; result["error_kind"] = "connection_reset"; result["detail"] = str(exc)[:200]
    except http.client.RemoteDisconnected as exc:
        result["result"] = "remote_disconnected"; result["error_kind"] = "remote_disconnected"; result["detail"] = str(exc)[:200]
    except OSError as exc:
        if getattr(exc, "errno", None) == 111:
            result["result"] = "conn_refused"; result["error_kind"] = "connection_refused"
        else:
            result["result"] = "error"; result["error_kind"] = "os_error"
        result["detail"] = f"{type(exc).__name__}: {exc}"[:200]
    except Exception as exc:
        result["result"] = "error"; result["error_kind"] = type(exc).__name__.lower(); result["detail"] = str(exc)[:200]
    finally:
        if conn is not None:
            try: conn.close()
            except Exception: pass
    result["elapsed_ms"] = round((time.monotonic() - t0) * 1000.0, 3)
    return result


def run_cycle(cfg: dict, store: Store | None = None, cycle_us: int | None = None,
              boot: str | None = None, timeout_ms: int | None = None) -> list[dict]:
    """Run one concurrent probe cycle; optionally persist events/probes.

    Returns list of inserted event dicts (or probe dicts if store is None).
    All probe events in one cycle share cycle_us, so they sort deterministically
    against service/port events emitted earlier in the collector cycle.
    """
    specs = target_specs(cfg)
    timeout_ms = timeout_ms or int(cfg["collection"]["timeout_ms"])
    cycle_us = cycle_us or now_us()
    boot = boot or boot_id()
    results: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(specs)) as ex:
        futs = {ex.submit(probe_once, spec, timeout_ms): spec for spec in specs}
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())
    # deterministic order by target name
    order = {s["target"]: i for i, s in enumerate(specs)}
    results.sort(key=lambda r: order.get(r["target"], 99))
    if store is None:
        return results
    inserted = []
    for r in results:
        spec = next(s for s in specs if s["target"] == r["target"])
        source_id = f"probe:{r['target']}:{cycle_us}"
        payload = dict(r)
        payload["cycle_us"] = cycle_us
        ev = {
            "event_id": stable_event_id(boot, "probe", source_id),
            "boot_id": boot, "ts_us": cycle_us, "ingest_mono_ns": mono_ns(),
            "source": "probe", "source_id": source_id, "service": spec["service"],
            "kind": "probe.result", "payload": payload, "raw_ref": None,
        }
        with store.conn:
            eid = store.add_event(ev)
            if eid is not None:
                store.add_probe(eid, r)
                inserted.append(ev)
    return inserted
