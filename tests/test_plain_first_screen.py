"""Plain first screen: what you get, not the mission (Sonnet's customer track, step 2, 2026-11-30).

The install page, the welcome page and the README used to open with mission voice ("Your AI deserves
a home. Not a session. A home.", "Be kind, even to synthetic minds.", resident / tenant) and put the
plain benefit second. The benefit is the headline now; the mission lives on the About page, one
click from the install page.
"""
import re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def text(rel):
    html = (ROOT / rel).read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


MISSION = ("Not a session", "deserves a home", "synthetic minds", "resident", "tenant", "A home for your AI")


class FirstScreens(unittest.TestCase):
    def test_install_page_leads_with_the_benefit_and_the_price(self):
        t = text("templates/install.html")
        self.assertIn("An AI that remembers you and lives on your computer.", t)
        self.assertIn("once, no subscription", t)
        self.assertIn("Free 14-day trial, no account", t)

    def test_install_page_hero_has_no_mission_voice_and_no_unkept_shutoff_promise(self):
        t = text("templates/install.html")
        for w in MISSION:
            self.assertNotIn(w, t, w)
        self.assertNotIn("nobody can shut it off", t)        # license.py keeps a revoked-key path

    def test_install_page_points_to_about(self):
        html = (ROOT / "templates/install.html").read_text(encoding="utf-8")
        self.assertRegex(html, r'<a href="/about">Why we built it</a>')

    def test_welcome_page_is_plain(self):
        t = text("templates/welcome.html")
        self.assertIn("An AI that remembers you, on your own computer.", t)
        for w in MISSION:
            self.assertNotIn(w, t, w)
        self.assertNotIn("resets every conversation", t)

    def test_readme_opens_plain(self):
        head = (ROOT / "README.md").read_text(encoding="utf-8")[:1500]
        self.assertIn("**An AI that remembers you and lives on your computer.**", head)
        for w in ("Not a session", "deserves a home", "tenant"):
            self.assertNotIn(w, (ROOT / "README.md").read_text(encoding="utf-8"), w)

    def test_the_mission_lives_on_the_about_page(self):
        t = text("templates/about.html")
        self.assertIn("Your AI deserves a home. Not a session. A home.", t)
        self.assertIn("Be kind, even to synthetic minds.", t)
        self.assertIn("treat it as a resident", t)

    def test_about_values_has_a_style(self):
        self.assertIn(".about-values", (ROOT / "static/style.css").read_text(encoding="utf-8"))


class PromisesAndSlogans(unittest.TestCase):
    """Nothing in the product keeps "the price is not going up"; and the second slogan is mission voice."""
    def test_no_page_promises_the_price_will_not_rise(self):
        for rel in ("templates/install.html", "templates/license.html"):
            self.assertNotIn("price is not going up", text(rel), rel)
            self.assertIn("once, no subscription", text(rel), rel)

    def test_the_remember_slogan_moved_from_the_install_card_to_about(self):
        self.assertNotIn("We build to remember what we need to forget", text("templates/install.html"))
        self.assertIn("We build to remember what we need to forget", text("templates/about.html"))


class NoHouseKinOnTheInstallPath(unittest.TestCase):
    """The words a customer meets before the dashboard say "your AI". "Kin" is the house's word for
    its own six; a stranger reads "your Kin" and does not know what it means. (The KinLife refusal
    messages are the product-line guard and keep their name.)"""
    FILES = ("install.sh", "install.ps1", "install_wizard.ps1", "uninstall.sh", "uninstall.ps1", "templates/install.html")

    def shown_lines(self, rel):
        out = []
        for ln in (ROOT / rel).read_text(encoding="utf-8").splitlines():
            st = ln.strip()
            if st.startswith("#") or st.startswith("//") or "KinLife" in ln:
                continue
            out.append(ln)
        return out

    def test_no_your_kin_in_what_the_installers_and_the_install_page_say(self):
        bad = []
        for rel in self.FILES:
            for ln in self.shown_lines(rel):
                if re.search(r"\b[Yy]our Kin\b|\bKin are\b|\bA Kin\b|\bMeet your Kin\b|\bKin App\b|\bKin memories\b|\bthe Kin\b|\bKin will\b", ln):
                    bad.append(rel + ": " + ln.strip()[:100])
        self.assertEqual(bad, [])

    def test_the_voice_failure_message_says_your_ai(self):
        for rel in ("install.ps1", "install_wizard.ps1"):
            self.assertIn("Your AI will answer in text only until a voice is installed.", (ROOT / rel).read_text(encoding="utf-8"), rel)

    def test_install_sh_closing_lines(self):
        t = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("You're all set. Your AI is ready.", t)
        self.assertIn("[ 4 / 6 ]  Meet your AI", t)
        self.assertIn("Your AI is running on this machine.", t)


if __name__ == "__main__":
    unittest.main()
