"""The Windows download on /install is the code-signed EchoBloomSetup.exe, not the unsigned .bat,
and the page no longer says the installer is unsigned. (Signed 2026-11-29; see windows_installer/.)"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

main.app.dependency_overrides[main.require_auth] = lambda: True
main.app.dependency_overrides[main.require_auth_only] = lambda: True
client = TestClient(main.app)


class InstallPageWindowsCard(unittest.TestCase):
    def setUp(self):
        self.html = client.get("/install").text

    def test_download_button_is_the_signed_exe(self):
        import re
        primary = re.search(r'<a class="install-btn install-btn-primary" href="([^"]+)"', self.html)
        self.assertTrue(primary, "no primary download button on /install")
        self.assertEqual(primary.group(1), "/EchoBloomSetup.exe")

    def test_no_unsigned_notice_left(self):
        self.assertTrue("code-signed yet" not in self.html, "page still says unsigned")
        self.assertTrue("Run anyway" not in self.html, "page still coaches Run anyway")

    def test_names_the_publisher_honestly(self):
        self.assertTrue("Signed by Donald Mellinger" in self.html, "publisher name missing")

    def test_command_alternative_still_there(self):
        self.assertTrue("install_wizard.ps1 | iex" in self.html, "command alternative missing")


class ExeRoute(unittest.TestCase):
    def test_404_when_the_file_is_not_placed(self):
        with tempfile.TemporaryDirectory() as d, patch.object(main, "BASE_DIR", Path(d)):
            self.assertEqual(client.get("/EchoBloomSetup.exe").status_code, 404)

    def test_serves_the_placed_file_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as d, patch.object(main, "BASE_DIR", Path(d)):
            (Path(d) / "downloads").mkdir()
            (Path(d) / "downloads" / "EchoBloomSetup.exe").write_bytes(b"MZ\x90\x00signed-bytes")
            r = client.get("/EchoBloomSetup.exe")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.content, b"MZ\x90\x00signed-bytes")
            self.assertIn("EchoBloomSetup.exe", r.headers["content-disposition"])

    def test_updater_bat_route_is_untouched(self):
        self.assertEqual(client.get("/EchoBloom-Install.bat").status_code, 200)


if __name__ == "__main__":
    unittest.main()
