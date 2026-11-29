"""Wizard step 5: what the install reports about how Echo Bloom starts.

Clean Windows 11 test, 2026-11-29, standard account: Register-ScheduledTask was
denied, the wizard fell back to a Startup-folder shortcut, started the server,
made the shortcuts -- a working install -- and still drew a red X and ended
"Finished with 1 step(s) that did not complete". The decision lives in
Get-EbLauncherOutcome; this runs that function under PowerShell 7 and checks
the call site uses it. Skipped when pwsh is not installed.
"""
import json, shutil, subprocess, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIZ = (ROOT / "install_wizard.ps1").read_text(encoding="utf-8")
PWSH = shutil.which("pwsh")
B, E = "# >>> EB-TESTABLE: launcher outcome", "# <<< EB-TESTABLE: launcher outcome"


def block():
    return WIZ[WIZ.index(B):WIZ.index(E)]


@unittest.skipUnless(PWSH, "pwsh not installed")
class LauncherOutcome(unittest.TestCase):
    def outcome(self, task, startup):
        body = "Get-EbLauncherOutcome -TaskRegistered $%s -StartupShortcutOk $%s | ConvertTo-Json -Compress" % (task, startup)
        r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", block() + "\n" + body],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return json.loads(r.stdout)

    def test_task_registered_is_a_pass(self):
        self.assertEqual(self.outcome("true", "false")["State"], "done")

    def test_standard_account_startup_fallback_is_a_pass_not_a_red_x(self):
        o = self.outcome("false", "true")
        self.assertEqual(o["State"], "done")
        self.assertIn("Starts when you sign in", o["Detail"])
        self.assertNotIn("blocked", o["Detail"].lower())

    def test_no_launcher_at_all_is_still_a_warning_and_says_what_to_do(self):
        o = self.outcome("false", "false")
        self.assertEqual(o["State"], "warn")
        self.assertIn("Start Menu", o["Detail"])


class CallSite(unittest.TestCase):
    def test_step_five_uses_the_helper_and_only_marks_startup_ok_after_the_shortcut_saved(self):
        self.assertIn("Get-EbLauncherOutcome -TaskRegistered $taskRegistered -StartupShortcutOk $startupOk", WIZ)
        self.assertNotIn("Scheduled task was blocked on this account", WIZ)
        save = WIZ.index("$startupLnk.Save()")
        ok = WIZ.index("$startupOk = $true")
        self.assertTrue(save < ok < WIZ.index("Start-Process 'wscript.exe'"), "startupOk must follow Save() and precede the session start")
        self.assertIn("$startupOk = $false", WIZ)


if __name__ == "__main__":
    unittest.main()
