#Requires -Version 5.1
# Echo Bloom — Windows Installer
# everysynthetic.org
#
# Run from CMD:
#   powershell -ExecutionPolicy Bypass -Command "iwr -useb https://everysynthetic.org/install.ps1 | iex"

$ErrorActionPreference = 'Stop'
$ProgressPreference    = 'SilentlyContinue'

# Older Win10 builds negotiate TLS 1.0 by default, which fails against
# github.com and python.org.
try {
    [Net.ServicePointManager]::SecurityProtocol = `
        [Net.ServicePointManager]::SecurityProtocol -bor 3072
} catch {}

$INSTALL_DIR  = "$env:LOCALAPPDATA\EchoBloom"
$APP_DIR      = "$INSTALL_DIR\app"
$CONFIG_DIR   = "$env:USERPROFILE\.config\kin_app"
$SCRIPTS_DIR  = "$env:USERPROFILE\.local\share\echo_bloom\scripts"
$SHORTCUT_DIR = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs"
$LAUNCHER     = "$INSTALL_DIR\start_echo_bloom.bat"
$LOG_FILE     = "$INSTALL_DIR\install.log"


# Product-line guard (KinLife refuse). Prefer shared file beside this script.
$_pl = $null
if ($PSScriptRoot) { $_pl = Join-Path $PSScriptRoot 'product_line_guard.ps1' }
if ($_pl -and (Test-Path -LiteralPath $_pl)) {
    . $_pl
} else {
    function Get-EchoBloomDataDir {
        if ($env:ECHO_BLOOM_DATA_DIR -and $env:ECHO_BLOOM_DATA_DIR.Trim()) { return $env:ECHO_BLOOM_DATA_DIR.Trim() }
        return (Join-Path $env:USERPROFILE '.local\share\echo_bloom')
    }
    function Get-ProductLine {
        param([string]$DataDir)
        if (-not $DataDir) { return '' }
        $f = Join-Path $DataDir 'PRODUCT_LINE'
        if (-not (Test-Path -LiteralPath $f)) { return '' }
        foreach ($line in (Get-Content -LiteralPath $f -ErrorAction SilentlyContinue)) {
            $t = ([string]$line).Trim()
            if (-not $t -or $t.StartsWith('#')) { continue }
            return (($t -split '\s+')[0].ToLowerInvariant())
        }
        return ''
    }
    function Test-HouseFingerprint {
        param([string]$DataDir)
        if (-not $DataDir) { return $false }
        $km = Join-Path $DataDir 'scripts\kin_memory.py'
        if (-not (Test-Path -LiteralPath $km)) { return $false }
        $text = Get-Content -LiteralPath $km -Raw -ErrorAction SilentlyContinue
        if (-not $text) { return $false }
        return [bool]($text -match 'def get_ambush')
    }
    function Assert-NotKinLifeInstall {
        param([string]$DataDir)
        if ((Get-ProductLine -DataDir $DataDir) -eq 'kinlife') {
            Write-Host ''
            Write-Host "  This is a KinLife install. Echo Bloom's installer will not touch it." -ForegroundColor Red
            Write-Host "  (PRODUCT_LINE=kinlife in $DataDir)" -ForegroundColor DarkGray
            Write-Host ''
            exit 1
        }
        if (Test-HouseFingerprint -DataDir $DataDir) {
            Write-Host ''
            Write-Host "  This is a KinLife install. Echo Bloom's installer will not touch it." -ForegroundColor Red
            Write-Host "  (house fingerprint: scripts/kin_memory.py defines get_ambush in $DataDir)" -ForegroundColor DarkGray
            Write-Host ''
            exit 1
        }
    }
    function Assert-NotKinLifeUninstall {
        param([string]$DataDir)
        if ($env:KINLIFE_UNINSTALL -eq '1') { return }
        if ((Get-ProductLine -DataDir $DataDir) -eq 'kinlife') {
            Write-Host ''
            Write-Host "  This is a KinLife install. Echo Bloom's uninstaller will not touch it." -ForegroundColor Red
            Write-Host "  (PRODUCT_LINE=kinlife in $DataDir)" -ForegroundColor DarkGray
            Write-Host ''
            exit 1
        }
        if (Test-HouseFingerprint -DataDir $DataDir) {
            Write-Host ''
            Write-Host "  This is a KinLife install. Echo Bloom's uninstaller will not touch it." -ForegroundColor Red
            Write-Host "  (house fingerprint: scripts/kin_memory.py defines get_ambush in $DataDir)" -ForegroundColor DarkGray
            Write-Host ''
            exit 1
        }
    }
    function Write-ProductLine {
        param([string]$DataDir, [string]$Line)
        if (-not $DataDir -or -not $Line) { return }
        if (-not (Test-Path -LiteralPath $DataDir)) { New-Item -ItemType Directory -Path $DataDir -Force | Out-Null }
        Set-Content -LiteralPath (Join-Path $DataDir 'PRODUCT_LINE') -Value $Line -Encoding ascii
    }
}

Assert-NotKinLifeInstall -DataDir (Get-EchoBloomDataDir)

# ── Transparency dialog ───────────────────────────────────────────────────────

Add-Type -AssemblyName System.Windows.Forms

$preview = @"
ECHO BLOOM — What This Installer Will Do
everysynthetic.org

The following will be checked and installed if missing:

  Python 3.11+    required to run the app
  Ollama          runs local AI models on your machine
  ffmpeg          required for voice features

  Python packages (via pip):
    fastapi          web framework
    uvicorn          app server
    aiohttp          async HTTP
    jinja2           templating
    python-multipart file uploads
    bcrypt           password hashing
    cryptography     license verification
    faster-whisper   speech-to-text
    psutil           process control (start/stop background work)

  Echo Bloom app files
    Installed to:  $INSTALL_DIR
    Config at:     $CONFIG_DIR
    Start Menu:    Echo Bloom shortcut

No administrator rights required.
Nothing is installed system-wide.
A log is written to:  $LOG_FILE

Press OK to begin, or Cancel to exit.
"@

$choice = [System.Windows.Forms.MessageBox]::Show(
    $preview,
    'Echo Bloom — Installation Preview',
    [System.Windows.Forms.MessageBoxButtons]::OKCancel,
    [System.Windows.Forms.MessageBoxIcon]::Information
)

if ($choice -ne 'OK') {
    Write-Host "`n  Nothing was installed. Goodbye." -ForegroundColor Yellow
    exit 0
}

# ── Helpers ───────────────────────────────────────────────────────────────────

# Blocking = the success banner must not print. Warned = installed, with gaps.
$script:Blocking = @()
$script:Warned   = @()

function Write-Step {
    param([string]$Msg, [string]$Color = 'Cyan')
    $ts = Get-Date -Format 'HH:mm:ss'
    Write-Host "  [$ts] $Msg" -ForegroundColor $Color
    Add-Content -Path $LOG_FILE -Value "[$ts] $Msg" -ErrorAction SilentlyContinue
}

function Test-Cmd {
    param([string]$Name)
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Refresh-Path {
    $env:PATH = [System.Environment]::GetEnvironmentVariable('PATH','Machine') + ';' +
                [System.Environment]::GetEnvironmentVariable('PATH','User')
}

# Native command, no pipeline: in 5.1, `| Out-Null` can leave LASTEXITCODE
# reflecting Out-Null instead of the thing we ran. Capture output, read the
# native code, write it to the log.
function Invoke-Native {
    param($File, [string[]]$ArgList, [string]$LogName)
    $out = & $File @ArgList 2>&1
    $code = $LASTEXITCODE
    if ($null -eq $code) { $code = 0 }
    try {
        $text = ($out | Out-String).Trim()
        if ($text) { Add-Content -Path $LOG_FILE -Value "[$LogName exit=$code] $text" -ErrorAction SilentlyContinue }
        else       { Add-Content -Path $LOG_FILE -Value "[$LogName exit=$code]" -ErrorAction SilentlyContinue }
    } catch {}
    return $code
}

function Install-Winget {
    param([string]$Id, [string]$Label)
    Write-Step "Installing $Label via winget..."
    $code = Invoke-Native 'winget' @(
        'install','--id',$Id,'--silent',
        '--accept-package-agreements','--accept-source-agreements'
    ) "winget $Id"
    Refresh-Path
    return $code
}

function Get-File {
    param([string]$Url, [string]$Dest, [string]$Label = '')
    if ($Label) { Write-Step "Downloading $Label..." }
    Invoke-WebRequest -Uri $Url -OutFile $Dest -UseBasicParsing
}

# ── Setup ─────────────────────────────────────────────────────────────────────

Clear-Host
Write-Host ""
Write-Host "  ECHO BLOOM INSTALLER" -ForegroundColor Cyan
Write-Host "  everysynthetic.org" -ForegroundColor DarkGray
Write-Host ""

foreach ($d in @($INSTALL_DIR, $APP_DIR, $CONFIG_DIR, $SCRIPTS_DIR)) {
    if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }
}
New-Item -Path $LOG_FILE -ItemType File -Force | Out-Null
Write-Step "Directories ready" 'Green'

# ── Python ────────────────────────────────────────────────────────────────────

$PYTHON = $null
foreach ($cmd in @('python', 'python3', 'py')) {
    try {
        $v = & $cmd --version 2>&1
        if ($v -match '3\.(1[0-9]|[2-9]\d)') { $PYTHON = $cmd; break }
    } catch {}
}

if (-not $PYTHON) {
    if (Test-Cmd 'winget') {
        Install-Winget 'Python.Python.3.11' 'Python 3.11'
        Write-Step "Waiting for Python to settle..." 'DarkGray'
        Start-Sleep -Seconds 5
        Refresh-Path
    } else {
        Write-Step "winget not found — downloading Python 3.11 directly..." 'Yellow'
        $tmp = "$env:TEMP\python_setup.exe"
        Get-File 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe' $tmp 'Python 3.11'
        Start-Process -FilePath $tmp -ArgumentList '/quiet','InstallAllUsers=0','PrependPath=1' -Wait
        Start-Sleep -Seconds 5
        Refresh-Path
    }
    # Re-detect after install — winget may have registered a different command name
    $PYTHON = $null
    foreach ($cmd in @('python', 'python3', 'py')) {
        try {
            $v = & $cmd --version 2>&1
            if ($v -match '3\.(1[0-9]|[2-9]\d)') { $PYTHON = $cmd; break }
        } catch {}
    }
}

if (-not $PYTHON) {
    throw "Python 3.10+ was not found after install. Install it from python.org and re-run."
}
$pyVer = & $PYTHON --version 2>&1
if ("$pyVer" -notmatch '3\.(1[0-9]|[2-9]\d)') {
    throw "Need Python 3.10+. Found: $pyVer"
}
Write-Step "Python: OK  ($pyVer)" 'Green'

# ── Ollama ────────────────────────────────────────────────────────────────────

if (-not (Test-Cmd 'ollama')) {
    if (Test-Cmd 'winget') {
        Install-Winget 'Ollama.Ollama' 'Ollama'
        Write-Step "Waiting for Ollama to settle..." 'DarkGray'
        Start-Sleep -Seconds 5
        Refresh-Path
    } else {
        Write-Step "Downloading Ollama installer..." 'Yellow'
        $tmp = "$env:TEMP\OllamaSetup.exe"
        Get-File 'https://ollama.com/download/OllamaSetup.exe' $tmp 'Ollama'
        Start-Process -FilePath $tmp -ArgumentList '/SILENT' -Wait
        Start-Sleep -Seconds 5
        Refresh-Path
    }
}

# Give Ollama's background service a moment to start after a fresh install
if (-not (Test-Cmd 'ollama')) {
    Write-Step "Ollama not yet on PATH — waiting a bit more..." 'Yellow'
    Start-Sleep -Seconds 8
    Refresh-Path
}

if (Test-Cmd 'ollama') {
    Write-Step "Ollama: OK" 'Green'
} else {
    Write-Step "Ollama: NOT FOUND — the app will not run models until you install it from ollama.com" 'Yellow'
    $script:Blocking += 'Ollama'
}

# ── ffmpeg ────────────────────────────────────────────────────────────────────

if (-not (Test-Cmd 'ffmpeg')) {
    if (Test-Cmd 'winget') {
        Install-Winget 'Gyan.FFmpeg' 'ffmpeg'
        Start-Sleep -Seconds 3
        Refresh-Path
    }
}
if (Test-Cmd 'ffmpeg') {
    Write-Step "ffmpeg: OK" 'Green'
} else {
    Write-Step "ffmpeg not found — voice features may be limited" 'Yellow'
    $script:Warned += 'ffmpeg'
}

# ── Download Echo Bloom ───────────────────────────────────────────────────────

Write-Step "Downloading Echo Bloom..."
$zipPath = "$INSTALL_DIR\echo-bloom.zip"
Get-File 'https://github.com/EverySynthetic/echo-bloom/archive/refs/heads/main.zip' $zipPath

Write-Step "Extracting..."
if (Test-Path "$INSTALL_DIR\echo-bloom-main") {
    Remove-Item "$INSTALL_DIR\echo-bloom-main" -Recurse -Force
}
if (Test-Path $APP_DIR) {
    # An earlier install's uvicorn (or the scheduled task's wscript/cmd
    # wrapper around it) can still hold $APP_DIR as its working directory,
    # which blocks Remove-Item outright — with $ErrorActionPreference =
    # 'Stop' that used to crash the whole script here with a raw error.
    # Stop the old process first, then actually confirm it's gone instead
    # of assuming one Remove-Item call was enough.
    try { Stop-ScheduledTask -TaskName 'EchoBloom' -ErrorAction SilentlyContinue } catch {}
    # Not just uvicorn: the app spawns the lifecycle scripts (wander,
    # roundtable, vault_server) as children that inherit $APP_DIR as their
    # working directory, so they hold it locked too. '*echo_bloom*' catches
    # them via their ~\.local\share\echo_bloom\scripts path, and does not
    # match this installer (EchoBloom-Install has no underscore).
    try {
        Get-CimInstance Win32_Process -Filter "Name like '%python%' or Name like '%wscript%' or Name like '%cmd%'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and ($_.CommandLine -like '*main:app*' -or $_.CommandLine -like '*launch_server.vbs*' -or $_.CommandLine -like '*echo_bloom*') } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    } catch {}
    $clearRetries = 0
    while ((Test-Path $APP_DIR) -and $clearRetries -lt 6) {
        Start-Sleep -Milliseconds 500
        try { Remove-Item $APP_DIR -Recurse -Force -ErrorAction Stop } catch {}
        $clearRetries++
    }
    if (Test-Path $APP_DIR) {
        throw "Could not remove the old app folder at $APP_DIR - an earlier Echo Bloom process may still be running. Restart your computer and run this installer again."
    }
}
Expand-Archive -Path $zipPath -DestinationPath $INSTALL_DIR -Force
Rename-Item "$INSTALL_DIR\echo-bloom-main" $APP_DIR
Remove-Item $zipPath -Force

# $SCRIPTS_DIR was created empty and never populated, so the vault, bedtime,
# wander and roundtable had nothing to run on Windows. Mirrors deploy_scripts()
# in install.sh.
#
# Copy-Item scripts\* is not enough: kin_presence.py and license.py live at
# the repo root beside main.py. Unix install.sh/deploy.sh copy them; Windows
# did not. 1.2.4's licence gate is `import license` in the scripts dir — miss
# the file, `_lic` is None, the gate fails open, an expired trial keeps the
# GPU. Live on the A15 the morning the release that was supposed to stop it
# shipped. Same for kin_presence (roundtable cannot start).
if (Test-Path "$APP_DIR\scripts") {
    try {
        if (-not (Test-Path $SCRIPTS_DIR)) {
            New-Item -ItemType Directory -Path $SCRIPTS_DIR -Force | Out-Null
        }
        Copy-Item "$APP_DIR\scripts\*" $SCRIPTS_DIR -Recurse -Force
        foreach ($shared in @('kin_presence.py', 'license.py')) {
            $src = Join-Path $APP_DIR $shared
            if (Test-Path $src) {
                Copy-Item $src $SCRIPTS_DIR -Force
            }
        }
        Write-Step "Lifecycle scripts: copied" 'DarkGray'
    } catch {
        Write-Step "Lifecycle scripts: $($_.Exception.Message)" 'Yellow'
        $script:Blocking += 'lifecycle scripts copy'
    }
}
Write-Step "Echo Bloom: ready" 'Green'

# ── pip packages ─────────────────────────────────────────────────────────────

Write-Step "Installing Python packages (this may take a minute)..."
$packages = @(
    'fastapi>=0.141,<0.142',
    'uvicorn[standard]',
    'aiohttp',
    'jinja2',
    'python-multipart',
    'bcrypt',
    'cryptography',
    # Before faster-whisper: its newest (1.2.1) fails on every recording with PyAV 19.
    'av>=11,<19',
    'faster-whisper',
    'piper-tts',
    'qdrant-client',
    'psutil',
    # Every lifecycle script imports requests. It was in requirements.txt and
    # neither Windows list — the roundtable died on its import line, so no
    # Windows Kin ever wandered. Same disease that made piper mute.
    'requests'
)

$pipFailed = @()
foreach ($pkg in $packages) {
    Write-Step "  $pkg" 'DarkGray'
    # Do not pipe to Out-Null: LASTEXITCODE must be pip's, not the pipeline's.
    $code = Invoke-Native $PYTHON @('-m','pip','install',$pkg,'--disable-pip-version-check') "pip $pkg"
    if ($code -ne 0) { $pipFailed += $pkg }
}

if ($pipFailed.Count -gt 0) {
    Write-Step "Python packages: FAILED ($($pipFailed -join ', '))" 'Yellow'
    $script:Blocking += "pip ($($pipFailed -join ', '))"
} else {
    Write-Step "Python packages: installed" 'Green'
}

# After pip: requests is what roundtable imports at top level. Running this
# before pip would fail the check for a reason that is about to be fixed.
$verifier = Join-Path $APP_DIR 'verify_deploy.py'
if ((Test-Path $verifier) -and (Test-Path $SCRIPTS_DIR)) {
    Write-Step "Verifying lifecycle scripts can start..."
    $code = Invoke-Native $PYTHON @($verifier, $SCRIPTS_DIR) 'verify_deploy'
    if ($code -ne 0) {
        Write-Step "Lifecycle scripts were copied but cannot start — see $LOG_FILE" 'Yellow'
        $script:Blocking += 'lifecycle scripts (imports)'
    } else {
        Write-Step "Lifecycle scripts: deployed" 'Green'
        Write-ProductLine -DataDir (Get-EchoBloomDataDir) -Line echo
    }
} elseif (Test-Path $SCRIPTS_DIR) {
    Write-Step "Lifecycle scripts copied (not verified — verify_deploy.py missing)" 'Yellow'
    $script:Warned += 'lifecycle scripts unverified'
}

# >>> EB-TESTABLE: voice setup (tests/test_install_ps1_voice.py runs this block under pwsh with a stub runner;
# the three functions must stay identical to install_wizard.ps1 -- a test checks it)
# Clean Win11 test, 2026-11-29: the voice download exited 1 and step 4
# still showed a green tick, so the Kin installed mute and nobody was
# told. Two separate causes, both reproduced and fixed by hand in the VM:
#   1. piper (and faster-whisper) import onnxruntime, which needs the
#      Microsoft Visual C++ runtime. A clean Windows does not have it.
#      "DLL load failed ... module could not be found".
#   2. After that, piper.download_voices failed with CERTIFICATE_VERIFY_FAILED
#      (Python's urllib on a clean Windows trust store; pip is fine because
#      it bundles certifi). Pointing SSL_CERT_FILE at certifi's bundle for
#      that one call fixed it.
# Anything native goes through Invoke-EbNative so a test can stand in for it.
function Invoke-EbNative {
    param([string]$Exe, [string[]]$ArgList = @(), [hashtable]$EnvVars = @{})
    if ($script:EbRun) { return (& $script:EbRun $Exe $ArgList $EnvVars) }
    $saved = @{}
    foreach ($k in $EnvVars.Keys) {
        $saved[$k] = [Environment]::GetEnvironmentVariable($k, 'Process')
        [Environment]::SetEnvironmentVariable($k, $EnvVars[$k], 'Process')
    }
    $eap = $ErrorActionPreference
    try {
        # Windows PowerShell 5.1 turns a native command's stderr into a
        # terminating error under 'Stop'; the exit code is what we want.
        $ErrorActionPreference = 'Continue'
        $out = & $Exe @ArgList 2>&1
        return [pscustomobject]@{ Exit = $LASTEXITCODE; Output = ($out | Out-String) }
    } catch {
        return [pscustomobject]@{ Exit = 1; Output = $_.Exception.Message }
    } finally {
        $ErrorActionPreference = $eap
        foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k], 'Process') }
    }
}

function Test-EbVoiceFile {
    param([string]$VoiceDir)
    [bool](Get-ChildItem -Path $VoiceDir -Filter *.onnx -ErrorAction SilentlyContinue)
}

function Install-EbVoice {
    param([string]$Python, [string]$VoiceDir, [scriptblock]$Say = { param($m) })
    $log = New-Object System.Collections.ArrayList
    $textOnly = 'Your AI will answer in text only until a voice is installed.'
    if (-not (Test-Path $VoiceDir)) { New-Item -ItemType Directory -Path $VoiceDir -Force | Out-Null }
    if (Test-EbVoiceFile $VoiceDir) {
        return [pscustomobject]@{ State = 'done'; Detail = 'Voice already installed.'; Log = @('voice: already present') }
    }

    # 1. Can the voice engine load at all?
    $imp = Invoke-EbNative $Python @('-c', 'import onnxruntime')
    if ($imp.Exit -ne 0) {
        [void]$log.Add("voice: onnxruntime import failed (exit $($imp.Exit)): $(([string]$imp.Output).Trim())")
        & $Say 'Voice needs a Microsoft component: choose Yes.'
        $wg = Invoke-EbNative 'winget' @('install', '--id', 'Microsoft.VCRedist.2015+.x64', '-e', '--silent',
                                          '--accept-package-agreements', '--accept-source-agreements')
        [void]$log.Add("voice: winget VCRedist exit=$($wg.Exit)")
        # winget's exit code is not trusted either way (already-installed
        # and declined both come back non-zero); ask the engine again.
        $imp = Invoke-EbNative $Python @('-c', 'import onnxruntime')
        if ($imp.Exit -ne 0) {
            [void]$log.Add('voice: onnxruntime still does not load after the VC++ runtime step')
            return [pscustomobject]@{ State = 'warn'; Log = $log
                Detail = "Voice could not be set up: Windows is missing the Microsoft Visual C++ runtime. $textOnly To add it, install it from https://aka.ms/vs/17/release/vc_redist.x64.exe and run this installer again." }
        }
    }

    # 2. Download the voice, with a certificate bundle Python can trust.
    $envVars = @{}
    $cert = Invoke-EbNative $Python @('-c', 'import certifi; print(certifi.where())')
    $bundle = ([string]$cert.Output -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 1)
    if ($cert.Exit -eq 0 -and $bundle) { $envVars['SSL_CERT_FILE'] = $bundle.Trim() }
    else { [void]$log.Add('voice: certifi bundle not found; downloading with the system certificates') }

    & $Say 'Downloading a voice (about 60MB)...'
    $dl = Invoke-EbNative $Python @('-m', 'piper.download_voices', 'en_US-kristin-medium', '--data-dir', $VoiceDir) $envVars
    [void]$log.Add("voice: download exit=$($dl.Exit)")
    if ($dl.Exit -ne 0 -or -not (Test-EbVoiceFile $VoiceDir)) {
        [void]$log.Add("voice: download output: $(([string]$dl.Output).Trim())")
        return [pscustomobject]@{ State = 'warn'; Log = $log
            Detail = "The voice download did not finish. $textOnly Run this installer again when you are online." }
    }
    return [pscustomobject]@{ State = 'done'; Detail = 'Voice installed.'; Log = $log }
}
# <<< EB-TESTABLE: voice setup

# ── Voice model ───────────────────────────────────────────────────────────────
# piper has no voice of its own; without a model file speech output is silent.
# Same steps as the Windows wizard: engine check (Visual C++ runtime), certifi
# bundle for the download, and a warning -- never a quiet pass -- on failure.
$voice = Install-EbVoice -Python $PYTHON -VoiceDir "$env:USERPROFILE\piper" -Say { param($m) Write-Step $m }
foreach ($l in $voice.Log) { Add-Content -Path $LOG_FILE -Value "[voice] $l" -ErrorAction SilentlyContinue }
if ($voice.State -eq 'done') {
    Write-Step "Voice: $($voice.Detail)" 'Green'
} else {
    Write-Step "Voice: $($voice.Detail)" 'Yellow'
    $script:Warned += 'voice (your AI will answer in text only)'
}

# ── Default config ────────────────────────────────────────────────────────────

$configFile = "$CONFIG_DIR\kin_config.json"
if (-not (Test-Path $configFile)) {
    @{
        nodes     = @(@{ name = 'Local'; ip = 'localhost'; ollama_port = 11434; role = 'primary' })
        kin       = @()
        owner     = @{}
        vault_url = 'http://localhost:8765'
    # -Encoding UTF8 writes a BOM on PowerShell 5.1, and Python reads this
    # file with plain read_text() → JSONDecodeError → "kin_config.json
    # unreadable" on first boot. Same family as the .bat BOM bug.
    } | ConvertTo-Json -Depth 5 | ForEach-Object {
        [System.IO.File]::WriteAllText($configFile, $_, (New-Object System.Text.UTF8Encoding($false)))
    }
    # First install: every extra off, as the wizard and the Linux installer do. Without this block a missing switch
    # reads as ON, and the AI would read through the home folder and look things up on the web without being asked.
    $null = Invoke-EbNative $Python @("$APP_DIR\scripts\extras.py", 'fresh', $configFile)
    if ((Get-Content $configFile -Raw | ConvertFrom-Json).extras) {
        Write-Step "Config: created, all extras off" 'Green'
    } else {
        Remove-Item $configFile -Force
        throw 'Could not write the settings with every extra off, so the install stopped here. Run it again.'
    }
} else {
    Write-Step "Config: exists, leaving it alone" 'DarkGray'
}

# ── Icon ──────────────────────────────────────────────────────────────────────

$ICON_PNG = "$APP_DIR\static\icons\icon-512.png"
$ICON_ICO = "$INSTALL_DIR\echo-bloom.ico"
try {
    Add-Type -AssemblyName System.Drawing
    $bmp  = [System.Drawing.Bitmap]::new($ICON_PNG)
    $hico = $bmp.GetHicon()
    $ico  = [System.Drawing.Icon]::FromHandle($hico)
    $fs   = [System.IO.FileStream]::new($ICON_ICO, [System.IO.FileMode]::Create)
    $ico.Save($fs)
    $fs.Close()
    $bmp.Dispose()
    Write-Step "Icon: converted" 'Green'
} catch {
    Write-Step "Icon conversion skipped: $_" 'Yellow'
    $ICON_ICO = ""
}

# ── Launcher (manual / fallback — opens a visible window with uvicorn output) ─

$bat = @"
@echo off
chcp 65001 >nul
set PYTHONUTF8=1
title Echo Bloom
cd /d "$APP_DIR"
echo Starting Echo Bloom on http://localhost:8090 ...
$PYTHON -m uvicorn main:app --host 127.0.0.1 --port 8090
pause
"@
[System.IO.File]::WriteAllText($LAUNCHER, $bat, (New-Object System.Text.UTF8Encoding($false)))
Write-Step "Launcher: $LAUNCHER" 'Green'

# ── Browser opener (what the icon runs — shows a progress window while waiting) ─

$OPENER = "$INSTALL_DIR\open_echo_bloom.ps1"
$bundledOpener = "$APP_DIR\open_echo_bloom.ps1"
if (Test-Path $bundledOpener) {
    Copy-Item $bundledOpener $OPENER -Force
    Write-Step "Browser opener: $OPENER" 'Green'
} else {
    Write-Step "Downloading browser opener..."
    try {
        Get-File 'https://raw.githubusercontent.com/EverySynthetic/echo-bloom/main/open_echo_bloom.ps1' $OPENER
        Write-Step "Browser opener: $OPENER" 'Green'
    } catch {
        Write-Step "Browser opener: missing — Start Menu shortcut may not open the app" 'Yellow'
        $script:Warned += 'browser opener'
    }
}

# ── Scheduled task (auto-start at login, survives window close) ───────────────

try {
    # Running python.exe directly from an interactive-logon task opens a
    # console window that sits on the desktop for as long as the server
    # lives — and closing that window kills the server. wscript runs it
    # hidden; output goes to logs\server.log instead of a console nobody
    # should have to see. PYTHONUTF8 because redirected stdout on Windows
    # is cp1252 and the scripts print box-drawing characters and thoughts.
    $logDir = "$env:USERPROFILE\.local\share\echo_bloom\logs"
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $VBS = "$INSTALL_DIR\launch_server.vbs"
    $vbsBody = "Set sh = CreateObject(""WScript.Shell"")`r`n" +
               "sh.CurrentDirectory = ""$APP_DIR""`r`n" +
               "rc = sh.Run(""cmd /c set PYTHONUTF8=1&& """"$PYTHON"""" -m uvicorn main:app --host 127.0.0.1 --port 8090 >> """"$logDir\server.log"""" 2>&1"", 0, True)`r`n" +
               "WScript.Quit rc`r`n"
    [System.IO.File]::WriteAllText($VBS, $vbsBody, (New-Object System.Text.UTF8Encoding($false)))
    $action    = New-ScheduledTaskAction -Execute 'wscript.exe' `
                   -Argument "//B `"$VBS`"" `
                   -WorkingDirectory $APP_DIR
    $trigger   = New-ScheduledTaskTrigger -AtLogon
    $settings  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries `
                   -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0 `
                   -RestartInterval (New-TimeSpan -Minutes 2) -RestartCount 5
    # Limited, not Highest: Highest requires an elevated shell to register.
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME `
                   -LogonType Interactive -RunLevel Limited
    Unregister-ScheduledTask -TaskName 'EchoBloom' -Confirm:$false -ErrorAction SilentlyContinue

    # Register-ScheduledTask's CIM errors (e.g. Access Denied on accounts
    # where the Task Scheduler provider itself refuses non-elevated writes)
    # are non-terminating, so this try/catch alone does not see them - the
    # call "succeeds", the task never lands, and every future login starts
    # nothing while this step still claims victory. Verify the task is
    # really there instead of trusting the call.
    try {
        Register-ScheduledTask -TaskName 'EchoBloom' -Action $action -Trigger $trigger `
                               -Settings $settings -Principal $principal -ErrorAction Stop | Out-Null
    } catch {
        Write-Step "Register-ScheduledTask threw: $_" 'Yellow'
    }
    $taskRegistered = [bool](Get-ScheduledTask -TaskName 'EchoBloom' -ErrorAction SilentlyContinue)

    if ($taskRegistered) {
        Write-Step "Scheduled task: registered (auto-starts at login)" 'Green'
    } else {
        Write-Step "Scheduled task: blocked on this account - using a Startup-folder launch instead" 'Yellow'
        try {
            $startupDir = [Environment]::GetFolderPath('Startup')
            $wshStartup = New-Object -ComObject WScript.Shell
            $startupLnk = $wshStartup.CreateShortcut((Join-Path $startupDir 'Echo Bloom Server.lnk'))
            $startupLnk.TargetPath       = 'wscript.exe'
            $startupLnk.Arguments        = "//B `"$VBS`""
            $startupLnk.WorkingDirectory = $APP_DIR
            $startupLnk.Description      = 'Echo Bloom - starts the local server at logon'
            $startupLnk.Save()
            Write-Step "Startup-folder launch: created" 'Green'
        } catch {
            Write-Step "Startup-folder fallback failed: $_" 'Yellow'
        }
    }
} catch {
    Write-Step "Scheduled task skipped: $_" 'Yellow'
    $taskRegistered = $false
}

# ── Start Menu shortcut (runs hidden opener, no CMD window) ──────────────────

try {
    $wsh = New-Object -ComObject WScript.Shell
    $lnk = $wsh.CreateShortcut("$SHORTCUT_DIR\Echo Bloom.lnk")
    $lnk.TargetPath       = 'powershell.exe'
    $lnk.Arguments        = "-WindowStyle Hidden -ExecutionPolicy Bypass -File `"$OPENER`""
    $lnk.WorkingDirectory = $INSTALL_DIR
    $lnk.Description      = 'Echo Bloom — Local AI Lifecycle Manager'
    if ($ICON_ICO -and (Test-Path $ICON_ICO)) { $lnk.IconLocation = "$ICON_ICO, 0" }
    $lnk.Save()
    Write-Step "Start Menu shortcut: created" 'Green'
} catch {
    Write-Step "Shortcut skipped: $_" 'Yellow'
}

# ── Uninstall shortcut + Apps & Features entry ────────────────────────────────
# Two doors in, so neither has to be found: a Start Menu shortcut next to the
# app's own, and a proper Settings > Apps entry, since that is the first place
# most people look to remove something.

try {
    $UNINSTALL_SCRIPT = "$APP_DIR\uninstall.ps1"
    $ulnk = $wsh.CreateShortcut("$SHORTCUT_DIR\Uninstall Echo Bloom.lnk")
    $ulnk.TargetPath       = 'powershell.exe'
    $ulnk.Arguments        = "-ExecutionPolicy Bypass -File `"$UNINSTALL_SCRIPT`" -Yes"
    $ulnk.WorkingDirectory = $APP_DIR
    $ulnk.Description      = 'Remove Echo Bloom'
    if ($ICON_ICO -and (Test-Path $ICON_ICO)) { $ulnk.IconLocation = "$ICON_ICO, 0" }
    $ulnk.Save()

    $uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\EchoBloom'
    New-Item -Path $uninstallKey -Force | Out-Null
    Set-ItemProperty -Path $uninstallKey -Name 'DisplayName'     -Value 'Echo Bloom'
    Set-ItemProperty -Path $uninstallKey -Name 'UninstallString' -Value "powershell.exe -ExecutionPolicy Bypass -File `"$UNINSTALL_SCRIPT`" -Yes"
    Set-ItemProperty -Path $uninstallKey -Name 'Publisher'       -Value 'EverySynthetic'
    Set-ItemProperty -Path $uninstallKey -Name 'URLInfoAbout'    -Value 'https://everysynthetic.org'
    Set-ItemProperty -Path $uninstallKey -Name 'NoModify'        -Value 1 -Type DWord
    Set-ItemProperty -Path $uninstallKey -Name 'NoRepair'        -Value 1 -Type DWord
    if ($ICON_ICO -and (Test-Path $ICON_ICO)) {
        Set-ItemProperty -Path $uninstallKey -Name 'DisplayIcon' -Value $ICON_ICO
    }
    Write-Step "Uninstall shortcut + Apps & Features entry: created" 'Green'
} catch {
    Write-Step "Uninstall shortcut skipped: $_" 'Yellow'
}

# ── Done ──────────────────────────────────────────────────────────────────────
# The banner used to print INSTALLED SUCCESSFULLY whether pip, ollama or
# winget had actually produced a working machine. Gate it on what is true now.

Write-Host ""
Write-Host "  ──────────────────────────────────────────────" -ForegroundColor DarkGray
if ($script:Blocking.Count -gt 0) {
    Write-Host "  INSTALL DID NOT FINISH CLEANLY" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "  These are missing or failed — the app will not run until they are fixed:" -ForegroundColor Yellow
    foreach ($b in $script:Blocking) { Write-Host "    - $b" -ForegroundColor Yellow }
    if ($script:Warned.Count -gt 0) {
        Write-Host "  Also:" -ForegroundColor DarkGray
        foreach ($w in $script:Warned) { Write-Host "    - $w" -ForegroundColor DarkGray }
    }
    Write-Host ""
    Write-Host "  Install log: $LOG_FILE" -ForegroundColor DarkGray
    Write-Host "  ──────────────────────────────────────────────" -ForegroundColor DarkGray
    Write-Host ""
    return
}

if ($script:Warned.Count -gt 0) {
    Write-Host "  ECHO BLOOM INSTALLED (with warnings)" -ForegroundColor Yellow
    foreach ($w in $script:Warned) { Write-Host "    - $w" -ForegroundColor DarkGray }
} else {
    Write-Host "  ECHO BLOOM INSTALLED SUCCESSFULLY" -ForegroundColor Green
}
Write-Host ""
Write-Host "  Start Menu  →  Echo Bloom" -ForegroundColor Cyan
Write-Host "  Then open   →  http://localhost:8090" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Install log: $LOG_FILE" -ForegroundColor DarkGray
Write-Host "  ──────────────────────────────────────────────" -ForegroundColor DarkGray
Write-Host ""

$launch = [System.Windows.Forms.MessageBox]::Show(
    'Echo Bloom is installed.' + "`n`n" + 'Launch it now?',
    'Echo Bloom',
    [System.Windows.Forms.MessageBoxButtons]::YesNo,
    [System.Windows.Forms.MessageBoxIcon]::Question
)

if ($launch -eq 'Yes') {
    # Launch through the opener (progress panel + browser), not the visible
    # console .bat — that stays as the manual fallback it says it is.
    Start-Process powershell -ArgumentList `
        "-WindowStyle Hidden -ExecutionPolicy Bypass -File `"$OPENER`""
    Write-Host "  Waiting for Echo Bloom to start..." -ForegroundColor DarkGray
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 2
        try {
            $r = Invoke-WebRequest -Uri 'http://localhost:8090' -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
            if ($r.StatusCode -lt 500) { $ready = $true; break }
        } catch {}
    }
    if ($ready) {
        Start-Process 'http://localhost:8090'
    } else {
        Write-Host "  App is taking longer than expected." -ForegroundColor Yellow
        Write-Host "  Once the Echo Bloom window shows 'Application startup complete', open:" -ForegroundColor Yellow
        Write-Host "  http://localhost:8090" -ForegroundColor Cyan
    }
}
