#!/usr/bin/env python3
"""Real-browser Playwright E2E for the LinuxTrace dashboard (v1.4+).

Runs offline against the committed, real VM snapshot artifacts/upgrade3/reboot_after.sqlite3
copied to a temp dir; a tiny thread refreshes only the collector heartbeat timestamp so the dashboard
renders its live-collection state.  No network, no VM, no root required.

Usage:  PYTHONPATH=src python3 scripts/ui_e2e.py
CI:     playwright install --with-deps chromium; fonts-noto-cjk recommended for screenshots.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import threading
import traceback
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from playwright.sync_api import sync_playwright  # noqa: E402

from linuxtrace import __version__  # noqa: E402
from linuxtrace.config import load_config  # noqa: E402
from linuxtrace.storage import Store  # noqa: E402
from linuxtrace.timeutil import boot_id, now_us  # noqa: E402
from linuxtrace.web.server import STATIC_DIR, Handler  # noqa: E402

FIXTURE = ROOT / "artifacts" / "upgrade3" / "reboot_after.sqlite3"
OUT = ROOT / "artifacts" / "ui-e2e"
BROWSER = os.environ.get("LT_E2E_BROWSER", "chromium").strip().lower()
if BROWSER not in ("chromium", "firefox", "webkit"):
    raise SystemExit("unsupported LT_E2E_BROWSER: " + BROWSER)
SHOT_PREFIX = "" if BROWSER == "chromium" else BROWSER + "-"
REPORT_NAME = "e2e-report.txt" if BROWSER == "chromium" else "e2e-report-" + BROWSER + ".txt"
ENTRY_ID = "inc-entry-1798028493228666"
STATIC_ID = "inc-static-1798028408573803"

checks: list[tuple[bool, str, str]] = []
console_errors: list[str] = []
page_errors: list[str] = []
failed_api: list[str] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    checks.append((bool(ok), label, detail))
    print(("PASS  " if ok else "FAIL  ") + label + (("  [" + detail + "]") if detail else ""), flush=True)


def make_fixture(tmp: Path):
    if not FIXTURE.exists():
        raise SystemExit("fixture DB missing: " + str(FIXTURE))
    db = tmp / "fixture.sqlite3"
    shutil.copy2(FIXTURE, db)
    cfg = load_config(str(ROOT / "configs" / "config.json"))
    cfg["paths"]["db_path"] = str(db)
    cfg["paths"]["state_dir"] = str(tmp / "state")
    cfg["paths"]["exports_dir"] = str(tmp / "exports")
    # Keep config_file/static_file paths identical to the fixture snapshots so disk-vs-running derives correctly.
    store = Store(str(db))
    hb = store.get_checkpoint("collector_heartbeat") or {"cursor": {}}
    cur = dict(hb.get("cursor") or {})
    cur["tails"] = {"audit": True, "nginx_error": True, "journal": True, "bpf": True}
    cur["inotify"] = True
    cur["boot_id"] = boot_id()
    cur["cycles"] = int(cur.get("cycles") or 0) + 1
    cur["last_cycle_us"] = now_us()
    cur["collector_pid"] = 4242
    # Seed ONE same-window companion incident in the TEMP copy (never the tracked fixture) so the
    # v1.9 "同时间窗的其他故障" cross-link is exercised by a real API list + clickable button.
    row = store.conn.execute("SELECT service, domain, target, kind, title, opened_us, detected_us, resolved_us, status, rule_version, revision, summary_json FROM incidents WHERE incident_id LIKE 'inc-entry-%' ORDER BY opened_us DESC LIMIT 1").fetchone()
    if row is not None:
        vals = list(row); vals[2] = 'static'; vals[3] = 'static_unavailable'; vals[4] = '静态页 /static/check.txt 连续不可用（同窗伴随示例）'; vals[5] = int(vals[5]) + 1_000_000; vals[6] = int(vals[6]) + 1_000_000; vals[7] = (int(vals[7]) + 1_000_000) if vals[7] is not None else None
        with store.conn:
            store.conn.execute("INSERT OR REPLACE INTO incidents (incident_id, service, domain, target, kind, title, opened_us, detected_us, resolved_us, status, rule_version, revision, summary_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", ['inc-static-related-e2e', *vals])
    with store.conn:
        store.set_checkpoint("collector_heartbeat", cur, now_us())
    store.close()
    # The fixture is historical; run a tiny heartbeat writer so the dashboard's 3s collector-staleness
    # check stays "alive" for the whole browser session (especially CI cold-start / Firefox runs).
    stop_hb = threading.Event()
    def _hb_loop():
        s_store = None
        try:
            s_store = Store(str(db))
            while not stop_hb.wait(0.5):
                with s_store.conn:
                    s_store.set_checkpoint("collector_heartbeat", cur, now_us())
        except Exception:
            pass
        finally:
            if s_store is not None:
                s_store.close()
    threading.Thread(target=_hb_loop, daemon=True).start()
    handler = type("E2EHandler", (Handler,), {"cfg": cfg, "static_dir": STATIC_DIR})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return cfg, srv, th, db, stop_hb


def digits_pos(text: str) -> int:
    m = re.search(r"(\d+)\s*/\s*(\d+)", text or "")
    return int(m.group(1)) if m else -1


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    tmpdir = tempfile.TemporaryDirectory(prefix="lt_ui_e2e_")
    tmp = Path(tmpdir.name)
    cfg, srv, th, _db, stop_hb = make_fixture(tmp)
    base = "http://127.0.0.1:" + str(srv.server_address[1])
    print("E2E browser=" + BROWSER + " base=" + base + " fixture=" + str(FIXTURE.relative_to(ROOT)) + " version=" + __version__, flush=True)
    try:
        with sync_playwright() as pw:
            launcher = getattr(pw, BROWSER)
            browser = launcher.launch(headless=True, args=(["--no-sandbox"] if BROWSER == "chromium" else []))
            ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="zh-CN", accept_downloads=True)
            page = ctx.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("response", lambda r: failed_api.append(r.url + " -> " + str(r.status)) if "/api/" in r.url and r.status >= 400 else None)

            # ---------------- 1. overview ----------------
            page.goto(base + "/", wait_until="domcontentloaded")
            page.wait_for_selector(".hero-title", timeout=15000)
            page.wait_for_timeout(1700)
            ov = page.evaluate("""() => ({
              nav: document.querySelectorAll('.nav-item').length,
              views: document.querySelectorAll('.view').length,
              probes: document.querySelectorAll('.probe').length,
              collectorSources: document.querySelectorAll('.card-collector .source-pill').length,
              palette: !!document.querySelector('#commandPalette'), brows: document.querySelectorAll('.eyebrow,.hero-kicker').length,
              hero: document.querySelector('.hero-title')?.innerText || '',
              collector: document.querySelector('#collectorPill')?.innerText || '',
              version: document.querySelector('#sideVersion')?.innerText || '',
              recent: document.querySelectorAll('.recent-item').length,
              mini: document.querySelectorAll('.mini-inc').length,
              pulseSummary: document.querySelector('.pulse-summary')?.innerText || '',
              cards: document.querySelectorAll('.dash-grid > .card').length,
              sidebarW: Math.round(document.querySelector('.sidebar').getBoundingClientRect().width),
              sw: document.documentElement.scrollWidth, vw: innerWidth
            })""")
            check(ov["nav"] == 5 and ov["views"] == 5, "five views + five sidebar nav items", str(ov["nav"]) + "/" + str(ov["views"]))
            check(ov["probes"] == 4, "overview renders four probes", str(ov["probes"]))
            check(ov["cards"] == 6, "overview renders six cards", str(ov["cards"]))
            check(ov["collectorSources"] == 5, "collector card shows five telemetry sources once (sidebar duplicate removed)", str(ov["collectorSources"]))
            check(not ov["palette"] and ov["brows"] == 0, "overdesign removed: no command palette, no decorative eyebrows/status kicker", "palette=" + str(ov["palette"]) + " brows=" + str(ov["brows"]))
            check(ov["version"] == "LinuxTrace v" + __version__, "sidebar version is v" + __version__, ov["version"])
            check("存活" in ov["collector"], "collector pill reports alive (seeded heartbeat)", ov["collector"])
            check(len(ov["hero"]) > 4, "hero narrative rendered", ov["hero"].replace("\n", " "))
            check(ov["recent"] >= 5, "recent events card populated", str(ov["recent"]))
            check(ov["mini"] >= 2, "incident summary lists resolved/unconfirmed incidents", str(ov["mini"]))
            check(bool(ov["pulseSummary"]), "pulse summary rendered (empty window acceptable for old fixture)", ov["pulseSummary"].replace("\n", " "))
            check(ov["sw"] <= ov["vw"] + 1, "1440px no horizontal page overflow", str(ov["sw"]) + "<=" + str(ov["vw"]))
            check(ov["sidebarW"] == 240, "desktop sidebar is 240px", str(ov["sidebarW"]))
            page.screenshot(path=str(OUT / (SHOT_PREFIX + "01-overview-light.png")), full_page=True)

            # ---------------- 2. timeline: live rows, full-history search, expand, export ----------------
            page.click('.nav-item[data-view="timeline"]')
            page.wait_for_selector("#timelineList .event-row", timeout=15000)
            page.wait_for_timeout(700)
            tl = page.evaluate("""() => ({
              rows: document.querySelectorAll('#timelineList .event-row').length,
              meta: document.querySelector('#timelineMeta')?.innerText || '',
              chips: document.querySelectorAll('#eventSources .chip').length,
              exportBtn: !!document.querySelector('#exportEvents')
            })""")
            check(tl["rows"] == 120, "timeline loads 120 newest events", str(tl["rows"]))
            check(tl["chips"] >= 10, "source filter chips present", str(tl["chips"]))
            check(tl["exportBtn"], "export events JSON button present")
            page.fill("#eventSearch", "audit")
            page.wait_for_function("() => { const m = document.querySelector('#timelineMeta')?.innerText || ''; return m.includes('全库搜索') && m.includes('匹配') && !m.includes('正在全库搜索') && document.querySelectorAll('#timelineList .event-row').length > 0; }", timeout=15000)
            srch = page.evaluate("""() => ({rows: document.querySelectorAll('#timelineList .event-row').length,
              meta: document.querySelector('#timelineMeta')?.innerText || '',
              sources: [...document.querySelectorAll('#timelineList .event-row .ev-src')].map(e => e.innerText)})""")
            check("全库搜索" in srch["meta"] and 0 < srch["rows"] < 120, "server-side q search returns historical matches outside latest 120", str(srch["rows"]) + " rows")
            check(all(s == "audit" for s in srch["sources"]), "audit search results are audit events", ",".join(sorted(set(srch["sources"]))))
            page.screenshot(path=str(OUT / (SHOT_PREFIX + "02-timeline-search.png")), full_page=False)
            page.fill("#eventSearch", "")
            page.wait_for_function("() => !(document.querySelector('#timelineMeta')?.innerText || '').includes('全库搜索') && document.querySelectorAll('#timelineList .event-row').length === 120", timeout=15000)
            page.wait_for_timeout(300)
            page.locator("#timelineList .event-main").first.click()
            page.wait_for_timeout(450)
            exp = page.evaluate("""() => ({expanded: document.querySelectorAll('#timelineList .event-row.expanded').length,
              payloadVisible: (document.querySelector('#timelineList .event-row.expanded .ev-payload')?.offsetHeight || 0) > 0,
              meta: document.querySelector('#timelineMeta')?.innerText || ''})""")
            check(exp["expanded"] == 1 and exp["payloadVisible"], "timeline row expands and shows payload")
            check("暂缓" in exp["meta"] or "展开" in exp["meta"], "expanded row pauses timeline auto-refresh", exp["meta"])
            with page.expect_download(timeout=8000) as dl:
                page.click("#exportEvents")
            download = dl.value
            exported = json.loads(Path(download.path()).read_text(encoding="utf-8"))
            check(download.suggested_filename.startswith("linuxtrace-events-") and download.suggested_filename.endswith(".json"), "timeline export JSON download", download.suggested_filename)
            check(exported.get("count") == 120 and len(exported.get("events", [])) == 120, "exported JSON carries 120 events + filters", str(exported.get("count")))

            # ---------------- 3. snapshot deep link ----------------
            page.goto(base + "/#/snapshots/static-0003", wait_until="domcontentloaded")
            page.wait_for_selector("#snapDetail .sd-head", timeout=15000)
            page.wait_for_timeout(900)
            sn = page.evaluate("""() => ({view: document.querySelector('.view.active')?.id,
              head: document.querySelector('#snapDetail .sd-head')?.innerText || '',
              activeNav: document.querySelector('.nav-item.active')?.dataset.view,
              hash: location.hash,
              items: document.querySelectorAll('#snapList .snap-item').length})""")
            check(sn["view"] == "view-snapshots" and sn["activeNav"] == "snapshots", "deep link #/snapshots/static-0003 opens snapshot view", sn["view"])
            check("static-0003" in sn["head"] and "static" in sn["head"], "deep-linked snapshot detail rendered", sn["head"].replace("\n", " ")[:80])
            check(sn["hash"] == "#/snapshots/static-0003", "snapshot hash retained", sn["hash"])
            page.screenshot(path=str(OUT / (SHOT_PREFIX + "03-snapshot-detail.png")), full_page=False)

            # ---------------- 4. incident deep link, revisions, boot notice, JSON download, static incident ----------------
            page.goto(base + "/#/incidents/" + ENTRY_ID, wait_until="domcontentloaded")
            page.wait_for_selector("#incDetail .cand-name", timeout=15000)
            page.wait_for_timeout(900)
            inc = page.evaluate("""() => ({active: document.querySelector('#incDetail .inc-meta')?.innerText || '',
              title: document.querySelector('#incDetail h3')?.innerText || '',
              notice: document.querySelector('#incDetail .notice.warn')?.innerText || '',
              candidates: document.querySelectorAll('#incDetail .cand').length,
              zh: [...document.querySelectorAll('#incDetail .cand-zh')].map(e => e.innerText),
              reasons: document.querySelectorAll('#incDetail .reason-row').length,
              actions: document.querySelectorAll('#incDetail .action-item').length,
              revs: [...document.querySelectorAll('#incDetail .rev-btn')].map(b => b.innerText),
              related: [...document.querySelectorAll('#incDetail .related-item')].map(e => e.innerText),
              hash: location.hash,
              activeId: document.querySelector('#incList .inc-item.active .inc-id')?.innerText || ''})""")
            check(inc["activeId"] == ENTRY_ID and inc["hash"] == "#/incidents/" + ENTRY_ID, "deep link #/incidents/<entry> selects incident", inc["activeId"])
            check("boot_changed" in inc["notice"] and "resolution_confirmed=false" in inc["notice"], "boot_changed unconfirmed notice rendered", inc["notice"][:70].replace("\n", " "))
            check(inc["candidates"] == 1 and inc["reasons"] == 5, "entry incident shows candidate and 5 evidence reasons", str(inc["candidates"]) + "/" + str(inc["reasons"]))
            check(inc["zh"] == ["后端进程停止"], "entry candidate has plain-Chinese label while raw rule id stays for traceability", str(inc["zh"]))
            check(inc["revs"] == ["r1", "r2 · 最新"], "revision buttons show r1 and r2·最新", str(inc["revs"]))
            check(any("静态页" in r for r in inc["related"]), "related incidents shown for same time window (entry + static)", str(inc["related"])[:120])
            page.locator("#incDetail .rev-btn").first.click()
            page.wait_for_function("() => (document.querySelector('#incDetail .rev-btn.active')?.innerText || '') === 'r1'", timeout=8000)
            rev1 = page.evaluate("""() => ({active: document.querySelector('#incDetail .rev-btn.active')?.innerText || '',
              note: [...document.querySelectorAll('#incDetail .cfg-sub')].pop()?.innerText || '',
              labels: [...document.querySelectorAll('#incDetail .rev-btn')].map(b => b.innerText)})""")
            check(rev1["active"] == "r1" and "r1" in rev1["note"] and rev1["labels"] == ["r1", "r2 · 最新"], "viewing old revision r1 does not mislabel latest", rev1["note"][:60])
            page.locator("#incDetail .rev-btn").last.click()
            page.wait_for_function("() => (document.querySelector('#incDetail .rev-btn.active')?.innerText || '').includes('最新')", timeout=8000)
            page.wait_for_timeout(300)
            with page.expect_download(timeout=8000) as dl2:
                page.locator("#incDetail .inc-actions .btn").nth(1).click()
            dj = json.loads(Path(dl2.value.path()).read_text(encoding="utf-8"))
            check(dl2.value.suggested_filename == ENTRY_ID + ".json" and dj.get("incident_id") == ENTRY_ID and len(dj.get("candidates", [])) == 1, "incident JSON download", dl2.value.suggested_filename)
            page.screenshot(path=str(OUT / (SHOT_PREFIX + "04-incident-entry.png")), full_page=True)

            # related-incident cross link: one click opens the same-window companion
            page.locator("#incDetail .related-item").first.click()
            page.wait_for_function("() => (document.querySelector('#incDetail h3')?.innerText || '').includes('静态页') && location.hash.includes('inc-static-related-e2e')", timeout=10000)
            rel = page.evaluate("""() => ({hash: location.hash, activeId: document.querySelector('#incList .inc-item.active .inc-id')?.innerText || ''})""")
            check(rel["hash"] == "#/incidents/inc-static-related-e2e" and rel["activeId"] == "inc-static-related-e2e", "clicking a related incident opens it and keeps the list selection in sync", rel["hash"])

            page.goto(base + "/#/incidents/" + STATIC_ID, wait_until="domcontentloaded")
            page.wait_for_selector("#incDetail .cand-name", timeout=15000)
            page.wait_for_timeout(800)
            st = page.evaluate("""() => ({title: document.querySelector('#incDetail h3')?.innerText || '',
              cands: [...document.querySelectorAll('#incDetail .cand-name')].map(e => e.innerText),
              actions: document.querySelectorAll('#incDetail .action-item').length,
              actionText: [...document.querySelectorAll('#incDetail .action-item')].map(e => e.innerText).join(' | '),
              activeId: document.querySelector('#incList .inc-item.active .inc-id')?.innerText || '',
              notice: !!document.querySelector('#incDetail .notice.warn')})""")
            check(st["activeId"] == STATIC_ID and "静态页" in st["title"], "deep link #/incidents/<static> selects static incident", st["title"])
            check(st["cands"] == ["static_content_changed"] and st["actions"] >= 1 and not st["notice"], "static incident shows candidate + recovery action, no boot notice", str(st["cands"]) + " actions=" + str(st["actions"]))
            check("[object" not in st["actionText"] and "恢复配置" in st["actionText"], "recovery action timeline renders real text (no [object HTMLElement])", st["actionText"][:110].replace("\n", " "))
            page.screenshot(path=str(OUT / (SHOT_PREFIX + "05-incident-static.png")), full_page=True)

            # ---------------- 5. back/forward routing ----------------
            page.goto(base + "/#/overview", wait_until="domcontentloaded")
            page.wait_for_selector(".mini-inc", timeout=15000)
            page.wait_for_timeout(700)
            page.locator(".mini-inc").first.click()
            page.wait_for_selector("#incList .inc-item.active", timeout=10000)
            page.wait_for_timeout(500)
            pushed = page.evaluate("() => ({view: document.querySelector('.view.active')?.id, hash: location.hash})")
            check(pushed["view"] == "view-incidents" and pushed["hash"].startswith("#/incidents/inc-"), "overview -> incident pushes hash route", pushed["hash"])
            page.go_back()
            page.wait_for_function("() => document.querySelector('.view.active')?.id === 'view-overview'", timeout=10000)
            page.wait_for_timeout(700)
            back = page.evaluate("() => ({view: document.querySelector('.view.active')?.id, hash: location.hash, hero: !!document.querySelector('.hero-title')})")
            check(back["view"] == "view-overview" and back["hero"], "browser back restores overview route", back["hash"])

            # ---------------- 6. replay: full pagination, playback controls, deep link ----------------
            page.goto(base + "/#/replay/" + ENTRY_ID, wait_until="domcontentloaded")
            page.wait_for_selector("#replayEvents .event-row", timeout=20000)
            page.wait_for_timeout(1100)
            rp = page.evaluate("""() => ({selected: document.querySelector('#replaySelect')?.value,
              banner: document.querySelector('#replayBanner')?.innerText || '',
              events: document.querySelectorAll('#replayEvents .event-row').length,
              active: document.querySelectorAll('#replayEvents .event-row.replay-active').length,
              pos: document.querySelector('#replayPosition')?.innerText || '',
              live: document.querySelector('#liveText')?.innerText || '',
              pauseDisabled: document.querySelector('#pauseBtn')?.disabled === true,
              cands: document.querySelectorAll('#replayBody .cand').length,
              focusPayload: (document.querySelector('#replayFocus .rf-payload')?.innerText || '').length})""")
            check(rp["selected"] == ENTRY_ID and rp["events"] == 368, "replay deep link loads full 368-event chain (cursor pagination)", str(rp["events"]))
            check(rp["cands"] == 1 and rp["focusPayload"] > 10 and rp["active"] == 1, "replay renders frozen candidate, active row and payload focus")
            check("规则 v2" in rp["banner"] and "历史回放" in rp["banner"], "replay banner shows historical mode and rule version")
            check(rp["live"] == "回放冻结" and rp["pauseDisabled"], "replay freezes auto refresh", rp["live"])
            page.locator("#replayControls .play-btn.main").click()
            page.wait_for_timeout(1000)
            pos_a = digits_pos(page.locator("#replayPosition").inner_text())
            page.locator("#replayControls .play-btn.main").click()
            page.wait_for_timeout(400)
            pos_stop = digits_pos(page.locator("#replayPosition").inner_text())
            page.wait_for_timeout(1100)
            pos_after = digits_pos(page.locator("#replayPosition").inner_text())
            check(pos_a > 1 and pos_stop == pos_after, "replay play advances and pause stops", str(pos_a) + " -> " + str(pos_stop) + " -> " + str(pos_after))
            page.locator("#replayControls .play-btn").nth(3).click()
            page.wait_for_timeout(250)
            pos_next = digits_pos(page.locator("#replayPosition").inner_text())
            check(pos_next == pos_after + 1, "replay next-step advances exactly one event", str(pos_after) + " -> " + str(pos_next))
            page.screenshot(path=str(OUT / (SHOT_PREFIX + "06-replay.png")), full_page=True)

            # ---------------- 7. theme, pause, keyboard ----------------
            page.goto(base + "/#/overview", wait_until="domcontentloaded")
            page.wait_for_selector(".hero-title", timeout=15000)
            page.wait_for_timeout(700)
            page.click("#themeBtn")
            page.wait_for_timeout(300)
            dark = page.evaluate("() => ({theme: document.documentElement.dataset.theme, bg: getComputedStyle(document.body).backgroundColor, btn: document.querySelector('#themeBtn').innerText})")
            check(dark["theme"] == "dark" and dark["bg"] == "rgb(9, 11, 16)", "theme toggle switches to dark palette", dark["bg"])
            page.screenshot(path=str(OUT / (SHOT_PREFIX + "07-overview-dark.png")), full_page=True)
            page.click("#themeBtn")
            page.wait_for_timeout(200)
            check(page.evaluate("() => document.documentElement.dataset.theme") == "light", "theme toggle returns to light palette")
            page.click("#pauseBtn")
            page.wait_for_timeout(200)
            paused = page.evaluate("() => ({live: document.querySelector('#liveText').innerText, btn: document.querySelector('#pauseBtn').innerText})")
            check("已暂停" in paused["live"] and "继续" in paused["btn"], "pause indicator + button text")
            page.click("#pauseBtn")
            page.wait_for_timeout(200)
            check("实时同步" in page.locator("#liveText").inner_text(), "resume restores live indicator")
            page.keyboard.press("2")
            page.wait_for_function("() => document.querySelector('.view.active')?.id === 'view-timeline'", timeout=8000)
            check(page.evaluate("() => location.hash") == "#/timeline", "keyboard 2 navigates to timeline and syncs hash")
            page.keyboard.press("1")
            page.wait_for_function("() => document.querySelector('.view.active')?.id === 'view-overview'", timeout=8000)
            page.keyboard.press("/")
            page.wait_for_function("() => document.querySelector('.view.active')?.id === 'view-timeline' && document.activeElement?.id === 'eventSearch'", timeout=10000)
            check(True, "keyboard / jumps to timeline and focuses full-history search")

            # ---------------- 8. responsive smoke on all five views at 390px ----------------
            page.set_viewport_size({"width": 390, "height": 844})
            mobile = {}
            for view in ("overview", "timeline", "snapshots", "incidents", "replay"):
                page.goto(base + "/#/" + view, wait_until="domcontentloaded")
                page.wait_for_function("(v) => document.querySelector('.view.active')?.id === 'view-' + v", arg=view, timeout=15000)
                page.wait_for_timeout(900 if view not in ("replay", "timeline") else 1600)
                mobile[view] = page.evaluate("() => ({sw: document.documentElement.scrollWidth, vw: innerWidth, navMode: getComputedStyle(document.querySelector('.sidebar')).position, sideW: Math.round(document.querySelector('.sidebar').getBoundingClientRect().width)})")
            check(all(m["sw"] <= m["vw"] + 1 for m in mobile.values()), "390px: all five views have no horizontal page overflow", json.dumps({k: [v["sw"], v["vw"]] for k, v in mobile.items()}))
            check(all(m["navMode"] == "relative" and m["sideW"] <= m["vw"] + 1 for m in mobile.values()), "390px: sidebar becomes top navigation (not sticky, full width)", json.dumps({k: [v["navMode"], v["sideW"]] for k, v in mobile.items()}))
            page.goto(base + "/#/overview", wait_until="domcontentloaded")
            page.wait_for_selector(".hero-title", timeout=15000)
            page.wait_for_timeout(900)
            page.screenshot(path=str(OUT / (SHOT_PREFIX + "08-overview-mobile-390.png")), full_page=True)

            # ---------------- 8b. accessibility / contrast audit (DOM-level; no external axe dependency) ----------------
            page.set_viewport_size({"width": 1440, "height": 1000})
            page.goto(base + "/#/overview", wait_until="domcontentloaded")
            page.wait_for_selector(".hero-title", timeout=15000)
            page.wait_for_timeout(800)
            a11y = page.evaluate(r"""() => {
              const missingNames = [...document.querySelectorAll('button, a[href]')].filter(e => {
                const txt = (e.innerText || e.textContent || '').trim();
                return !txt && !e.getAttribute('aria-label') && !e.getAttribute('title');
              }).map(e => e.tagName + '.' + e.className);
              const unlabeled = [...document.querySelectorAll('input, select, textarea')].filter(e =>
                !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby') && !e.closest('label')
              ).map(e => e.id || e.name || e.tagName);
              const parse = c => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(',').map(Number); return { r: p[0], g: p[1], b: p[2], a: p[3] === undefined ? 1 : p[3] }; };
              const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
              const ratio = (a, b) => { const la = lum(a), lb = lum(b); return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05); };
              const bgOf = el => { let e = el; while (e) { const c = parse(getComputedStyle(e).backgroundColor); if (c && c.a > 0.5) return c; e = e.parentElement; } return { r: 255, g: 255, b: 255, a: 1 }; };
              const selectors = ['.hint', '.card-sub', '.kpi-label', '.kpi-foot', '.probe-role', '.probe-label', '.probe-foot', '.hero-kicker', '.hero-meta', '.hero-desc', '.recent-sum', '.recent-time', '.ev-sub', '.ev-time', '.reason-event', '.reason-text', '.footer', '.footer-note', '.meta-line', '.config-note', '.probe-note'];
              const contrast = [];
              for (const sel of selectors) for (const el of [...document.querySelectorAll(sel)].slice(0, 3)) {
                const cs = getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden' || el.offsetParent === null) continue;
                const fg = parse(cs.color); if (!fg) continue;
                const bg = bgOf(el); const r = ratio(fg, bg); const size = parseFloat(cs.fontSize); const weight = parseInt(cs.fontWeight, 10) || 400;
                const large = size >= 24 || (size >= 18.66 && weight >= 700);
                if (r < (large ? 3.0 : 4.5)) contrast.push(sel + ' ' + r.toFixed(2) + ':1');
              }
              return {
                lang: document.documentElement.lang,
                h1: document.querySelectorAll('h1').length,
                skipHref: document.querySelector('.skip-link')?.getAttribute('href') || '',
                skipTarget: !!document.querySelector('#main'),
                missingNames, unlabeled, contrast,
                navLabel: document.querySelector('.side-nav')?.getAttribute('aria-label') || '',
                mainLandmark: !!document.querySelector('main#main'),
                themeAria: document.querySelector('#themeBtn')?.getAttribute('aria-label') || '',
                buttons: document.querySelectorAll('button').length,
                selects: document.querySelectorAll('select').length
              };
            }""")
            check(a11y["lang"] == "zh-CN" and a11y["h1"] == 1 and a11y["mainLandmark"], "a11y: zh-CN lang, single h1, main landmark", "h1=" + str(a11y["h1"]))
            check(a11y["skipHref"] == "#main" and a11y["skipTarget"], "a11y: skip link targets main content", a11y["skipHref"])
            check(a11y["navLabel"] == "主导航" and bool(a11y["themeAria"]), "a11y: navigation labelled + theme button has accessible name", a11y["navLabel"] + " / " + a11y["themeAria"])
            check(not a11y["missingNames"], "a11y: all buttons/links have accessible names", "; ".join(a11y["missingNames"][:5]) + " total=" + str(len(a11y["missingNames"])))
            check(not a11y["unlabeled"], "a11y: all inputs/selects are labelled", "; ".join(a11y["unlabeled"][:5]) + " total=" + str(len(a11y["unlabeled"])))
            check(not a11y["contrast"], "a11y: WCAG AA contrast on key overview text (>=4.5:1 normal / >=3:1 large)", "; ".join(a11y["contrast"][:6]) + " violations=" + str(len(a11y["contrast"])))

            # ---------------- 8c. all-view accessibility + WCAG contrast sweep ----------------
            ALL_VIEW_AUDIT_JS = r"""() => {
  const parse = c => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(',').map(Number); return {r:p[0],g:p[1],b:p[2],a:p[3]===undefined?1:p[3]}; };
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  const ratio = (a, b) => { const la = lum(a), lb = lum(b); return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05); };
  const bgOf = el => { let n = el; while (n && n !== document.documentElement) { const c = parse(getComputedStyle(n).backgroundColor); if (c && c.a >= 0.92) return c; n = n.parentElement; } return parse(getComputedStyle(document.body).backgroundColor) || {r:245,g:246,b:248,a:1}; };
  const isVisible = el => { const r = el.getBoundingClientRect(); if (r.width <= 0 || r.height <= 0) return false; const cs = getComputedStyle(el); return cs.visibility !== 'hidden' && cs.display !== 'none' && cs.opacity !== '0'; };
  const scope = document.querySelector('.view.active');
  const bad = []; const seen = new Set();
  if (scope) {
    for (const el of scope.querySelectorAll('*')) {
      if (el.closest('svg') || ['SCRIPT','STYLE','OPTION'].includes(el.tagName)) continue;
      if (!isVisible(el)) continue;
      if (![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
      const cs = getComputedStyle(el); const fg = parse(cs.color); if (!fg || fg.a < 0.9) continue; const bg = bgOf(el); if (!bg || bg.a < 0.9) continue;
      const size = parseFloat(cs.fontSize); const weight = parseInt(cs.fontWeight, 10) || 400;
      const large = size >= 24 || (size >= 18.66 && weight >= 700); const need = large ? 3.0 : 4.5; const r = ratio(fg, bg);
      if (r < need) { const key = el.tagName + '.' + String(el.className) + '|' + cs.color + '|' + cs.fontSize; if (!seen.has(key)) { seen.add(key); bad.push({tag: el.tagName, cls: String(el.className).slice(0, 40), fs: cs.fontSize, txt: (el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 36), r: Number(r.toFixed(2)), fg: cs.color, bg: 'rgb(' + bg.r + ',' + bg.g + ',' + bg.b + ')'}); } }
    }
  }
  const missingNames = scope ? [...scope.querySelectorAll('button,a[href]')].filter(el => isVisible(el) && !((el.innerText || el.textContent || '').trim()) && !el.getAttribute('aria-label') && !el.getAttribute('title')).map(el => el.tagName + '.' + String(el.className).slice(0, 30)) : [];
  const unlabeled = scope ? [...scope.querySelectorAll('input,select,textarea')].filter(el => isVisible(el) && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby') && !el.closest('label')).map(el => el.id || el.name || el.tagName) : [];
  return {bad: bad.slice(0, 12), badCount: bad.length, missingNames, unlabeled, controls: scope ? scope.querySelectorAll('button,a[href],input,select').length : 0};
}"""
            allview = {}
            for vname, sel in (("overview", ".hero-title"), ("timeline", "#timelineList .event-row"), ("snapshots", "#snapList .snap-item"), ("incidents", "#incDetail .cand-name, #incDetail .zero-evidence"), ("replay", "#replayEvents .event-row")):
                page.click('.nav-item[data-view="' + vname + '"]')
                page.wait_for_selector(sel, timeout=15000)
                page.wait_for_timeout(1100 if vname in ("replay", "incidents") else 700)
                audit = page.evaluate(ALL_VIEW_AUDIT_JS)
                allview[vname] = audit
                detail = ("contrast=" + str(audit["badCount"]) + (" " + "; ".join(b["cls"] + "(" + str(b["r"]) + ")" for b in audit["bad"][:4]) if audit["bad"] else "") + " unnamed=" + str(len(audit["missingNames"])) + " unlabeled=" + str(len(audit["unlabeled"])) + " controls=" + str(audit["controls"]))
                check(audit["badCount"] == 0 and not audit["missingNames"] and not audit["unlabeled"], "all-view a11y + WCAG AA contrast sweep — " + vname, detail)
                if audit["badCount"] or audit["missingNames"] or audit["unlabeled"]:
                    print("AUDIT_DETAIL " + vname + " " + json.dumps(audit, ensure_ascii=False)[:1400], flush=True)

            # ---------------- 9. console / network errors ----------------
            check(not console_errors, "browser console has zero errors", " | ".join(console_errors[:3]))
            check(not page_errors, "no uncaught page errors", " | ".join(page_errors[:3]))
            check(not failed_api, "no /api responses with status >= 400", " | ".join(failed_api[:3]))
            browser.close()
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        check(False, "E2E run completed without exception", type(exc).__name__ + ": " + str(exc)[:200])
    finally:
        stop_hb.set()
        srv.shutdown(); srv.server_close(); th.join(timeout=3); tmpdir.cleanup()

    passed = sum(1 for ok, _, _ in checks if ok)
    failed = [(label, detail) for ok, label, detail in checks if not ok]
    lines = ["LinuxTrace UI E2E — browser=" + BROWSER + " — " + FIXTURE.relative_to(ROOT).as_posix() + " — version " + __version__, "checks: " + str(passed) + " passed, " + str(len(failed)) + " failed", ""]
    for ok, label, detail in checks:
        lines.append(("PASS  " if ok else "FAIL  ") + label + (("  [" + detail + "]") if detail else ""))
    lines += ["", "console errors: " + str(len(console_errors)), "page errors: " + str(len(page_errors)), "failed API responses: " + str(len(failed_api))]
    (OUT / REPORT_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\nE2E [" + BROWSER + "] summary: " + str(passed) + " passed, " + str(len(failed)) + " failed; console=" + str(len(console_errors)) + " page=" + str(len(page_errors)) + " api=" + str(len(failed_api)), flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
