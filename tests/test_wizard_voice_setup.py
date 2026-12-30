"""Wizard voice setup (Install-EbVoice), run under PowerShell 7 with the native commands stubbed.

Clean Win11 test, 2026-11-29: `voice download exit=1`, step 4 still a green tick,
Kin installed mute. Causes reproduced and fixed by hand in the VM:
  1. onnxruntime needs the Microsoft Visual C++ runtime ("DLL load failed").
  2. piper.download_voices then failed CERTIFICATE_VERIFY_FAILED on a clean Windows
     trust store; SSL_CERT_FILE=certifi's bundle fixed it.
These tests pin the decisions: the runtime is installed only when the engine will not load,
before the download; the download gets the certifi bundle; and every failure comes back as
a warning that says the Kin will answer in text only -- never a quiet pass.
Skipped when pwsh is not installed.
"""
import json, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIZ = (ROOT / "install_wizard.ps1").read_text(encoding="utf-8")
PWSH = shutil.which("pwsh")
B, E = "# >>> EB-TESTABLE: voice setup", "# <<< EB-TESTABLE: voice setup"
BUNDLE = "C:\\py\\certifi\\cacert.pem"


def block():
    return WIZ[WIZ.index(B):WIZ.index(E)]


@unittest.skipUnless(PWSH, "pwsh not installed")
class VoiceSetup(unittest.TestCase):
    def run_ps(self, behave, voice_dir=None, pre=""):
        """behave: PowerShell body of {param($Exe,$A,$Env)} returning @{Exit=..;Output=..}.
        Returns (result dict, calls list)."""
        d = voice_dir or tempfile.mkdtemp()
        script = f"""
$VoiceDir = '{d}'
{pre}
$script:Calls = New-Object System.Collections.ArrayList
$script:Said  = New-Object System.Collections.ArrayList
$script:Behave = {{ param($Exe,$A,$EnvV) {behave} }}
$script:EbRun = {{ param($Exe,$ArgList,$EnvVars)
    $a = $ArgList -join ' '
    $e = @{{}}; foreach ($k in $EnvVars.Keys) {{ $e[$k] = $EnvVars[$k] }}
    [void]$script:Calls.Add(@{{ Exe = $Exe; Args = $a; Env = $e }})
    & $script:Behave $Exe $a $EnvVars }}
{block()}
$r = Install-EbVoice -Python 'python' -VoiceDir $VoiceDir -Say {{ param($m) [void]$script:Said.Add($m) }}
@{{ State = $r.State; Detail = $r.Detail; Log = @($r.Log); Calls = @($script:Calls); Said = @($script:Said) }} | ConvertTo-Json -Depth 6 -Compress
"""
        r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        out = json.loads(r.stdout)
        calls = out["Calls"] if isinstance(out["Calls"], list) else [out["Calls"]]
        return out, calls

    # Stub behaviour, in pieces so a test can swap one: the engine check, certifi, the download.
    IMPORT_OK = "if ($A -like '*import onnxruntime*') { [pscustomobject]@{Exit=0;Output=''} } "
    CERT_OK = "elseif ($A -like '*certifi*') { [pscustomobject]@{Exit=0;Output=\"%s`r`n\"} } " % BUNDLE
    DL_OK = ("elseif ($A -like '*piper.download_voices*') { Set-Content (Join-Path $VoiceDir 'en_US-kristin-medium.onnx') 'x'; "
             "[pscustomobject]@{Exit=0;Output='Downloaded'} } ")
    ELSE = "else { [pscustomobject]@{Exit=99;Output='unexpected'} }"
    OK = IMPORT_OK + CERT_OK + DL_OK + ELSE

    def test_already_installed_touches_nothing(self):
        d = tempfile.mkdtemp(); (Path(d) / "v.onnx").write_text("x")
        out, calls = self.run_ps(self.OK, d)
        self.assertEqual((out["State"], len(calls)), ("done", 0))

    def test_happy_path_downloads_with_the_certifi_bundle_and_installs_no_runtime(self):
        out, calls = self.run_ps(self.OK)
        self.assertEqual(out["State"], "done", out)
        self.assertFalse([c for c in calls if c["Exe"] == "winget"], "VC++ runtime must NOT be installed when onnxruntime already loads")
        dl = [c for c in calls if "piper.download_voices" in c["Args"]]
        self.assertEqual(len(dl), 1)
        self.assertEqual(dl[0]["Env"].get("SSL_CERT_FILE"), BUNDLE)
        self.assertIn("en_US-kristin-medium", dl[0]["Args"])

    def test_engine_that_will_not_load_gets_the_runtime_first_then_the_download(self):
        pre = "$script:Loads = 0"
        engine = ("if ($A -like '*import onnxruntime*') { if ($script:Loads -ge 1) { [pscustomobject]@{Exit=0;Output=''} } "
                  "else { $script:Loads++; [pscustomobject]@{Exit=1;Output='DLL load failed'} } } "
                  "elseif ($Exe -eq 'winget') { [pscustomobject]@{Exit=0;Output='ok'} } ")
        behave = engine + self.CERT_OK + self.DL_OK + self.ELSE
        out, calls = self.run_ps(behave, pre=pre)
        self.assertEqual(out["State"], "done", out)
        order = [("winget" if c["Exe"] == "winget" else "dl" if "download_voices" in c["Args"] else "other") for c in calls]
        self.assertLess(order.index("winget"), order.index("dl"))
        wg = [c for c in calls if c["Exe"] == "winget"][0]
        self.assertIn("Microsoft.VCRedist.2015+.x64", wg["Args"])
        self.assertTrue(any("choose Yes" in m for m in out["Said"]), "the user must be told Windows will ask")

    def test_status_lines_fit_the_one_line_label(self):
        # Found in the VM 2026-11-29: a 90-character status line was cut off mid-sentence
        # ("...Windows will ask") in the wizard's one-line, ~55-character status label.
        behave = ("if ($A -like '*import onnxruntime*') { if ($script:Loads -ge 1) { [pscustomobject]@{Exit=0;Output=''} } "
                  "else { $script:Loads++; [pscustomobject]@{Exit=1;Output='x'} } } "
                  "elseif ($Exe -eq 'winget') { [pscustomobject]@{Exit=0;Output='ok'} } ") + self.CERT_OK + self.DL_OK + self.ELSE
        out, _ = self.run_ps(behave, pre="$script:Loads = 0")
        self.assertTrue(out["Said"], "nothing was said")
        for m in (out["Said"] if isinstance(out["Said"], list) else [out["Said"]]):
            self.assertLessEqual(len(m), 55, m)

    def test_runtime_that_cannot_be_installed_warns_and_does_not_try_the_download(self):
        behave = ("if ($A -like '*import onnxruntime*') { [pscustomobject]@{Exit=1;Output='DLL load failed'} } "
                  "elseif ($Exe -eq 'winget') { [pscustomobject]@{Exit=1;Output='declined'} } else { [pscustomobject]@{Exit=0;Output=''} }")
        out, calls = self.run_ps(behave)
        self.assertEqual(out["State"], "warn")
        self.assertIn("text only", out["Detail"])
        self.assertIn("vc_redist.x64.exe", out["Detail"])
        self.assertFalse([c for c in calls if "download_voices" in c["Args"]])

    def test_failed_download_is_a_warning_not_a_pass(self):
        behave = self.OK.replace("Set-Content (Join-Path $VoiceDir 'en_US-kristin-medium.onnx') 'x'; [pscustomobject]@{Exit=0;Output='Downloaded'}",
                                 "[pscustomobject]@{Exit=1;Output='CERTIFICATE_VERIFY_FAILED'}")
        out, _ = self.run_ps(behave)
        self.assertEqual(out["State"], "warn"); self.assertIn("text only", out["Detail"])
        self.assertTrue(any("CERTIFICATE_VERIFY_FAILED" in l for l in out["Log"]), "the reason must reach the install log")

    def test_exit_zero_without_a_file_is_still_a_warning(self):
        behave = self.OK.replace("Set-Content (Join-Path $VoiceDir 'en_US-kristin-medium.onnx') 'x'; ", "")
        out, _ = self.run_ps(behave)
        self.assertEqual(out["State"], "warn")

    def test_no_certifi_still_tries_the_download_without_an_override(self):
        behave = self.IMPORT_OK + "elseif ($A -like '*certifi*') { [pscustomobject]@{Exit=1;Output='ModuleNotFoundError'} } " + self.DL_OK + self.ELSE
        out, calls = self.run_ps(behave)
        self.assertEqual(out["State"], "done", out)
        dl = [c for c in calls if "download_voices" in c["Args"]][0]
        self.assertNotIn("SSL_CERT_FILE", dl["Env"])


class CallSite(unittest.TestCase):
    def test_step_four_reports_a_voice_failure_instead_of_a_green_tick(self):
        self.assertIn("Install-EbVoice -Python $python", WIZ)
        self.assertNotIn("& $python -m piper.download_voices", WIZ, "the old swallowed-exit-code call must be gone")
        self.assertRegex(WIZ, r"elseif \(\$voiceWarn\) \{\s*Set-StepStatus 4 'warn' \$voiceWarn")
        # the green line only when nothing warned
        i = WIZ.index("'All packages and the voice installed.'")
        self.assertIn("else {", WIZ[i - 80:i])


if __name__ == "__main__":
    unittest.main()
