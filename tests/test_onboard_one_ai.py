"""Setup for the quiet watcher (Release B, E4): one AI, no naming ritual, plain words, the quiet frame.
Anyone who already has an AI keeps what they had: the ritual button if they had it, the add form if they use more than one AI."""
import json, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT))
import extras  # noqa: E402

RITUAL = "LET THEM NAME THEMSELVES"


class Onboard(unittest.TestCase):
    def page(self, cfg):
        import main
        from fastapi.testclient import TestClient
        d = Path(tempfile.mkdtemp(prefix="eb_onb_")); p = d / "kin_config.json"
        p.write_text(json.dumps(cfg))
        prior = main.app.dependency_overrides.get(main.require_auth)
        main.app.dependency_overrides[main.require_auth] = lambda: True
        self.addCleanup(lambda: (main.app.dependency_overrides.pop(main.require_auth, None) if prior is None
                                 else main.app.dependency_overrides.__setitem__(main.require_auth, prior)))
        cl_cfg = dict(cfg)
        with mock.patch.object(main, "_KIN_CONFIG_PATH", p), mock.patch.object(main.cl, "load_kin_config_raw", lambda: cl_cfg), \
             mock.patch.object(main, "_ollama_on_this_machine", mock.AsyncMock(return_value=True)):
            return TestClient(main.app, raise_server_exceptions=False).get("/onboard")

    @staticmethod
    def visible(html):
        html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I); html = re.sub(r"<!--.*?-->", " ", html, flags=re.S)
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))

    def test_a_first_install_gets_one_ai_and_no_naming_ritual(self):
        r = self.page({"nodes": [], "kin": [], "owner": {}})
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertNotIn(RITUAL, r.text); self.assertNotIn("runNamingRitual()", r.text.split("<script>")[0])
        self.assertIn("Use this AI", r.text); self.assertNotIn("Add this AI", r.text)
        self.assertIn("const ONE_AI = true;", r.text); self.assertIn('id="kin-form"', r.text)

    def test_an_existing_install_with_the_ritual_extra_on_keeps_the_button(self):
        cfg = {"nodes": [], "kin": [{"name": "Ada", "model": "m"}], **extras.derive_block({"kin_count": 1, "wander": True, "reflection": True, "pulse": True, "web": True})}
        r = self.page(cfg)
        self.assertIn(RITUAL, r.text)                                     # an existing customer already had it
        self.assertIn("const ONE_AI = true;", r.text)                      # but still one AI

    def test_someone_who_uses_more_than_one_ai_keeps_the_add_form(self):
        cfg = {"nodes": [], "kin": [{"name": "Ada", "model": "m"}, {"name": "Bo", "model": "m"}],
               **extras.derive_block({"kin_count": 2, "wander": True, "reflection": True, "pulse": True, "web": True})}
        r = self.page(cfg)
        self.assertIn("Add this AI", r.text); self.assertIn("const ONE_AI = false;", r.text); self.assertIn("Your AIs", r.text)

    def test_switching_the_ritual_off_hides_it_for_an_existing_install(self):
        blk = extras.derive_block({"kin_count": 1, "wander": True, "reflection": True, "pulse": True, "web": True}); blk["extras"]["naming_ritual"] = False
        self.assertNotIn(RITUAL, self.page({"nodes": [], "kin": [{"name": "Ada", "model": "m"}], **blk}).text)

    def test_the_setup_page_wears_the_quiet_frame_and_plain_words(self):
        r = self.page({"nodes": [], "kin": [], "owner": {}})
        self.assertRegex(r.text, r'<body class="quiet">'); self.assertIn('class="q-nav"', r.text)
        text = self.visible(r.text)
        for w in ("Kin", "Vault", "Qdrant", "Roundtable", "Pulse", "Wander", "vault", "wander"):
            self.assertNotRegex(text, rf"\b{w}\b", f"setup shows house wording: {w}")
        for s in ("Your AI", "Next: memory", "Open Echo"):
            self.assertIn(s, text)

    def test_the_form_goes_once_there_is_one_ai_in_one_ai_mode(self):
        html = self.page({"nodes": [], "kin": [], "owner": {}}).text
        self.assertRegex(html, r"form\.style\.display = \(ONE_AI && kin\.length >= 1\) \? 'none' : ''")

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_the_setup_script_still_parses(self):
        html = self.page({"nodes": [], "kin": [], "owner": {}}).text
        body = "\n".join(re.findall(r"<script>(.*?)</script>", html, re.S))
        f = Path(tempfile.mkdtemp()) / "t.js"; f.write_text(body)
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[:400])


if __name__ == "__main__":
    unittest.main()
