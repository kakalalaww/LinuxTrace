"""Frontend contract tests (v1.8 lean console): views, safety, self-containment, theming."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from linuxtrace import __version__
from linuxtrace.web.server import STATIC_DIR

ROOT = Path(STATIC_DIR)


class WebUiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "app.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "style.css").read_text(encoding="utf-8")

    def test_shell_has_five_views_and_all_module_hooks(self):
        for view in ("overview", "timeline", "snapshots", "incidents", "replay"):
            self.assertIn('data-view="' + view + '"', self.html, view)
            self.assertIn('id="view-' + view + '"', self.html, view)
        for ident in ("overview", "timelineList", "timelineMeta", "eventSources", "eventSearch", "eventKind", "eventOrder",
                      "snapList", "snapDetail", "incList", "incDetail", "replaySelect", "replayRange", "replayBanner",
                      "replayControls", "replayFocus", "replayBody", "themeBtn", "pauseBtn", "refreshBtn", "exportEvents", "toast",
                      "collectorPill", "sideVersion", "footerUpdated", "navIncBadge"):
            self.assertIn('id="' + ident + '"', self.html, ident)
        self.assertIn("skip-link", self.html)
        self.assertIn('lang="zh-CN"', self.html)
        self.assertIn('aria-live="polite"', self.html)
        # v1.8 deliberately removed over-design: no command palette, no decorative eyebrows, no duplicated sidebar telemetry
        for gone in ('commandPalette', 'commandBtn', 'cmdInput', 'modePill', 'sideCollector', 'sideSources', 'sideCounts', 'clock', 'workspace-chip', 'hero-kicker', 'eyebrow'):
            self.assertNotIn(gone, self.html, gone)
            self.assertNotIn(gone, self.js if gone not in ('clock',) else self.html, gone)

    def test_no_external_resources_or_inline_script(self):
        self.assertEqual(len(re.findall(r"<script\b", self.html)), 1)
        self.assertIn('<script src="/static/app.js"></script>', self.html)
        self.assertNotRegex(self.html, r'(?:src|href)="https?://')
        self.assertIn('href="/static/style.css"', self.html)
        self.assertNotIn("@import", self.css)
        self.assertNotRegex(self.css, r"url\(\s*['\"]?https?://")
        # app.js allows only the SVG namespace string as an http literal
        urls = [u for u in re.findall(r"https?://[^\s'\"<>]+", self.js) if "www.w3.org/2000/svg" not in u]
        self.assertEqual(urls, [])

    def test_dynamic_rendering_is_dom_safe(self):
        # Dynamic data must flow through text nodes / textContent; only two constant error messages may use innerHTML.
        self.assertLessEqual(self.js.count("innerHTML"), 2)
        self.assertNotIn("document.write", self.js)
        self.assertNotIn("eval(", self.js)
        self.assertIn("document.createTextNode", self.js)
        self.assertIn("JSON.stringify", self.js)

    def test_tied_candidates_are_explicit_in_ui_contract(self):
        self.assertIn("function summaryTopNames", self.js)
        self.assertIn("function summaryTopText", self.js)
        self.assertIn("top_tied", self.js)
        self.assertIn("并列候选", self.js)
        self.assertIn("并列首位", self.js)

    def test_feature_modules_present(self):
        for fn in ("renderOverview", "buildPulse", "fillEventFilters", "renderEventList", "loadSnapshotDetail",
                   "renderIncidentDetail", "renderCandidate", "loadIncidentDetail", "fetchEventsRange",
                   "toggleReplayPlayback", "setReplayIndex", "downloadJson", "toggleTheme", "setView",
                   "parseRoute", "syncHash", "applyRouteFromLocation", "exportCurrentEvents"):
            self.assertIn("function " + fn, self.js, fn)
        self.assertIn("revision", self.js)
        self.assertIn("resolved_by", self.js)
        self.assertIn("downloadJson", self.js)
        self.assertIn("fetchEventsRange", self.js)
        self.assertIn("history.pushState", self.js)
        self.assertIn("popstate", self.js)
        self.assertIn("q.set('q'", self.js)

    def test_theme_responsive_and_accessibility_css(self):
        self.assertIn('html[data-theme="dark"]', self.css)
        for width in ("1260px", "1080px", "860px", "600px"):
            self.assertIn("@media (max-width: " + width + ")", self.css)
        # v1.7: self-hosted fonts wired through @font-face (no external CDN)
        self.assertIn("@font-face", self.css)
        self.assertIn("Inter", self.css); self.assertIn("JetBrains Mono", self.css)
        self.assertIn("/static/fonts/inter-latin-wght-normal.woff2", self.css)
        self.assertIn("/static/fonts/jetbrains-mono-latin-wght-normal.woff2", self.css)
        self.assertIn("--accent: #4f46e5", self.css)
        self.assertIn("--canvas: #f5f6f8", self.css)
        self.assertIn("prefers-reduced-motion", self.css)
        self.assertIn(":focus-visible", self.css)
        self.assertIn(".skip-link", self.css)
        self.assertIn("--accent:", self.css)
        self.assertIn("--red:", self.css)
        self.assertIn("--amber:", self.css)
        self.assertIn("--green:", self.css)
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")  # version-pinned UI tests


if __name__ == "__main__":
    unittest.main()
