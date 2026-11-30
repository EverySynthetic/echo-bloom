"""The Windows launchers start the app on this computer only.

Clean Windows 11 test, 2026-11-29: the wizard and install.ps1 started the server
with --host 0.0.0.0. Windows Firewall asked about Python, and anyone on the same
Wi-Fi could open the login page (setting the first password from another machine
already needs the setup code, so this is hardening). Don's call (2026-11-29): bind 127.0.0.1. Cloudflare (wizard page 5) is
the supported way to reach it from elsewhere, and it connects to localhost.
"""
import re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = {n: (ROOT / n).read_text(encoding="utf-8") for n in ("install_wizard.ps1", "install.ps1")}
LAUNCH = re.compile(r"uvicorn main:app[^\r\n]*")


class LocalOnlyBind(unittest.TestCase):
    def test_no_windows_launcher_listens_on_every_interface(self):
        for name, text in FILES.items():
            self.assertNotIn("0.0.0.0", text, name + " still binds every network interface")

    def test_every_server_start_line_names_127_0_0_1(self):
        for name, text in FILES.items():
            lines = LAUNCH.findall(text)
            self.assertTrue(lines, name + " has no uvicorn start line")
            for ln in lines:
                self.assertIn("--host 127.0.0.1", ln, name + ": " + ln[:80])
                self.assertIn("--port 8090", ln)

    def test_install_ps1_has_both_launchers_covered(self):
        # the .bat fallback and the hidden .vbs the scheduled task runs
        self.assertEqual(len(LAUNCH.findall(FILES["install.ps1"])), 2)

    def test_remote_access_page_does_not_claim_network_reach(self):
        w = FILES["install_wizard.ps1"]
        self.assertIn("Right now your Kin only answers on this computer.", w)
        self.assertNotIn("only answers on this network", w)


if __name__ == "__main__":
    unittest.main()
