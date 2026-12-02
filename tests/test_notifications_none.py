"""Release B, E7: Echo never notifies. No push, no pop-up, no desktop toast, no email except the one the person set up.
The status line and the self-check page say exactly that, and a guard keeps it true: any code that could notify fails here."""
import json, re, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT))
import extras  # noqa: E402

PATTERN = re.compile(r"ntfy|notify-send|osascript|display notification|win10toast|plyer|BurntToast|ToastNotification|NotifyIcon|balloon|pushover"
                     r"|new\s+Notification\s*\(|Notification\.requestPermission|pushManager|PushManager|showNotification|notificationclick|gcm_sender_id"
                     r"|addEventListener\(\s*['\"]push['\"]|SendNotification|Send-MailMessage", re.I)
SCAN = [p for ext in ("*.py", "*.sh", "*.ps1", "*.js", "*.html", "*.json") for p in ROOT.rglob(ext)]
SKIP = ("/tests/", "/license_server/", "/companion/", "/windows_installer/", "/node_modules/", "/.git/", "/__pycache__/")


def product_files():
    return [p for p in SCAN if not any(s in str(p).replace("\\", "/") for s in SKIP) and p.is_file()]


class NoNotificationCode(unittest.TestCase):
    def test_nothing_in_the_product_can_push_pop_up_or_toast(self):
        hits = []
        for p in product_files():
            for i, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
                if PATTERN.search(line):
                    hits.append(f"{p.relative_to(ROOT)}:{i}: {line.strip()[:100]}")
        self.assertEqual(hits, [], "notification code found:\n" + "\n".join(hits))

    def test_the_guard_can_fail(self):
        self.assertTrue(PATTERN.search("Notification.requestPermission()")); self.assertTrue(PATTERN.search("reg.pushManager.subscribe(x)"))
        self.assertTrue(PATTERN.search("subprocess.run(['notify-send', 'hi'])")); self.assertTrue(PATTERN.search("curl ntfy.sh/topic"))
        self.assertFalse(PATTERN.search("a plain line of text"))

    def test_the_service_worker_only_caches_and_never_listens_for_push(self):
        sw = (ROOT / "static" / "sw.js").read_text()
        for bad in ("push", "notification", "sync"):
            self.assertNotRegex(sw, rf"addEventListener\(\s*['\"]{bad}", bad)

    def test_the_manifest_asks_for_no_push_sender(self):
        man = json.loads((ROOT / "static" / "manifest.json").read_text())
        self.assertNotIn("gcm_sender_id", man)


class SaysSo(unittest.TestCase):
    def client(self, cfg):
        import main
        from fastapi.testclient import TestClient
        d = Path(tempfile.mkdtemp(prefix="eb_note_")); p = d / "kin_config.json"; p.write_text(json.dumps(cfg))
        prior = main.app.dependency_overrides.get(main.require_auth); main.app.dependency_overrides[main.require_auth] = lambda: True
        self.addCleanup(lambda: (main.app.dependency_overrides.pop(main.require_auth, None) if prior is None
                                 else main.app.dependency_overrides.__setitem__(main.require_auth, prior)))
        kin = [{"name": "Sage", "model": "m", "host": "http://x:1", "node": "Local"}]
        for pt in (mock.patch.object(main, "_KIN_CONFIG_PATH", p), mock.patch.object(main.cl, "KIN", kin), mock.patch.object(main.cl, "KIN_BY_NAME", {"Sage": kin[0]})):
            pt.start(); self.addCleanup(pt.stop)
        from fastapi.testclient import TestClient
        return TestClient(main.app, raise_server_exceptions=False)

    def cfg(self, reflection, email=True):
        c = {"kin": [{"name": "Sage"}], **extras.fresh_block(), "owner": {"name": "Sam"}}
        c["extras"]["reflection"] = reflection
        if email: c["owner"].update(email="sam@example.org", gmail_pass="app-password")
        return c

    def test_none_when_nothing_can_leave(self):
        for cfg in (self.cfg(False), self.cfg(True, email=False), self.cfg(False, email=False)):
            c = self.client(cfg)
            self.assertIn("Notifications: none", c.get("/").text)
            sc = c.get("/selfcheck").text
            self.assertIn("Notifications: none.", sc); self.assertIn("never sends you a message, email or pop-up", sc)

    def test_it_names_the_one_email_when_the_nightly_note_and_an_address_are_both_set_up(self):
        c = self.client(self.cfg(True))
        home = c.get("/").text; self.assertIn("Notifications: a nightly email", home); self.assertNotIn("Notifications: none", home)
        sc = c.get("/selfcheck").text
        self.assertIn("Notifications: a nightly email.", sc); self.assertIn("sends no messages or pop-ups", sc); self.assertNotIn("never sends you a message, email", sc)

    def test_an_old_install_whose_nightly_note_is_on_and_has_email_is_told_the_truth(self):
        cfg = {"kin": [{"name": "Sage"}], **extras.derive_block({"kin_count": 1, "wander": True, "reflection": True, "pulse": True, "web": True}),
               "owner": {"email": "sam@example.org", "gmail_pass": "x"}}
        self.assertIn("Notifications: a nightly email", self.client(cfg).get("/").text)


if __name__ == "__main__":
    unittest.main()
