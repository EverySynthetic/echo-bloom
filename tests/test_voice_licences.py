"""Echo is sold. Voices trained on research-only or non-commercial recordings must not be fetched or offered."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FINE = {"kristin", "john", "cori", "alba"}          # licence read in each MODEL_CARD, 2026-12-30


class VoiceLicences(unittest.TestCase):
    def test_what_we_fetch_and_offer(self):
        for name in ("install.sh", "install.ps1", "install_wizard.ps1"):
            got = set(re.findall(r"en_[A-Z]{2}-([a-z_]+)-(?:low|medium|high)", (ROOT / name).read_text(encoding="utf-8-sig")))
            self.assertTrue(got and got <= FINE, (name, got))
        main = (ROOT / "main.py").read_text(encoding="utf-8")
        shop = main[main.index("PIPER_VOICE_CATALOGUE = ["):]
        got = set(re.findall(r'"id":\s+"en_[A-Z]{2}-([a-z_]+)-', shop[:shop.index("\n]\n")]))
        self.assertEqual(got, FINE)

    def test_the_fallback_is_the_one_the_installer_brings(self):
        voice = re.search(r'_GENERIC_VOICE = "(.+)\.onnx"', (ROOT / "talk_media.py").read_text(encoding="utf-8"))[1]
        self.assertIn(voice, (ROOT / "install.sh").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
