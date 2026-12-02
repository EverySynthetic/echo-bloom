"""The quiet look and the quiet home (Release B, E4; Argon's STYLE.md, 2026-12-01).

Checked here: the colour tokens really pass WCAG in both themes (computed, not asserted), the stylesheet keeps its
promises (no shadows, gradients, blur, network fonts, idle animation), every quiet page wears the look and uses plain
words, nothing an existing customer had has gone (every old URL still answers), the home is one AI and one box (and
anyone with more than one AI keeps the dashboard), and a real headless Chromium at phone width finds no sideways
scroll and no nav link off the screen.
"""
import json, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT))
CSS = (ROOT / "static" / "quiet.css").read_text(encoding="utf-8")
CHROME = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome-stable")

TOKENS = ["bg", "surface", "subtle", "border", "border-strong", "text", "muted", "accent", "accent-hover", "accent-soft",
          "accent-ink", "warn", "warn-soft", "danger", "danger-soft", "danger-ink"]


def block(selector_regex):
    m = re.search(selector_regex + r"\s*\{(.*?)\}", CSS, re.S | re.M)
    assert m, selector_regex
    return dict(re.findall(r"--([a-z-]+):\s*(#[0-9A-Fa-f]{6})", m.group(1)))


LIGHT = block(r"^:root")
DARK = block(r':root:not\(\[data-theme="light"\]\)')
DARK_FORCED = block(r':root\[data-theme="dark"\]')


def lum(hexcol):
    rgb = [int(hexcol[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = map(f, rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


class Tokens(unittest.TestCase):
    def test_both_themes_define_every_token(self):
        for name, theme in (("light", LIGHT), ("dark", DARK), ("dark (forced)", DARK_FORCED)):
            for t in TOKENS:
                self.assertIn(t, theme, f"{t} missing in {name}")

    def test_the_two_dark_blocks_never_drift_apart(self):
        self.assertEqual(DARK, DARK_FORCED)

    def test_text_pairs_pass_wcag_aa_in_both_themes(self):
        pairs = [("text", "bg"), ("text", "surface"), ("text", "subtle"), ("muted", "bg"), ("muted", "surface"), ("muted", "subtle"),
                 ("accent", "bg"), ("accent", "surface"), ("accent", "accent-soft"), ("accent-ink", "accent"),
                 ("warn", "bg"), ("warn", "warn-soft"), ("danger", "surface"), ("danger", "danger-soft"), ("danger-ink", "danger")]
        for name, theme in (("light", LIGHT), ("dark", DARK)):
            for fg, bg in pairs:
                r = ratio(theme[fg], theme[bg])
                self.assertGreaterEqual(r, 4.5, f"{name}: {fg} on {bg} is {r:.2f}:1")

    def test_control_borders_pass_the_3_to_1_non_text_rule(self):
        for name, theme in (("light", LIGHT), ("dark", DARK)):
            for bg in ("bg", "surface"):
                r = ratio(theme["border-strong"], theme[bg])
                self.assertGreaterEqual(r, 3.0, f"{name}: border-strong on {bg} is {r:.2f}:1")

    def test_the_contrast_check_can_fail(self):
        self.assertLess(ratio("#777777", "#888888"), 4.5)           # the helper really measures


class Promises(unittest.TestCase):
    def test_no_shadows_gradients_blur_network_fonts_or_idle_animation(self):
        body = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
        for bad in ("box-shadow", "text-shadow", "gradient", "backdrop-filter", "filter:", "@import", "url(http", "fonts.googleapis", "@keyframes"):
            self.assertNotIn(bad, body, bad)
        for m in re.finditer(r"animation\s*:\s*([^;]+);", body):
            self.assertEqual(m.group(1).strip().split()[0], "none", m.group(0))
        self.assertIn("prefers-reduced-motion: reduce", body)

    def test_one_system_font_family_and_the_sizes_from_the_spec(self):
        m = re.search(r"--font:\s*([^;]+);", CSS); self.assertTrue(m)
        stack = [x.strip().strip('"') for x in m.group(1).split(",")]
        self.assertEqual(stack, ["system-ui", "-apple-system", "BlinkMacSystemFont", "Segoe UI", "Roboto", "Helvetica Neue", "Arial", "sans-serif"])
        for decl in re.findall(r"font-family:\s*([^;]+);", CSS):
            self.assertEqual(decl.strip(), "var(--font)", decl)                       # nothing else ever sets a family
        for size in ("24px", "21px", "17px", "15px", "14px", "13px", "12px"):
            self.assertIn(f"font-size: {size}", CSS)

    def test_focus_is_never_stripped(self):
        self.assertIn(":focus-visible", CSS); self.assertNotRegex(CSS, r"outline:\s*(none|0)\s*;\s*\}\s*\n?[^/]*:focus(?!-visible)")

    def test_base_applies_a_saved_theme_before_first_paint(self):
        b = (ROOT / "templates" / "base.html").read_text()
        self.assertIn("quiet.css", b); self.assertIn("eb_theme", b)
        self.assertLess(b.index("eb_theme"), b.index("</head>"))
        self.assertIn('<body class="{% block body_class %}{% endblock %}">', b)


class Pages(unittest.TestCase):
    QUIET_PAGES = ("/", "/memory", "/vault", "/away", "/settings", "/selfcheck")
    OLD_URLS = ("/vault", "/dashboard", "/room", "/cores", "/kin/Ada", "/onboard", "/install", "/talk", "/license", "/about")
    HOUSE_WORDS = ("Kin", "Vault", "Qdrant", "Roundtable", "Pulse", "Bedtime", "Wander")

    def client(self, kin=("Ada",), cfg=None):
        import main
        from fastapi.testclient import TestClient
        d = Path(tempfile.mkdtemp(prefix="eb_look_")); p = d / "kin_config.json"
        import extras
        # what the app records at its first start for an existing install: what it already runs
        existing = dict(kin=[{"name": n, "model": "m", "host": "http://x:1"} for n in kin],
                        **extras.derive_block({"wander": True, "reflection": True, "pulse": True, "web": True, "kin_count": len(kin)}))
        p.write_text(json.dumps(cfg if cfg is not None else existing))
        self.main = main
        prior = main.app.dependency_overrides.get(main.require_auth)
        main.app.dependency_overrides[main.require_auth] = lambda: True
        self.addCleanup(lambda: (main.app.dependency_overrides.pop(main.require_auth, None) if prior is None
                                 else main.app.dependency_overrides.__setitem__(main.require_auth, prior)))
        for pt in (mock.patch.object(main, "_KIN_CONFIG_PATH", p),
                   mock.patch.object(main.cl, "KIN", [{"name": n, "model": "m", "host": "http://x:1", "node": "Local"} for n in kin]),
                   mock.patch.object(main.cl, "KIN_BY_NAME", {n: {"name": n, "model": "m", "host": "http://x:1", "node": "Local"} for n in kin}),
                   mock.patch.object(main.cl, "reload_config", lambda: None)):
            pt.start(); self.addCleanup(pt.stop)
        return TestClient(main.app, raise_server_exceptions=False)

    @staticmethod
    def visible(html):
        html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
        html = re.sub(r"<[^>]+>", " ", html)
        return re.sub(r"\s+", " ", html)

    def test_every_quiet_page_wears_the_look_and_the_quiet_nav(self):
        c = self.client()
        for path in self.QUIET_PAGES:
            r = c.get(path); self.assertEqual(r.status_code, 200, path)
            self.assertRegex(r.text, r'<body class="quiet">', path); self.assertIn('class="q-nav"', r.text, path)
            for label in ("Home", "What it remembers", "While you were away", "Self-check", "Settings"):
                self.assertIn(f">{label}</a>", r.text, f"{path}: nav link {label}")

    def test_the_current_page_is_marked_in_the_nav(self):
        c = self.client()
        for path, label in (("/", "Home"), ("/memory", "What it remembers"), ("/away", "While you were away"), ("/settings", "Settings"), ("/selfcheck", "Self-check")):
            self.assertRegex(c.get(path).text, rf'aria-current="page"[^>]*>{re.escape(label)}</a>', path)

    def test_quiet_pages_use_the_customers_words_not_the_houses(self):
        c = self.client()
        for path in self.QUIET_PAGES:
            text = self.visible(c.get(path).text)
            for w in self.HOUSE_WORDS:
                self.assertNotRegex(text, rf"\b{w}\b", f"{path} shows house wording: {w}")

    def test_nothing_an_existing_customer_had_is_gone(self):
        c = self.client()
        for path in self.OLD_URLS:
            r = c.get(path); self.assertEqual(r.status_code, 200, f"{path} -> {r.status_code}")

    def test_every_link_in_the_quiet_nav_answers(self):
        c = self.client()
        hrefs = set(re.findall(r'<a href="(/[^"#?]*)"', c.get("/settings").text.split('class="q-nav"')[1].split("</nav>")[0]))
        self.assertTrue({"/", "/memory", "/away", "/selfcheck", "/settings"} <= hrefs)
        for h in hrefs:
            self.assertEqual(c.get(h).status_code, 200, h)

    def test_help_and_report_stay_one_click_away(self):
        html = self.client().get("/").text
        self.assertIn('id="help-open"', html); self.assertIn('id="report-open"', html)

    # ── home ──────────────────────────────────────────────────────────────────
    def test_one_ai_gets_the_quiet_home_one_status_line_and_one_box(self):
        r = self.client(kin=("Sage",)).get("/")
        self.assertIn('id="home"', r.text); self.assertIn("<strong>Sage</strong>", r.text)
        for s in ("On this computer", "Notifications: none", "Write a message", "Stays on this computer", 'href="/talk"', "Ask Sage something."):
            self.assertIn(s, r.text)
        self.assertNotIn("<img", r.text); self.assertNotIn("hero", r.text)             # nothing decorative above the conversation
        self.assertEqual(len(re.findall(r"<textarea", r.text.split('id="home"')[1].split("</main>")[0])), 1)           # one box in the page itself

    def test_the_status_line_says_quiet_only_when_nothing_acts_on_its_own(self):
        from extras import fresh_block
        quiet = self.client(cfg=dict(kin=[{"name": "Sage"}], **fresh_block())).get("/").text
        self.assertIn("<span>Quiet</span>", quiet)
        busy = self.client(kin=("Sage",)).get("/").text                               # an existing install: wander and the nightly note are on
        self.assertNotIn("<span>Quiet</span>", busy); self.assertIn("Active in the background", busy); import html as _h; self.assertIn("thinks while you're away", _h.unescape(busy))

    def test_more_than_one_ai_keeps_the_dashboard_and_so_does_nobody_yet(self):
        multi = self.client(kin=("Ada", "Bo")).get("/")
        self.assertNotIn('id="home"', multi.text)
        self.assertNotRegex(multi.text, r'<body class="quiet">')
        none = self.client(kin=()).get("/"); self.assertNotIn('id="home"', none.text)
        self.assertEqual(self.client(kin=("Sage",)).get("/dashboard").status_code, 200)
        self.assertNotIn('id="home"', self.client(kin=("Sage",)).get("/dashboard").text)

    def test_a_single_ai_who_still_uses_more_than_one_ai_keeps_the_dashboard(self):
        c = self.client(cfg={"kin": [{"name": "Sage"}], "extras": {"more_ais": True, "wander": False, "reflection": False, "naming_ritual": True, "news": True, "pulse": False}, "advanced": {"cluster": True}})
        self.assertNotIn('id="home"', c.get("/").text)

    def test_home_sends_nothing_but_the_chat_and_handles_the_ended_line(self):
        html = (ROOT / "templates" / "home.html").read_text()
        self.assertIn("/api/chat/", html); self.assertIn("[ENDED]", html); self.assertIn("ebEnded(", html)
        self.assertEqual(re.findall(r"fetch\('([^']+)'", html), ["/api/chat/"])

    def test_settings_has_the_appearance_choice_and_the_boundaries_first(self):
        t = self.client().get("/settings").text
        self.assertLess(t.index("Conversation boundaries"), t.index("Extras")); self.assertIn('id="st-theme"', t)
        for o in ("System", "Light", "Dark"):
            self.assertIn(f">{o}</option>", t)


@unittest.skipUnless(CHROME, "chromium not installed")
class PhoneWidth(unittest.TestCase):
    """A real headless Chromium at 390px: no sideways scroll, and every nav link on screen."""
    PROBE = ('<script>window.addEventListener("load",function(){var r=[];document.querySelectorAll(".q-links a,.q-links button").forEach(function(e){'
             'var b=e.getBoundingClientRect();if(b.right>innerWidth+1||b.left<-1)r.push(e.textContent.trim())});'
             'document.title="SW="+document.documentElement.scrollWidth+";IW="+innerWidth+";OFF="+r.join("|")});</script>')

    def render(self, path, width, theme=None):
        import main
        from fastapi.testclient import TestClient
        d = Path(tempfile.mkdtemp(prefix="eb_look_"))
        cfgp = d / "kin_config.json"; import extras; cfgp.write_text(json.dumps(dict(kin=[{"name": "Sage", "model": "m", "host": "http://x:1"}], **extras.fresh_block())))
        kin = [{"name": "Sage", "model": "m", "host": "http://x:1", "node": "Local"}]
        prior = main.app.dependency_overrides.get(main.require_auth); main.app.dependency_overrides[main.require_auth] = lambda: True
        try:
            with mock.patch.object(main, "_KIN_CONFIG_PATH", cfgp), mock.patch.object(main.cl, "KIN", kin), mock.patch.object(main.cl, "KIN_BY_NAME", {"Sage": kin[0]}):
                html = TestClient(main.app, raise_server_exceptions=False).get(path).text
        finally:
            if prior is None: main.app.dependency_overrides.pop(main.require_auth, None)
            else: main.app.dependency_overrides[main.require_auth] = prior
        html = html.replace('href="/static/', f'href="file://{ROOT}/static/').replace('src="/static/', f'src="file://{ROOT}/static/')
        html = html.replace("<html lang=\"en\">", f'<html lang="en" data-theme="{theme}">' if theme else "<html lang=\"en\">", 1)
        html = re.sub(r"<script\b(?![^>]*>\s*window\.addEventListener).*?</script>", "", html, flags=re.S)          # page scripts need a server
        html = html.replace("</body>", self.PROBE + "</body>")
        f = d / "p.html"; f.write_text(html, encoding="utf-8")
        out = subprocess.run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                              f"--window-size={width},900", "--virtual-time-budget=3000", "--dump-dom", f"file://{f}"],
                             capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"<title>(SW=\d+;IW=\d+;OFF=[^<]*)</title>", out)
        self.assertTrue(m, out[:300]); return dict(x.split("=", 1) for x in m.group(1).split(";"))

    def test_no_quiet_page_scrolls_sideways_on_a_phone_and_every_link_is_on_screen(self):
        for path in ("/", "/memory", "/away", "/settings", "/selfcheck", "/onboard", "/advanced"):
            r = self.render(path, 390)
            self.assertLessEqual(int(r["SW"]), int(r["IW"]) + 1, f"{path}: page is {r['SW']}px wide in a {r['IW']}px window")
            self.assertEqual(r["OFF"], "", f"{path}: nav items off screen: {r['OFF']}")

    def test_the_dark_theme_renders_too(self):
        r = self.render("/settings", 390, theme="dark")
        self.assertLessEqual(int(r["SW"]), int(r["IW"]) + 1)

    def test_the_probe_can_fail(self):
        # prove the measurement works: a wide fixed-width element must be reported
        d = Path(tempfile.mkdtemp()); f = d / "w.html"
        f.write_text('<html><body><div style="width:900px;height:10px"></div><script>document.title="SW="+document.documentElement.scrollWidth+";IW="+innerWidth+";OFF="</script></body></html>')
        out = subprocess.run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--window-size=390,900", "--virtual-time-budget=1000", "--dump-dom", f"file://{f}"], capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"SW=(\d+);IW=(\d+)", out); self.assertTrue(m)
        self.assertGreater(int(m.group(1)), int(m.group(2)))


if __name__ == "__main__":
    unittest.main()
