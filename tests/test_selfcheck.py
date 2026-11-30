"""Self-check page and "copy diagnostics" (Sonnet's customer track, step 3, 2026-11-30).

One screen that says Ollama / the AI's model / memory / voice / schedule are in place, each line
green or with a plain fix. selfcheck.evaluate() is pure and tested with crafted inputs;
probe_schedule() is tested with a fake command runner; the routes are tested with the real app.
"""
import asyncio, re, sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import selfcheck  # noqa: E402

H = "http://localhost:11434"
GOOD = {
    "ollama": {H: ["llama3.2:3b"]},
    "models": [{"name": "Ada", "host": H, "model": "llama3.2:3b"}],
    "vault": {"url": "http://localhost:8765", "up": True},
    "voice": {"piper": True, "voice_file": True, "onnxruntime": True},
    "schedule": {"kind": "linux", "state": "on", "detail": "timers active"},
}


def by_id(rows):
    return {r["id"]: r for r in rows}


class Evaluate(unittest.TestCase):
    def test_everything_in_place_is_five_ok_lines_and_no_fixes(self):
        rows = selfcheck.evaluate(GOOD)
        self.assertEqual([r["id"] for r in rows], ["ollama", "model", "memory", "voice", "schedule"])
        self.assertEqual(selfcheck.counts(rows), {"ok": 5, "fix": 0, "unknown": 0})
        for r in rows:
            self.assertEqual(r["fix"], "")

    def test_ollama_down_says_what_to_do_and_the_model_line_waits_instead_of_blaming(self):
        g = dict(GOOD, ollama={H: None})
        r = by_id(selfcheck.evaluate(g))
        self.assertEqual(r["ollama"]["status"], "fix"); self.assertIn("Open the Ollama app", r["ollama"]["fix"])
        self.assertEqual(r["model"]["status"], "unknown")                      # not "model missing"
        self.assertNotIn("ollama pull", r["model"]["fix"])

    def test_model_not_installed_gives_the_exact_pull_command(self):
        g = dict(GOOD, ollama={H: ["something-else:1b"]})
        m = by_id(selfcheck.evaluate(g))["model"]
        self.assertEqual(m["status"], "fix"); self.assertIn("ollama pull llama3.2:3b", m["fix"])

    def test_no_ai_set_up_yet_is_unknown_not_green(self):
        g = dict(GOOD, ollama={}, models=[])
        r = by_id(selfcheck.evaluate(g))
        self.assertEqual(r["ollama"]["status"], "unknown"); self.assertEqual(r["model"]["status"], "unknown")
        self.assertIn("/onboard", r["model"]["fix"])

    def test_memory_down_and_memory_not_set(self):
        self.assertEqual(by_id(selfcheck.evaluate(dict(GOOD, vault={"url": "http://localhost:8765", "up": False})))["memory"]["status"], "fix")
        self.assertEqual(by_id(selfcheck.evaluate(dict(GOOD, vault={"url": "none", "up": None})))["memory"]["status"], "unknown")
        self.assertEqual(by_id(selfcheck.evaluate(dict(GOOD, vault=None)))["memory"]["status"], "unknown")

    def test_voice_says_text_only_and_names_each_missing_part(self):
        v = by_id(selfcheck.evaluate(dict(GOOD, voice={"piper": True, "voice_file": True, "onnxruntime": False})))["voice"]
        self.assertEqual(v["status"], "fix")
        self.assertIn("text only", v["detail"]); self.assertIn("onnxruntime", v["detail"]); self.assertNotIn("piper is not installed", v["detail"])
        v2 = by_id(selfcheck.evaluate(dict(GOOD, voice={})))["voice"]
        for part in ("piper is not installed", "no voice file", "onnxruntime"):
            self.assertIn(part, v2["detail"])

    def test_schedule_off_and_unknown(self):
        s = by_id(selfcheck.evaluate(dict(GOOD, schedule={"kind": "linux", "state": "off", "detail": "x", "fix": "do y"})))["schedule"]
        self.assertEqual((s["status"], s["fix"]), ("fix", "do y"))
        u = by_id(selfcheck.evaluate(dict(GOOD, schedule={"kind": "plan9", "state": "unknown"})))["schedule"]
        self.assertEqual(u["status"], "unknown")

    def test_empty_input_never_raises_and_is_never_green(self):
        rows = selfcheck.evaluate({})
        self.assertEqual(len(rows), 5); self.assertEqual(selfcheck.counts(rows)["ok"], 0)

    def test_no_verdict_words_in_any_line(self):
        bad = re.compile(r"\b(safe|secure|clean|protected|healthy|compromised)\b", re.I)
        for g in (GOOD, {}, dict(GOOD, ollama={H: None}), dict(GOOD, voice={}), dict(GOOD, vault={"url": "x", "up": False})):
            for r in selfcheck.evaluate(g):
                self.assertFalse(bad.search(" ".join((r["label"], r["detail"], r["fix"]))), r)

    def test_summary_text_lists_every_line_with_a_mark_and_the_fix(self):
        t = selfcheck.summary(selfcheck.evaluate(dict(GOOD, ollama={H: None})))
        self.assertTrue(t.startswith("Self-check")); self.assertIn("[fix] Ollama is answering", t)
        self.assertIn("Fix: Open the Ollama app", t); self.assertIn("[ok] The voice is set up", t)


class Schedule(unittest.TestCase):
    def run_with(self, platform, table):
        def fake(argv, timeout=5.0):
            out = table.get(tuple(argv))
            return None if out is None else SimpleNamespace(returncode=out[0], stdout=out[1], stderr="")
        with mock.patch.object(selfcheck.shutil, "which", return_value="/usr/bin/systemctl"):
            return selfcheck.probe_schedule(platform, fake)

    def test_linux_both_timers_active(self):
        t = {("systemctl", "--user", "is-active", u): (0, "active\n") for u in ("echo_bloom_bedtime.timer", "echo_bloom_reflect.timer")}
        self.assertEqual(self.run_with("linux", t)["state"], "on")

    def test_linux_a_stopped_timer_is_off_with_the_command(self):
        t = {("systemctl", "--user", "is-active", "echo_bloom_bedtime.timer"): (3, "inactive\n"),
             ("systemctl", "--user", "is-active", "echo_bloom_reflect.timer"): (0, "active\n")}
        r = self.run_with("linux", t)
        self.assertEqual(r["state"], "off"); self.assertIn("systemctl --user start echo_bloom_bedtime.timer", r["fix"])

    def test_linux_no_answer_is_unknown(self):
        self.assertEqual(self.run_with("linux", {})["state"], "unknown")

    def test_mac(self):
        on = {("launchctl", "list"): (0, "1\t0\tcom.everysynthetic.echobloom.bedtime\n2\t0\tcom.everysynthetic.echobloom.reflect\n")}
        self.assertEqual(self.run_with("darwin", on)["state"], "on")
        self.assertEqual(self.run_with("darwin", {("launchctl", "list"): (0, "")})["state"], "off")

    def test_windows(self):
        self.assertEqual(self.run_with("win32", {("schtasks", "/Query", "/TN", "EchoBloom"): (0, "")})["state"], "on")
        self.assertEqual(self.run_with("win32", {("schtasks", "/Query", "/TN", "EchoBloom"): (1, "")})["state"], "off")


class Gather(unittest.TestCase):
    def test_nothing_listening_is_down_not_an_exception(self):
        cfg = {"kin": [{"name": "Ada", "host": "http://127.0.0.1:9", "model": "m"}]}
        with mock.patch.object(selfcheck, "probe_schedule", return_value={"state": "unknown"}), \
             mock.patch.object(selfcheck, "probe_voice", return_value={}):
            g = asyncio.run(selfcheck.gather(cfg, vault_url="http://127.0.0.1:9"))
        self.assertEqual(g["ollama"], {"http://127.0.0.1:9": None})
        self.assertFalse(g["vault"]["up"])
        rows = selfcheck.evaluate(g)
        self.assertEqual(by_id(rows)["ollama"]["status"], "fix")


class Routes(unittest.TestCase):
    def client(self):
        import main
        from fastapi.testclient import TestClient
        self.main = main
        self.prior = main.app.dependency_overrides.get(main.require_auth)
        main.app.dependency_overrides[main.require_auth] = lambda: True
        self.addCleanup(self.restore)
        return TestClient(main.app, raise_server_exceptions=False)

    def restore(self):
        if self.prior is None:
            self.main.app.dependency_overrides.pop(self.main.require_auth, None)
        else:
            self.main.app.dependency_overrides[self.main.require_auth] = self.prior

    def test_page_renders_with_both_buttons_and_the_text_box(self):
        r = self.client().get("/selfcheck")
        self.assertEqual(r.status_code, 200, r.text[:300])
        for s in ("CHECK AGAIN", "COPY DIAGNOSTICS", 'id="sc-text"', "/api/selfcheck", "/api/report/preview"):
            self.assertIn(s, r.text)

    def test_nav_links_to_it(self):
        self.assertIn('href="/selfcheck"', self.client().get("/selfcheck").text)

    def test_api_returns_five_checks_and_text_and_redacts_keys(self):
        c = self.client()
        async def fake(config, **kw):
            return dict(GOOD, ollama={H: None})
        with mock.patch.object(selfcheck, "gather", fake):
            r = c.get("/api/selfcheck")
        self.assertEqual(r.status_code, 200, r.text[:300])
        d = r.json()
        self.assertEqual(len(d["checks"]), 5); self.assertEqual(d["counts"]["fix"], 1)
        self.assertIn("[fix] Ollama is answering", d["text"])

    def test_text_goes_through_the_report_redaction(self):
        c = self.client()
        async def fake(config, **kw):
            return dict(GOOD, vault={"url": "http://x/?token=SECRETSECRET1234567890", "up": False})
        with mock.patch.object(selfcheck, "gather", fake):
            d = c.get("/api/selfcheck").json()
        self.assertNotIn("SECRETSECRET1234567890", d["text"])

    def test_page_needs_a_login(self):
        import main
        from fastapi.testclient import TestClient
        prior = main.app.dependency_overrides.pop(main.require_auth, None)      # other test modules set this at import
        try:
            r = TestClient(main.app, raise_server_exceptions=False, follow_redirects=False).get("/api/selfcheck")
        finally:
            if prior is not None:
                main.app.dependency_overrides[main.require_auth] = prior
        self.assertIn(r.status_code, (302, 303, 307, 401, 403))


if __name__ == "__main__":
    unittest.main()
