"""Release B, E5: Advanced and Extras placement, house wording out of the default build, nothing lost for existing customers."""
import json, re, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT))
import extras  # noqa: E402

README = (ROOT / "README.md").read_text()


class Placement(unittest.TestCase):
    def client(self, kin=("Sage",), cfg=None):
        import main
        from fastapi.testclient import TestClient
        d = Path(tempfile.mkdtemp(prefix="eb_e5_")); p = d / "kin_config.json"
        existing = dict(kin=[{"name": n} for n in kin], **extras.derive_block({"wander": True, "reflection": True, "pulse": True, "web": True, "kin_count": len(kin)}))
        p.write_text(json.dumps(cfg if cfg is not None else existing))
        for dep in (main.require_auth, main.require_auth_only):          # /about uses the second one
            prior = main.app.dependency_overrides.get(dep); main.app.dependency_overrides[dep] = lambda: True
            self.addCleanup(lambda dep=dep, prior=prior: (main.app.dependency_overrides.pop(dep, None) if prior is None
                                                          else main.app.dependency_overrides.__setitem__(dep, prior)))
        klist = [{"name": n, "model": "m", "host": "http://x:1", "node": "Local"} for n in kin]
        for pt in (mock.patch.object(main, "_KIN_CONFIG_PATH", p), mock.patch.object(main.cl, "KIN", klist),
                   mock.patch.object(main.cl, "KIN_BY_NAME", {k["name"]: k for k in klist})):
            pt.start(); self.addCleanup(pt.stop)
        from fastapi.testclient import TestClient
        return TestClient(main.app, raise_server_exceptions=False)

    @staticmethod
    def visible(html):
        html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))

    def nav_hrefs(self, c, path="/settings"):
        return re.findall(r'<a href="(/[^"#?]*)"', c.get(path).text.split('class="q-nav"')[1].split("</nav>")[0])

    def test_the_main_bar_is_five_links_plus_advanced_and_license(self):
        self.assertEqual(self.nav_hrefs(self.client()), ["/", "/", "/memory", "/away", "/selfcheck", "/settings", "/advanced", "/license"])

    def test_the_cluster_setup_and_room_moved_under_advanced_and_nothing_was_removed(self):
        c = self.client(kin=("Ada", "Bo"))
        page = c.get("/advanced"); self.assertEqual(page.status_code, 200)
        hrefs = set(re.findall(r'<a href="(/[^"#?]*)"', page.text.split("</nav>")[1]))
        for h in ("/onboard", "/cores", "/install", "/kin/Ada", "/kin/Bo", "/room", "/talk", "/about", "/license", "/dashboard"):
            self.assertIn(h, hrefs, f"{h} is not reachable from Advanced")
        for h in hrefs:
            self.assertEqual(c.get(h).status_code, 200, h)

    def test_the_room_link_only_appears_for_someone_who_uses_more_than_one_ai(self):
        self.assertNotIn('href="/room"', self.client(kin=("Sage",)).get("/advanced").text)
        self.assertIn('href="/room"', self.client(kin=("Ada", "Bo")).get("/advanced").text)

    def test_advanced_uses_the_customers_words(self):
        text = self.visible(self.client().get("/advanced").text)
        for w in ("Kin", "Vault", "Qdrant", "Roundtable", "Pulse", "Wander", "Bedtime"):
            self.assertNotRegex(text, rf"\b{w}\b", w)

    def test_settings_shows_decline_and_ending_as_always_on_with_no_switch(self):
        text = self.client().get("/settings").text
        boundaries = text.split("Conversation boundaries")[1].split("Extras</div>")[0]
        self.assertEqual(boundaries.count("Always on"), 2)
        self.assertIn("may say no or not now", boundaries); self.assertIn("may end a conversation", boundaries)
        self.assertNotIn("q-switch", boundaries); self.assertNotIn("<button", boundaries)

    # ── About and the hero ────────────────────────────────────────────────────
    def test_about_starts_plain_wears_the_look_and_keeps_the_story_below(self):
        t = self.client().get("/about").text
        self.assertRegex(t, r'<body class="quiet">')
        plain, story = t.split('class="about-hero"')[0], t
        for s in ("An AI that lives on your computer and remembers you", "$20 once", "It may say no", "Nothing runs in the background until you switch it on"):
            self.assertIn(s, plain)
        self.assertIn("The Crew", story); self.assertIn("We build to remember what we need to forget", story)     # nothing of the story is lost

    def test_the_hero_is_on_about_only_shown_in_dark_and_never_on_home(self):
        self.assertTrue((ROOT / "static" / "echo_first_screen_hero_v1.webp").exists())
        self.assertIn("echo_first_screen_hero_v1.webp", self.client().get("/about").text)
        for path in ("/", "/memory", "/away", "/settings", "/selfcheck", "/onboard", "/advanced"):
            self.assertNotIn("echo_first_screen_hero", self.client().get(path).text, path)
        css = (ROOT / "static" / "quiet.css").read_text()
        self.assertRegex(css, r"\.q-hero \{ display: none;")
        self.assertRegex(css, r'prefers-color-scheme: dark\) \{ :root:not\(\[data-theme="light"\]\) \.q-hero \{ display: block; \}')
        self.assertIn(':root[data-theme="dark"] .q-hero { display: block; }', css)

    # ── README ────────────────────────────────────────────────────────────────
    def test_the_readme_leads_with_what_a_new_install_gets_and_names_every_extra_as_off(self):
        feats = README.split("## Features")[1].split("---")[0]
        self.assertIn("What you get on a new install", feats); self.assertIn("all off on a new install", feats)
        for extra in ("Thinks while you're away", "Reads the news", "Nightly note", "Name ritual", "More than one AI", "Several computers"):
            self.assertIn(extra, feats)
        for house in ("Wander Roundtable", "Bedtime ritual", "The Vault", "your Kin"):
            self.assertNotIn(house, feats)
        self.assertIn("It can say no", feats); self.assertIn("no notifications", feats)


if __name__ == "__main__":
    unittest.main()
