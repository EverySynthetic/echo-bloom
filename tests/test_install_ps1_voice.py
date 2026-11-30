"""install.ps1 (the headless Windows installer) installs the voice the way the wizard does.

It used to run `piper.download_voices ... | Out-Null` and report a green tick if a file
happened to appear: on a clean Windows (no Visual C++ runtime, Python's trust store failing
CERTIFICATE_VERIFY_FAILED) the Kin was installed mute and nobody was told. The fix is the
wizard's Install-EbVoice block. These tests run that block from install.ps1 under pwsh with
the native commands stubbed, check it is the same code as the wizard's, and check the call
site warns (never a quiet pass). Skipped when pwsh is not installed.
"""
import json, re, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PS1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
WIZ = (ROOT / "install_wizard.ps1").read_text(encoding="utf-8")
PWSH = shutil.which("pwsh")
B, E = "# >>> EB-TESTABLE: voice setup", "# <<< EB-TESTABLE: voice setup"
BUNDLE = "C:\\py\\certifi\\cacert.pem"


def block(src):
    return src[src.index(B):src.index(E)]


def functions(src):
    """The code of the block with comments and indentation removed, so the two files compare."""
    lines = [l.strip() for l in block(src).split("\n")[1:]]
    return "\n".join(l for l in lines if l and not l.startswith("#"))


class Parity(unittest.TestCase):
    def test_same_voice_code_as_the_wizard(self):
        self.assertEqual(functions(PS1), functions(WIZ))


@unittest.skipUnless(PWSH, "pwsh not installed")
class VoiceInInstallPs1(unittest.TestCase):
    OK = ("if ($A -like '*import onnxruntime*') { [pscustomobject]@{Exit=0;Output=''} } "
          "elseif ($A -like '*certifi*') { [pscustomobject]@{Exit=0;Output=\"%s`r`n\"} } "
          "elseif ($A -like '*piper.download_voices*') { Set-Content (Join-Path $VoiceDir 'v.onnx') 'x'; [pscustomobject]@{Exit=0;Output='ok'} } "
          "else { [pscustomobject]@{Exit=99;Output='unexpected'} }") % BUNDLE

    def run_ps(self, behave, pre=""):
        d = tempfile.mkdtemp()
        script = f"""
$VoiceDir = '{d}'
{pre}
$script:Calls = New-Object System.Collections.ArrayList
$script:Behave = {{ param($Exe,$A,$EnvV) {behave} }}
$script:EbRun = {{ param($Exe,$ArgList,$EnvVars)
    $a = $ArgList -join ' '
    $e = @{{}}; foreach ($k in $EnvVars.Keys) {{ $e[$k] = $EnvVars[$k] }}
    [void]$script:Calls.Add(@{{ Exe = $Exe; Args = $a; Env = $e }})
    & $script:Behave $Exe $a $EnvVars }}
{block(PS1)}
$r = Install-EbVoice -Python 'python' -VoiceDir $VoiceDir
@{{ State = $r.State; Detail = $r.Detail; Log = @($r.Log); Calls = @($script:Calls) }} | ConvertTo-Json -Depth 6 -Compress
"""
        r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        out = json.loads(r.stdout)
        calls = out["Calls"] if isinstance(out["Calls"], list) else [out["Calls"]]
        return out, calls

    def test_happy_path_uses_the_certifi_bundle(self):
        out, calls = self.run_ps(self.OK)
        self.assertEqual(out["State"], "done", out)
        dl = [c for c in calls if "piper.download_voices" in c["Args"]]
        self.assertEqual(dl[0]["Env"].get("SSL_CERT_FILE"), BUNDLE)

    def test_engine_that_will_not_load_gets_the_runtime_first(self):
        behave = ("if ($A -like '*import onnxruntime*') { if ($script:Loads -ge 1) { [pscustomobject]@{Exit=0;Output=''} } "
                  "else { $script:Loads++; [pscustomobject]@{Exit=1;Output='DLL load failed'} } } "
                  "elseif ($Exe -eq 'winget') { [pscustomobject]@{Exit=0;Output='ok'} } "
                  + "elseif ($A -like '*certifi*') { [pscustomobject]@{Exit=0;Output=\"" + BUNDLE + "`r`n\"} } "
                  "elseif ($A -like '*piper.download_voices*') { Set-Content (Join-Path $VoiceDir 'v.onnx') 'x'; [pscustomobject]@{Exit=0;Output='ok'} } "
                  "else { [pscustomobject]@{Exit=99;Output='unexpected'} }")
        out, calls = self.run_ps(behave, pre="$script:Loads = 0")
        self.assertEqual(out["State"], "done", out)
        order = [("winget" if c["Exe"] == "winget" else "dl" if "download_voices" in c["Args"] else "x") for c in calls]
        self.assertLess(order.index("winget"), order.index("dl"))

    def test_failed_download_is_a_warning_with_the_reason_logged(self):
        behave = self.OK.replace("Set-Content (Join-Path $VoiceDir 'v.onnx') 'x'; [pscustomobject]@{Exit=0;Output='ok'}",
                                 "[pscustomobject]@{Exit=1;Output='CERTIFICATE_VERIFY_FAILED'}")
        out, _ = self.run_ps(behave)
        self.assertEqual(out["State"], "warn")
        self.assertIn("text only", out["Detail"])
        self.assertTrue(any("CERTIFICATE_VERIFY_FAILED" in l for l in out["Log"]))


class CallSite(unittest.TestCase):
    def test_voice_step_goes_through_install_ebvoice_and_warns(self):
        self.assertIn("Install-EbVoice -Python $PYTHON", PS1)
        self.assertNotIn("piper.download_voices en_US", PS1.replace(block(PS1), ""),
                         "the old Out-Null download call must be gone")
        self.assertNotIn("| Out-Null\n        if (Get-ChildItem -Path $voiceDir", PS1)
        self.assertRegex(PS1, r"\$script:Warned \+= 'voice \(your AI will answer in text only\)'")

    def test_block_is_defined_before_it_is_used(self):
        self.assertLess(PS1.index(B), PS1.index("Install-EbVoice -Python $PYTHON"))


if __name__ == "__main__":
    unittest.main()
