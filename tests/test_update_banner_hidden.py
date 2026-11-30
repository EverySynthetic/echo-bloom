"""The update banner must stay hidden until the update check shows it.

2026-11-29, clean Windows install: every page carried an empty bar,
"Echo Bloom  is available — you're on .". base.html ships the banner with the
HTML `hidden` attribute, but static/style.css gives .update-banner
`display: flex`, and an author rule beats the browser's own [hidden] rule, so the
attribute did nothing. Fix: an explicit display:none for the hidden state.

Two checks: the stylesheet says so (always runs), and a real headless Chromium
computes the banner and its buttons as display:none from the real markup and the
real stylesheet (skipped when no chromium is installed).
"""
import re, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
BASE = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
CHROME = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome-stable")


def banner_markup():
    start = BASE.index('<div id="update-banner"')
    # the banner is one block; take through its matching close by counting divs
    depth, i = 0, start
    for t in re.finditer(r"<(/?)div\b", BASE[start:]):
        depth += -1 if t.group(1) else 1
        if depth == 0:
            return BASE[start:start + t.end() + 1]
    raise AssertionError("banner block not found")


class UpdateBannerHidden(unittest.TestCase):
    def test_stylesheet_hides_the_hidden_banner_and_its_parts(self):
        self.assertRegex(CSS, r"\.update-banner\[hidden\][^{]*\{[^}]*display:\s*none")
        self.assertRegex(CSS, r"\.update-banner \[hidden\][^{]*\{[^}]*display:\s*none")

    def test_the_banner_really_ships_hidden(self):
        self.assertRegex(banner_markup(), r'<div id="update-banner"[^>]*\bhidden\b')

    @unittest.skipUnless(CHROME, "chromium not installed")
    def test_real_browser_computes_display_none(self):
        d = Path(tempfile.mkdtemp())
        (d / "style.css").write_text(CSS, encoding="utf-8")
        html = ('<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="style.css">'
                + banner_markup() +
                '<pre id="out"></pre><script>'
                'const ids=["update-banner","ub-win-btn"];'
                'document.getElementById("out").textContent=ids.map(i=>{'
                'const e=document.getElementById(i);return e?i+"="+getComputedStyle(e).display:i+"=missing"}).join(";")'
                '</script>')
        (d / "t.html").write_text(html, encoding="utf-8")
        r = subprocess.run([CHROME, "--headless", "--disable-gpu", "--no-sandbox", "--dump-dom", (d / "t.html").as_uri()],
                           capture_output=True, text=True, timeout=60)
        self.assertIn("update-banner=none", r.stdout, r.stdout[-400:] + r.stderr[-400:])
        self.assertIn("ub-win-btn=none", r.stdout)


if __name__ == "__main__":
    unittest.main()
