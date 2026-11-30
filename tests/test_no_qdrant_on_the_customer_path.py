"""No customer-facing page or installer list names Qdrant (Sonnet's customer track, step 2, 2026-11-30).

No installer has ever shipped a Qdrant server (scripts/vault_server.py says so); search by meaning
runs on the vault's own embeddings through Ollama. The README, the Windows wizard's "what this
installs" page, install.ps1's package list and the vault page's ingest hint still named it, which
told a customer a database server was part of the product. The code that uses a Qdrant someone set
up by hand is untouched.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class NoQdrantInCustomerCopy(unittest.TestCase):
    def test_readme(self):
        self.assertNotIn("Qdrant", read("README.md"))
        self.assertNotIn("qdrant", read("README.md").lower())

    def test_wizard_what_this_installs_page(self):
        t = read("install_wizard.ps1")
        start = t.index("WHAT THIS INSTALLS"); end = t.index("Start Menu shortcut", start)
        self.assertNotIn("qdrant", t[start:end].lower())

    def test_install_ps1_package_list_shown_to_the_user(self):
        t = read("install.ps1")
        start = t.index("aiohttp          async HTTP"); end = t.index("psutil           process control", start)
        self.assertNotIn("qdrant", t[start:end].lower())

    def test_vault_page_ingest_hint(self):
        html = read("templates/vault.html")
        i = html.index('class="ingest-hint">Text is chunked')
        self.assertNotIn("Qdrant", html[i:i + 200])

    def test_the_wizard_page_still_lists_the_voice_and_speech_packages(self):
        t = read("install_wizard.ps1")
        self.assertIn("'faster-whisper  piper-tts  aiohttp'", t)


if __name__ == "__main__":
    unittest.main()
