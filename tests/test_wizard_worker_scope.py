"""The install worker runs in its OWN PowerShell runspace, so it cannot call functions defined at script scope.

2026-12-01, r5 on the Win11 VM: the product-line guard defined Get-EchoBloomDataDir / Write-ProductLine at
script scope and the worker called them. Inside the worker they do not exist: "The term 'Get-EchoBloomDataDir'
is not recognized", the try block threw, PRODUCT_LINE was never written, kin_presence.py and license.py were
never copied, verify_deploy failed and the page showed a red X. A green Linux test of the wizard's text could
not see it. These tests use PowerShell's own parser (pwsh) and a real second runspace. Skipped if pwsh is absent
(the release is built on Frosty, which has it).
"""
import json, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIZ = ROOT / "install_wizard.ps1"
SCOPE_PS1 = ROOT / "tests" / "wizard_worker_scope.ps1"
PWSH = shutil.which("pwsh")


def scope_report(path):
    r = subprocess.run([PWSH, "-NoProfile", "-File", str(SCOPE_PS1), str(path)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(PWSH, "pwsh not installed")
class WorkerScope(unittest.TestCase):
    def test_the_wizard_parses_and_the_worker_is_found(self):
        rep = scope_report(WIZ)
        self.assertEqual(rep["parse_errors"], [])
        self.assertTrue(rep["worker_found"])

    def test_the_worker_calls_no_function_that_only_exists_outside_it(self):
        self.assertEqual(scope_report(WIZ)["outside_functions_called_in_worker"], [])

    def test_the_checker_does_catch_the_r5_mistake(self):
        # the exact r5 text: a call to a script-scope function from inside the worker
        text = WIZ.read_text(encoding="utf-8")
        marker = "                        try {\n                            $plDir"
        self.assertIn(marker, text)
        bad = text.replace(marker, "                        Write-ProductLine -DataDir (Get-EchoBloomDataDir) -Line echo\n" + marker, 1)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "wizard_bad.ps1"; p.write_text(bad, encoding="utf-8")
            self.assertEqual(sorted(scope_report(p)["outside_functions_called_in_worker"]), ["Get-EchoBloomDataDir", "Write-ProductLine"])


@unittest.skipUnless(PWSH, "pwsh not installed")
class ProductLineWrite(unittest.TestCase):
    TEXT = WIZ.read_text(encoding="utf-8")

    def snippet(self):
        a = self.TEXT.index("                        try {\n                            $plDir")
        b = self.TEXT.index("} catch { Write-WizLog \"PRODUCT_LINE not written", a)
        end = self.TEXT.index("\n", b)
        return self.TEXT[a:end]

    def test_it_sits_in_its_own_try_so_it_can_never_abort_the_copy_after_it(self):
        s = self.snippet()
        self.assertEqual(s.count("try {"), 1); self.assertIn("catch {", s)
        i_pl = self.TEXT.index("-Value 'echo' -Encoding ascii -ErrorAction Stop"); i_copy = self.TEXT.index("foreach ($shared in @('kin_presence.py', 'license.py'))")
        self.assertLess(i_pl, i_copy)

    def test_it_writes_echo_from_a_separate_runspace_with_no_functions_of_ours(self):
        with tempfile.TemporaryDirectory() as d:
            script = (
                "$env:ECHO_BLOOM_DATA_DIR = $args[0]\n"
                "$worker = { function Write-WizLog { param($m) }\n" + self.snippet() + "\n }\n"
                "$rs = [runspacefactory]::CreateRunspace(); $rs.Open()\n"
                "$ps = [powershell]::Create(); $ps.Runspace = $rs; $null = $ps.AddScript($worker); $null = $ps.Invoke()\n"
                "$ps.Streams.Error | ForEach-Object { Write-Output ('ERR ' + $_) }\n")
            sp = Path(d) / "t.ps1"; sp.write_text(script, encoding="utf-8")
            r = subprocess.run([PWSH, "-NoProfile", "-File", str(sp), d], capture_output=True, text=True, timeout=120)
            self.assertNotIn("ERR", r.stdout, r.stdout + r.stderr)
            self.assertEqual((Path(d) / "PRODUCT_LINE").read_text().strip(), "echo")

    def test_a_failure_is_logged_not_thrown(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "afile"; f.write_text("x")          # a data dir that is a file: Set-Content must fail
            script = (
                "$env:ECHO_BLOOM_DATA_DIR = $args[0]; $log = @()\n"
                "function Write-WizLog { param($m) $script:log += $m }\n" + self.snippet() + "\n"
                "Write-Output ('LOG=' + ($log -join '|'))\n")
            sp = Path(d) / "t2.ps1"; sp.write_text(script, encoding="utf-8")
            r = subprocess.run([PWSH, "-NoProfile", "-File", str(sp), str(f)], capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("LOG=PRODUCT_LINE not written", r.stdout)


if __name__ == "__main__":
    unittest.main()
