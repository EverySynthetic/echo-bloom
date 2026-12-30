#Requires -Version 5.1
# Echo Bloom — WinForms Install Wizard
# everysynthetic.org
#
# Run with:
#   powershell -ExecutionPolicy Bypass -Command "iwr -useb https://everysynthetic.org/install_wizard.ps1 | iex"

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

# ─────────────────────────────────────────────────────────────────────────────
# Palette
# ─────────────────────────────────────────────────────────────────────────────
$C_BG     = [System.Drawing.Color]::FromArgb(15,  15,  18 )
$C_SURF   = [System.Drawing.Color]::FromArgb(22,  22,  26 )
$C_FG     = [System.Drawing.Color]::FromArgb(200, 200, 210)
$C_DIM    = [System.Drawing.Color]::FromArgb(90,  90,  100)
$C_GREEN  = [System.Drawing.Color]::FromArgb(80,  200, 120)
$C_AMBER  = [System.Drawing.Color]::FromArgb(220, 160, 60 )
$C_BORDER = [System.Drawing.Color]::FromArgb(40,  40,  50 )

# ─────────────────────────────────────────────────────────────────────────────
# Fonts
# ─────────────────────────────────────────────────────────────────────────────
$F_SM    = New-Object System.Drawing.Font('Consolas',  9)
$F_MD    = New-Object System.Drawing.Font('Consolas', 10)
$F_BOLD  = New-Object System.Drawing.Font('Consolas', 10, [System.Drawing.FontStyle]::Bold)
$F_TITLE = New-Object System.Drawing.Font('Consolas', 12, [System.Drawing.FontStyle]::Bold)
$F_HERO  = New-Object System.Drawing.Font('Consolas', 16, [System.Drawing.FontStyle]::Bold)
$F_READY = New-Object System.Drawing.Font('Consolas', 22, [System.Drawing.FontStyle]::Bold)

# ─────────────────────────────────────────────────────────────────────────────
# Form
# ─────────────────────────────────────────────────────────────────────────────
$form = New-Object System.Windows.Forms.Form
$form.Text            = 'Echo Bloom Installer'
$form.ClientSize      = New-Object System.Drawing.Size(560, 420)
$form.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::FixedSingle
$form.MaximizeBox     = $false
$form.BackColor       = $C_BG
$form.StartPosition   = [System.Windows.Forms.FormStartPosition]::CenterScreen
$form.Font            = $F_MD
# The Cloudflare tunnel step (page 5) waits up to 30s for a URL — long enough
# that alt-tabbing away loses the wizard behind other windows, and it looks
# stuck or crashed rather than just waiting. TopMost only for pages 1-3.
# Pages 4 and 5 open a browser (the app, Stripe checkout); TopMost on those
# covers the thing the user needs to click.
$form.TopMost         = $true

# ─────────────────────────────────────────────────────────────────────────────
# Update mode: Echo Bloom is already here
# ─────────────────────────────────────────────────────────────────────────────
# A person who runs the setup again gets ONE page: what is new, and Update now.
# No welcome, no list of what gets installed, no remote-access page, no "name your AI".
# The installer worker below already skips Python, Ollama and ffmpeg when they exist.
$script:UPDATE_MODE = $false
$script:UPDATE_INFO = $null
$script:EB_RAW      = 'https://raw.githubusercontent.com/EverySynthetic/echo-bloom/main'

function Get-EbVersionFromText ([string]$Text) {
    if ($Text -match '(?m)^\s*VERSION\s*=\s*[''"]([^''"]+)[''"]') { return $Matches[1] }
    return $null
}

function Compare-EbVersion ([string]$A, [string]$B) {
    $pa = @(($A -split '[^0-9]+') | Where-Object { $_ -ne '' } | ForEach-Object { [int]$_ })
    $pb = @(($B -split '[^0-9]+') | Where-Object { $_ -ne '' } | ForEach-Object { [int]$_ })
    $n = [Math]::Max($pa.Count, $pb.Count)
    for ($i = 0; $i -lt $n; $i++) {
        $x = if ($i -lt $pa.Count) { $pa[$i] } else { 0 }
        $y = if ($i -lt $pb.Count) { $pb[$i] } else { 0 }
        if ($x -lt $y) { return -1 }
        if ($x -gt $y) { return 1 }
    }
    return 0
}

# One line per release newer than $LocalVersion: "1.3.6.4  Privacy". Reads the first bold phrase under each "## version" heading.
function Get-EbChangeLines ([string]$Changelog, [string]$LocalVersion, [int]$Max = 8) {
    $out = New-Object System.Collections.Generic.List[string]
    $cur = $null; $took = $false
    foreach ($line in ($Changelog -split "`r?`n")) {
        if ($line -match '^##\s+(\d[\d\.]*)') {
            $cur = $Matches[1]; $took = $false
            if ((Compare-EbVersion $cur $LocalVersion) -le 0) { break }
            continue
        }
        if ($cur -and -not $took -and $line -match '^\*\*(.+?)\*\*') {
            $out.Add(('{0}  {1}' -f $cur, $Matches[1].Trim().TrimEnd('.'))); $took = $true
            if ($out.Count -ge $Max) { break }
        }
    }
    return @($out)
}

function Test-EbInstalled {
    return ((Test-Path "$($script:APP_DIR)\main.py") -and (Test-Path "$($script:APP_DIR)\version.py"))
}

# The fetcher is a variable so tests can replace it. Default: plain HTTPS GET, 15 s.
$script:EbFetch = {
    param([string]$Url)
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}
    return (Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 15).Content
}

# -> @{ State = 'newer'|'current'|'error'; Local; Remote; Lines; Message }
function Get-EbUpdateInfo {
    $local = $null
    try { $local = Get-EbVersionFromText (Get-Content "$($script:APP_DIR)\version.py" -Raw -ErrorAction Stop) } catch {}
    try {
        $remoteTxt = & $script:EbFetch "$($script:EB_RAW)/version.py"
        $remote = Get-EbVersionFromText ([string]$remoteTxt)
    } catch {
        return @{ State = 'error'; Local = $local; Remote = $null; Lines = @(); Message = "Could not reach the update server. Check your internet and try again. Nothing was changed." }
    }
    if (-not $remote) { return @{ State = 'error'; Local = $local; Remote = $null; Lines = @(); Message = "The update server answered with something unexpected. Nothing was changed." } }
    if ($local -and (Compare-EbVersion $remote $local) -le 0) {
        return @{ State = 'current'; Local = $local; Remote = $remote; Lines = @(); Message = '' }
    }
    $lines = @()
    try { $lines = Get-EbChangeLines ([string](& $script:EbFetch "$($script:EB_RAW)/CHANGELOG.md")) $(if ($local) { $local } else { '0' }) } catch {}
    return @{ State = 'newer'; Local = $local; Remote = $remote; Lines = $lines; Message = '' }
}

# ─────────────────────────────────────────────────────────────────────────────
# Shared install state
# ─────────────────────────────────────────────────────────────────────────────
$script:PYTHON          = $null
$script:APP_DIR         = "$env:LOCALAPPDATA\EchoBloom\app"
$script:OPENER          = "$env:LOCALAPPDATA\EchoBloom\open_echo_bloom.ps1"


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
$script:ICON_ICO        = "$env:LOCALAPPDATA\EchoBloom\echo-bloom.ico"
$script:CANCEL          = $false
$script:installStarted  = $false

$script:LOG_FILE = "$env:LOCALAPPDATA\EchoBloom\install_wizard.log"

# Shared state between the install runspace and the UI thread.
# The worker NEVER touches WinForms controls; it only writes here.
$sync = [hashtable]::Synchronized(@{
    StepState  = @('pending','pending','pending','pending','pending','pending')
    StepNames  = @()
    ActiveStep = -1
    Progress   = 0
    Status     = 'Preparing...'
    Done       = $false
    Failed     = $false
    Error      = ''
    AppDir     = ''
    Opener     = ''
    LogFile    = $script:LOG_FILE
})

$script:STEP_NAMES = @(
    'Python 3.11',
    'Ollama',
    'ffmpeg',
    'Echo Bloom app files',
    'Python packages',
    'Scheduled task + shortcut'
)
$sync.StepNames = $script:STEP_NAMES

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────
function New-Page {
    $p = New-Object System.Windows.Forms.Panel
    $p.Location  = New-Object System.Drawing.Point(0, 0)
    $p.Size      = New-Object System.Drawing.Size(560, 420)
    $p.BackColor = $C_BG
    $p.Visible   = $false
    return $p
}

function New-Lbl {
    param([string]$Text, [int]$X, [int]$Y, [int]$W, [int]$H, $Color, $Font)
    $l = New-Object System.Windows.Forms.Label
    $l.Text      = $Text
    $l.Location  = New-Object System.Drawing.Point($X, $Y)
    $l.Size      = New-Object System.Drawing.Size($W, $H)
    $l.ForeColor = if ($Color) { $Color } else { $C_FG }
    $l.Font      = if ($Font)  { $Font  } else { $F_MD }
    $l.BackColor = [System.Drawing.Color]::Transparent
    return $l
}

function New-Btn {
    param([string]$Text, [int]$X, [int]$Y, [int]$W = 140, [int]$H = 36, $BColor, $FColor)
    $b = New-Object System.Windows.Forms.Button
    $b.Text      = $Text
    $b.Location  = New-Object System.Drawing.Point($X, $Y)
    $b.Size      = New-Object System.Drawing.Size($W, $H)
    $b.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
    $b.FlatAppearance.BorderColor = if ($BColor) { $BColor } else { $C_GREEN }
    $b.FlatAppearance.BorderSize  = 1
    $b.BackColor = $C_SURF
    $b.ForeColor = if ($FColor) { $FColor } else { $C_GREEN }
    $b.Font      = $F_BOLD
    $b.Cursor    = [System.Windows.Forms.Cursors]::Hand
    return $b
}

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 1 — Welcome
# ─────────────────────────────────────────────────────────────────────────────
$pg1 = New-Page

$pg1.Controls.Add((New-Lbl 'ECHO BLOOM' 40 62 480 44 $C_GREEN $F_HERO))
$pg1.Controls.Add((New-Lbl 'Local AI Lifecycle Manager' 44 110 480 22 $C_DIM $F_MD))

$pg1_body = New-Object System.Windows.Forms.Label
$pg1_body.Text      = "Your AI deserves a home. Not a session. A home.`n`nThis wizard will install everything Echo Bloom needs on your machine and get your first AI companion running."
$pg1_body.Location  = New-Object System.Drawing.Point(40, 158)
$pg1_body.Size      = New-Object System.Drawing.Size(480, 120)
$pg1_body.ForeColor = $C_FG
$pg1_body.Font      = $F_MD
$pg1_body.BackColor = [System.Drawing.Color]::Transparent
$pg1.Controls.Add($pg1_body)

$pg1_btn = New-Btn 'GET STARTED  →' 380 355 140 36
$pg1_btn.Add_Click({ Show-Page 2 })
$pg1.Controls.Add($pg1_btn)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 2 — What Gets Installed
# ─────────────────────────────────────────────────────────────────────────────
$pg2 = New-Page

$pg2.Controls.Add((New-Lbl 'WHAT THIS INSTALLS' 40 28 480 30 $C_FG $F_TITLE))

$pg2_items = @(
    'Python 3.11+  —  runs the app',
    'Ollama  —  local AI inference engine',
    'ffmpeg  —  voice features',
    'fastapi  uvicorn  bcrypt  cryptography',
    'faster-whisper  piper-tts  aiohttp',
    'A voice model  —  so your AI can speak',
    "App files  →  %LOCALAPPDATA%\EchoBloom\",
    'Windows Scheduled Task  (auto-start at login)',
    'Start Menu shortcut'
)

$yRow = 72
foreach ($item in $pg2_items) {
    $bul = New-Object System.Windows.Forms.Label
    $bul.Text      = [char]0x25A0  # filled square ■
    $bul.Location  = New-Object System.Drawing.Point(38, $yRow)
    $bul.Size      = New-Object System.Drawing.Size(18, 20)
    $bul.ForeColor = $C_GREEN
    $bul.Font      = $F_SM
    $bul.BackColor = [System.Drawing.Color]::Transparent
    $pg2.Controls.Add($bul)

    $itm = New-Object System.Windows.Forms.Label
    $itm.Text      = $item
    $itm.Location  = New-Object System.Drawing.Point(60, $yRow)
    $itm.Size      = New-Object System.Drawing.Size(462, 20)
    $itm.ForeColor = $C_FG
    $itm.Font      = $F_SM
    $itm.BackColor = [System.Drawing.Color]::Transparent
    $pg2.Controls.Add($itm)

    $yRow += 24
}

# Truthful about the permission boxes (clean Win11 test, 2026-11-29): Python's
# installer raises a Windows permission box, the voice step may raise one for a
# Microsoft component, and Windows Firewall asks about Python when the app first
# listens. The old line claimed nothing needed permission, which was not so. Row
# spacing below is 24, not 26, so the last list row no longer runs into this text.
$pg2.Controls.Add((New-Lbl 'Windows may ask your permission once or twice while this installs - choose Yes. If a Firewall box asks about Python, Cancel is fine.' 40 292 480 52 $C_DIM $F_SM))

$pg2_back = New-Btn '←  BACK' 254 355 116 36 $C_BORDER $C_DIM
$pg2_back.Add_Click({ Show-Page 1 })
$pg2.Controls.Add($pg2_back)

$pg2_go = New-Btn 'INSTALL  →' 388 355 132 36
$pg2_go.Add_Click({ Show-Page 3 })
$pg2.Controls.Add($pg2_go)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 3 — Installing
# ─────────────────────────────────────────────────────────────────────────────
$pg3 = New-Page

$pg3.Controls.Add((New-Lbl 'INSTALLING' 40 24 480 30 $C_FG $F_TITLE))

# Step labels — stored in script scope for thread access
$script:stepLabels = @()
$yStep = 64
foreach ($name in $script:STEP_NAMES) {
    $sl = New-Object System.Windows.Forms.Label
    $sl.Text      = "$([char]0x25CB) $name"   # ○ (PS 5.1: char + string is numeric addition)
    $sl.Location  = New-Object System.Drawing.Point(40, $yStep)
    $sl.Size      = New-Object System.Drawing.Size(460, 20)
    $sl.ForeColor = $C_DIM
    $sl.Font      = $F_SM
    $sl.BackColor = [System.Drawing.Color]::Transparent
    $pg3.Controls.Add($sl)
    $script:stepLabels += $sl
    $yStep += 30
}

# Marquee bar under active step
$script:pg3_marquee = New-Object System.Windows.Forms.ProgressBar
$script:pg3_marquee.Location              = New-Object System.Drawing.Point(40, 84)
$script:pg3_marquee.Size                  = New-Object System.Drawing.Size(460, 6)
$script:pg3_marquee.Style                 = [System.Windows.Forms.ProgressBarStyle]::Marquee
$script:pg3_marquee.MarqueeAnimationSpeed = 25
$script:pg3_marquee.Visible               = $false
$pg3.Controls.Add($script:pg3_marquee)

# Detail status label
$script:pg3_status = New-Object System.Windows.Forms.Label
$script:pg3_status.Text      = 'Preparing...'
$script:pg3_status.Location  = New-Object System.Drawing.Point(40, 258)
$script:pg3_status.Size      = New-Object System.Drawing.Size(460, 20)
$script:pg3_status.ForeColor = $C_DIM
$script:pg3_status.Font      = $F_SM
$script:pg3_status.BackColor = [System.Drawing.Color]::Transparent
$pg3.Controls.Add($script:pg3_status)

# Overall progress bar
$script:pg3_progress = New-Object System.Windows.Forms.ProgressBar
$script:pg3_progress.Location = New-Object System.Drawing.Point(40, 285)
$script:pg3_progress.Size     = New-Object System.Drawing.Size(460, 14)
$script:pg3_progress.Minimum  = 0
$script:pg3_progress.Maximum  = 100
$script:pg3_progress.Value    = 0
$pg3.Controls.Add($script:pg3_progress)

# Log path / failure detail (hidden until needed)
$script:pg3_detail = New-Object System.Windows.Forms.Label
$script:pg3_detail.Text      = ''
$script:pg3_detail.Location  = New-Object System.Drawing.Point(40, 308)
$script:pg3_detail.Size      = New-Object System.Drawing.Size(460, 34)
$script:pg3_detail.ForeColor = $C_DIM
$script:pg3_detail.Font      = $F_SM
$script:pg3_detail.BackColor = [System.Drawing.Color]::Transparent
$script:pg3_detail.Visible   = $false
$pg3.Controls.Add($script:pg3_detail)

$script:pg3_cancel = New-Btn 'CANCEL' 400 355 120 36 $C_AMBER $C_AMBER
$script:pg3_cancel.Add_Click({
    $script:CANCEL = $true
    $form.Close()
})
$pg3.Controls.Add($script:pg3_cancel)

$script:pg3_done = New-Btn 'DONE  →  LAUNCH' 340 355 180 36
$script:pg3_done.Visible = $false
$script:pg3_done.Add_Click({ Show-Page 4 })
$pg3.Controls.Add($script:pg3_done)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 4 — Done
# ─────────────────────────────────────────────────────────────────────────────
$pg4 = New-Page

$script:pg4_title = New-Lbl 'READY' 40 55 480 56 $C_GREEN $F_READY
$pg4.Controls.Add($script:pg4_title)

$pg4_body = New-Object System.Windows.Forms.Label
$pg4_body.Text      = "Echo Bloom is installed and running in the background.`n`nYour browser will open to finish setup — name your AI, choose a model, and you're live."
$pg4_body.Location  = New-Object System.Drawing.Point(40, 142)
$pg4_body.Size      = New-Object System.Drawing.Size(480, 110)
$pg4_body.ForeColor = $C_FG
$pg4_body.Font      = $F_MD
$pg4_body.BackColor = [System.Drawing.Color]::Transparent
$pg4.Controls.Add($pg4_body)
$script:pg4_body = $pg4_body

$pg4_open = New-Btn 'OPEN ECHO BLOOM  →' 320 355 200 36
$pg4_open.Add_Click({ if ($script:UPDATE_MODE) { Complete-Install } else { Show-Page 5 } })
$pg4.Controls.Add($pg4_open)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 5 — Remote access (optional)
# ─────────────────────────────────────────────────────────────────────────────
$pg5 = New-Page

$pg5.Controls.Add((New-Lbl 'REMOTE ACCESS' 40 24 480 30 $C_FG $F_TITLE))

$script:pg5_body = New-Lbl `
    "Right now your AI only answers on this computer.`n`nCloudflare gives you a free public URL - no account, ready in under a minute. Your app password still protects it." `
    40 64 480 90 $C_FG $F_MD
$pg5.Controls.Add($script:pg5_body)

$script:pg5_status = New-Lbl '' 40 162 480 20 $C_DIM $F_SM
$pg5.Controls.Add($script:pg5_status)

$script:pg5_url = New-Object System.Windows.Forms.TextBox
$script:pg5_url.Location    = New-Object System.Drawing.Point(40, 186)
$script:pg5_url.Size        = New-Object System.Drawing.Size(480, 24)
$script:pg5_url.ReadOnly    = $true
$script:pg5_url.BackColor   = $C_SURF
$script:pg5_url.ForeColor   = $C_GREEN
$script:pg5_url.Font        = $F_SM
$script:pg5_url.BorderStyle = 'FixedSingle'
$script:pg5_url.Visible     = $false
$pg5.Controls.Add($script:pg5_url)

$script:pg5_state = 'idle'   # idle -> working -> done | error

$script:pg5_skip = New-Btn 'SKIP FOR NOW' 40 355 160 36 $C_AMBER $C_AMBER
$script:pg5_skip.Add_Click({ Complete-Install })
$pg5.Controls.Add($script:pg5_skip)

$script:pg5_setup = New-Btn 'SET UP CLOUDFLARE TUNNEL  →' 260 355 260 36
$script:pg5_setup.Add_Click({
    if ($script:pg5_state -eq 'idle') { Start-CloudflareTunnel } else { Complete-Install }
})
$pg5.Controls.Add($script:pg5_setup)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 6 — Update (only shown when Echo Bloom is already installed)
# ─────────────────────────────────────────────────────────────────────────────
$pgU = New-Page
$script:pgU_title = New-Lbl 'UPDATE' 40 40 480 56 $C_GREEN $F_READY
$pgU.Controls.Add($script:pgU_title)
$script:pgU_ver   = New-Lbl '' 40 106 480 24 $C_FG $F_BOLD
$pgU.Controls.Add($script:pgU_ver)
$script:pgU_body  = New-Lbl '' 40 138 480 150 $C_FG $F_MD
$pgU.Controls.Add($script:pgU_body)
$script:pgU_note  = New-Lbl '' 40 296 480 44 $C_DIM $F_SM
$pgU.Controls.Add($script:pgU_note)
$script:pgU_close = New-Btn 'NOT NOW' 40 355 140 36 $C_BORDER $C_DIM
$script:pgU_close.Add_Click({ $form.Close() })
$pgU.Controls.Add($script:pgU_close)
$script:pgU_go = New-Btn 'UPDATE NOW  →' 340 355 180 36
$script:pgU_go.Add_Click({
    if ($script:UPDATE_INFO -and $script:UPDATE_INFO.State -eq 'newer') { Show-Page 3 } else { $form.Close() }
})
$pgU.Controls.Add($script:pgU_go)

function Set-UpdatePage ($Info) {
    $script:UPDATE_INFO = $Info
    switch ($Info.State) {
        'newer' {
            $script:pgU_title.Text = 'UPDATE'
            $script:pgU_ver.Text   = ('Echo Bloom {0}  →  {1}' -f $(if ($Info.Local) { $Info.Local } else { 'installed' }), $Info.Remote)
            $script:pgU_body.Text  = if ($Info.Lines.Count) { "What is new:`n`n" + (($Info.Lines | ForEach-Object { "  •  $_" }) -join "`n") } else { 'A newer version is ready.' }
            $script:pgU_note.Text  = "Your AI, its memory and your settings are not touched.`nEcho Bloom restarts for a few seconds."
            $script:pgU_go.Text    = 'UPDATE NOW  →'; $script:pgU_go.Visible = $true; $script:pgU_close.Text = 'NOT NOW'
        }
        'current' {
            $script:pgU_title.Text = 'UP TO DATE'
            $script:pgU_ver.Text   = ('Echo Bloom {0}' -f $Info.Local)
            $script:pgU_body.Text  = 'You already have the newest version. Nothing to do.'
            $script:pgU_note.Text  = ''
            $script:pgU_go.Visible = $false; $script:pgU_close.Text = 'CLOSE'
        }
        default {
            $script:pgU_title.Text = "CAN'T CHECK"
            $script:pgU_ver.Text   = ''
            $script:pgU_body.Text  = $Info.Message
            $script:pgU_note.Text  = ''
            $script:pgU_go.Visible = $false; $script:pgU_close.Text = 'CLOSE'
        }
    }
}

# ─────────────────────────────────────────────────────────────────────────────
# Add pages to form
# ─────────────────────────────────────────────────────────────────────────────
$form.Controls.AddRange(@($pg1, $pg2, $pg3, $pg4, $pg5, $pgU))

# ─────────────────────────────────────────────────────────────────────────────
# Navigation
# ─────────────────────────────────────────────────────────────────────────────
function Show-Page ([int]$n) {
    $pg1.Visible = ($n -eq 1)
    $pg2.Visible = ($n -eq 2)
    $pg3.Visible = ($n -eq 3)
    $pg4.Visible = ($n -eq 4)
    $pg5.Visible = ($n -eq 5)
    $pgU.Visible = ($n -eq 6)

    # Pages 4 and 5 open or sit beside a browser. TopMost here covers checkout.
    if ($n -ge 4) { $form.TopMost = $false }

    if ($n -eq 3 -and -not $script:installStarted) {
        $script:installStarted = $true
        Start-InstallWorker
    }

    if ($n -eq 4 -and $script:UPDATE_MODE) {
        $script:pg4_title.Text = 'UPDATED'
        $script:pg4_body.Text  = "Echo Bloom was updated and is running again.`n`nYour AI, its memory and your settings were not changed."
    }

    if ($n -eq 4 -and -not $script:launchStarted) {
        $script:launchStarted  = $true
        $script:launchElapsed  = 0
        $script:launchTimer.Start()
    }
}

# ─────────────────────────────────────────────────────────────────────────────
# Page 5 — open the app and exit, with or without a tunnel set up first.
# ─────────────────────────────────────────────────────────────────────────────
function Complete-Install {
    $form.TopMost = $false
    $o = $script:OPENER
    if (Test-Path $o) {
        Start-Process powershell -ArgumentList "-WindowStyle Hidden -ExecutionPolicy Bypass -File `"$o`""
    } else {
        Start-Process 'http://localhost:8090'
    }
    $form.Close()
}

# Same log path main.py's own /api/remote/status already reads as a fallback
# when journalctl isn't available (it never is here) - so the in-app Remote
# Access card picks up a tunnel started from the wizard with no extra wiring.
$script:CF_LOG = "$env:TEMP\cloudflared_tunnel.log"

$script:pg5Timer = New-Object System.Windows.Forms.Timer
$script:pg5Timer.Interval = 1000
$script:pg5_waited = 0
$script:pg5Timer.Add_Tick({
    $script:pg5_waited++
    $m = $null
    try {
        $m = [regex]::Match((Get-Content $script:CF_LOG -Raw -ErrorAction Stop), 'https://[a-z0-9-]+\.trycloudflare\.com')
    } catch {}

    if ($m -and $m.Success) {
        $script:pg5Timer.Stop()
        $script:pg5_state          = 'done'
        $script:pg5_status.ForeColor = $C_GREEN
        $script:pg5_status.Text    = 'Tunnel is live:'
        $script:pg5_url.Text       = $m.Value
        $script:pg5_url.Visible    = $true
        $script:pg5_setup.Text     = 'CONTINUE  →'
        $script:pg5_setup.Enabled  = $true
    } elseif ($script:pg5_waited -ge 30) {
        $script:pg5Timer.Stop()
        $script:pg5_state          = 'error'
        $script:pg5_status.ForeColor = $C_AMBER
        $script:pg5_status.Text    = 'Taking longer than expected - check Settings -> Remote Access once the app is open.'
        $script:pg5_setup.Text     = 'CONTINUE  →'
        $script:pg5_setup.Enabled  = $true
    } else {
        $script:pg5_status.Text = "Waiting for the tunnel URL...  ($($script:pg5_waited)s)"
    }
})

function Start-CloudflareTunnel {
    $script:pg5_state         = 'working'
    $script:pg5_setup.Enabled = $false
    $script:pg5_skip.Enabled  = $false
    $script:pg5_status.ForeColor = $C_DIM
    $script:pg5_status.Text   = 'Downloading cloudflared...'
    [System.Windows.Forms.Application]::DoEvents()

    $cfExe = Join-Path $script:APP_DIR 'cloudflared.exe'
    try {
        if (-not (Test-Path $cfExe)) {
            Invoke-WebRequest `
                'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' `
                -OutFile $cfExe -UseBasicParsing
        }
    } catch {
        $script:pg5_state            = 'error'
        $script:pg5_status.ForeColor = $C_AMBER
        $script:pg5_status.Text      = "Could not download cloudflared: $($_.Exception.Message)"
        $script:pg5_setup.Text       = 'CONTINUE  →'
        $script:pg5_setup.Enabled    = $true
        $script:pg5_skip.Enabled     = $true
        return
    }

    $script:pg5_status.Text = 'Starting tunnel...'
    [System.Windows.Forms.Application]::DoEvents()

    try {
        Remove-Item $script:CF_LOG -Force -ErrorAction SilentlyContinue
        Start-Process -FilePath $cfExe `
            -ArgumentList 'tunnel --url http://localhost:8090' `
            -WindowStyle Hidden `
            -RedirectStandardOutput $script:CF_LOG `
            -RedirectStandardError "$($script:CF_LOG).err"
    } catch {
        $script:pg5_state            = 'error'
        $script:pg5_status.ForeColor = $C_AMBER
        $script:pg5_status.Text      = "Could not start cloudflared: $($_.Exception.Message)"
        $script:pg5_setup.Text       = 'CONTINUE  →'
        $script:pg5_setup.Enabled    = $true
        $script:pg5_skip.Enabled     = $true
        return
    }

    $script:pg5_waited = 0
    $script:pg5Timer.Start()
}

# ─────────────────────────────────────────────────────────────────────────────
# App-up probe (fast, non-blocking enough for the UI thread)
# ─────────────────────────────────────────────────────────────────────────────
function Test-AppUp {
    try {
        $tcp = New-Object System.Net.Sockets.TcpClient
        $iar = $tcp.BeginConnect('127.0.0.1', 8090, $null, $null)
        $ok  = $iar.AsyncWaitHandle.WaitOne(250)
        if ($ok) { try { $tcp.EndConnect($iar) } catch {}; $tcp.Close(); return $true }
        $tcp.Close()
        return $false
    } catch { return $false }
}

# ─────────────────────────────────────────────────────────────────────────────
# UI timer — polls $sync and repaints page 3. Runs on the UI thread.
# ─────────────────────────────────────────────────────────────────────────────
$script:uiTimer = New-Object System.Windows.Forms.Timer
$script:uiTimer.Interval = 150
$script:uiTimer.Add_Tick({
    for ($i = 0; $i -lt $script:stepLabels.Count; $i++) {
        $lbl  = $script:stepLabels[$i]
        $name = $script:STEP_NAMES[$i]
        switch ($sync.StepState[$i]) {
            'pending' { $lbl.Text = "$([char]0x25CB) $name";    $lbl.ForeColor = $C_DIM   }
            'running' { $lbl.Text = "$([char]0x25BA) $name..."; $lbl.ForeColor = $C_FG    }
            'done'    { $lbl.Text = "$([char]0x2713) $name";    $lbl.ForeColor = $C_GREEN }
            'warn'    { $lbl.Text = "$([char]0x2717) $name";    $lbl.ForeColor = $C_AMBER }
        }
    }

    $a = $sync.ActiveStep
    if ($a -ge 0 -and -not $sync.Done -and -not $sync.Failed) {
        $script:pg3_marquee.Location = New-Object System.Drawing.Point(40, ($script:stepLabels[$a].Location.Y + 20))
        $script:pg3_marquee.Visible  = $true
    } else {
        $script:pg3_marquee.Visible = $false
    }

    $script:pg3_status.Text    = $sync.Status
    $script:pg3_progress.Value = $sync.Progress

    if ($sync.Failed) {
        $script:uiTimer.Stop()
        $script:pg3_status.ForeColor = $C_AMBER
        $script:pg3_status.Text      = "Install failed: $($sync.Error)"
        $script:pg3_detail.Text      = "Nothing was left running. Full log:`n$($sync.LogFile)"
        $script:pg3_detail.Visible   = $true
        $script:pg3_cancel.Text      = 'CLOSE'
    }
    elseif ($sync.Done) {
        $script:uiTimer.Stop()
        # A step that ended 'warn' still set Done, and the auto-advance then
        # destroyed the amber warnings 1.5s later while page 4 asserted
        # everything was installed and running. Report what actually happened.
        $warned = @($sync.StepState | Where-Object { $_ -eq 'warn' }).Count
        if ($warned -gt 0) {
            $script:pg3_status.ForeColor = $C_AMBER
            $script:pg3_status.Text      = "Finished with $warned step(s) that did not complete."
            $script:pg3_detail.Text      = "Echo Bloom may still work, but check the marked steps.`nFull log:`n$($sync.LogFile)"
            $script:pg3_detail.Visible   = $true
            $script:pg3_cancel.Visible   = $false
            $script:pg3_done.Visible     = $true
            # Deliberately no auto-advance: the user needs to read this.
        }
        else {
            $script:pg3_status.ForeColor = $C_GREEN
            $script:pg3_status.Text      = 'Installation complete.'
            $script:pg3_cancel.Visible   = $false
            $script:pg3_done.Visible     = $true
            $script:advanceTimer.Start()
        }
    }
    elseif ($script:psHandle -and $script:psHandle.IsCompleted) {
        # The pipeline ended without setting Done or Failed — an engine-level
        # runspace death. Previously the timer spun on "Preparing..." forever.
        $script:uiTimer.Stop()
        $script:pg3_status.ForeColor = $C_AMBER
        $script:pg3_status.Text      = 'The installer stopped unexpectedly.'
        $script:pg3_detail.Text      = "No further detail was reported. Full log:`n$($sync.LogFile)"
        $script:pg3_detail.Visible   = $true
        $script:pg3_cancel.Text      = 'CLOSE'
    }
})

# Auto-advance to the Done page so the user is never left staring at a finished
# progress list wondering whether to click something.
$script:advanceTimer = New-Object System.Windows.Forms.Timer
$script:advanceTimer.Interval = 1500
$script:advanceTimer.Add_Tick({
    $script:advanceTimer.Stop()
    Show-Page 4
})

# ─────────────────────────────────────────────────────────────────────────────
# Launch watcher — page 4. Waits for the app to answer, then opens the browser.
# ─────────────────────────────────────────────────────────────────────────────
$script:launchStarted = $false
$script:launchElapsed = 0
$script:launchTimer   = New-Object System.Windows.Forms.Timer
$script:launchTimer.Interval = 1000
$script:launchTimer.Add_Tick({
    $script:launchElapsed++

    if (Test-AppUp) {
        $script:launchTimer.Stop()
        $form.TopMost = $false
        $script:pg4_body.Text = "Echo Bloom is running.`n`nOpening http://localhost:8090 in your browser.`n`nIf nothing opens, paste that address in yourself."
        try { Start-Process 'http://localhost:8090' } catch {}
    }
    elseif ($script:launchElapsed -ge 90) {
        $script:launchTimer.Stop()
        $form.TopMost = $false
        $script:pg4_body.Text = "Echo Bloom hasn't answered yet.`n`nOpen http://localhost:8090 once it comes up.`n`nLog: $($sync.LogFile)"
    }
    else {
        $script:pg4_body.Text = "Starting Echo Bloom...  ($($script:launchElapsed)s)`n`nYour browser opens automatically as soon as it's ready. First start can take up to a minute while Python loads."
    }
})

# ─────────────────────────────────────────────────────────────────────────────
# Install worker — own runspace. Reports through $sync only; touches no controls.
# ─────────────────────────────────────────────────────────────────────────────
function Start-InstallWorker {

    New-Item -ItemType Directory -Force -Path (Split-Path $script:LOG_FILE) -ErrorAction SilentlyContinue | Out-Null

    $worker = {

        # Inside the runspace, not inherited from the host. Without this,
        # PS 5.1's Invoke-WebRequest runs in per-buffer progress mode — brutally
        # slow on the ~700MB Ollama fallback download and it floods the
        # runspace's progress stream.
        $ProgressPreference = 'SilentlyContinue'
        # Older Win10 builds default to TLS 1.0 and every github.com /
        # python.org download fails with "Could not create SSL/TLS secure
        # channel."
        try {
            [Net.ServicePointManager]::SecurityProtocol = `
                [Net.ServicePointManager]::SecurityProtocol -bor 3072
        } catch {}

        function Write-WizLog {
            param([string]$M)
            try {
                $ts = Get-Date -Format 'HH:mm:ss'
                Add-Content -Path $sync.LogFile -Value "[$ts] $M" -ErrorAction SilentlyContinue
            } catch {}
        }

        function Set-StepStatus {
            param([int]$Idx, [string]$State, [string]$Detail = '')
            $sync.StepState[$Idx] = $State
            if ($State -eq 'running') { $sync.ActiveStep = $Idx }
            if ($Detail) {
                $sync.Status = $Detail
                Write-WizLog "$($sync.StepNames[$Idx]) - $Detail"
            }
        }

        function Set-Progress {
            param([int]$Pct)
            $sync.Progress = [Math]::Min([Math]::Max($Pct, 0), 100)
        }

        function Refresh-Path {
            $env:PATH = [System.Environment]::GetEnvironmentVariable('PATH', 'Machine') + ';' +
                        [System.Environment]::GetEnvironmentVariable('PATH', 'User')
        }

        # >>> EB-TESTABLE: launcher outcome (tests/test_wizard_launcher_outcome.py runs this block under pwsh)
        # What step 5 reports. A standard account cannot register the scheduled
        # task ("Access is denied"); the wizard then falls back to a Startup-folder
        # shortcut and starts the server for this session. That is a working
        # install, so it is a pass with a plain note, not the red X it used to
        # get (clean Win11 test, 2026-11-29: working install, "1 step did not
        # complete"). The X is for the case where neither launcher exists.
        function Get-EbLauncherOutcome {
            param([bool]$TaskRegistered, [bool]$StartupShortcutOk)
            if ($TaskRegistered) {
                return @{ State = 'done'; Detail = 'Scheduled task registered. Shortcuts created.' }
            }
            if ($StartupShortcutOk) {
                return @{ State = 'done'; Detail = 'Starts when you sign in (Windows kept the scheduled task for admins, so a Startup shortcut does the same job). Shortcuts created.' }
            }
            return @{ State = 'warn'; Detail = 'Echo Bloom will not start by itself when you sign in on this account. Open it from the Start Menu.' }
        }
        # <<< EB-TESTABLE: launcher outcome

        # >>> EB-TESTABLE: voice setup (tests/test_wizard_voice_setup.py runs this block under pwsh with a stub runner)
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

        function Get-Python {
            foreach ($cmd in @('python', 'python3', 'py')) {
                try {
                    $v = & $cmd --version 2>&1
                    if ($v -match '3\.(1[0-9]|[2-9]\d)') { return $cmd }
                } catch {}
            }
            return $null
        }

        try {
            Write-WizLog "=== Echo Bloom wizard install started ==="

            $ebDir  = "$env:LOCALAPPDATA\EchoBloom"
            $opener = "$ebDir\open_echo_bloom.ps1"
            $iconIco = "$ebDir\echo-bloom.ico"
            $appDir = "$ebDir\app"
            $sync.Opener = $opener

            # ── Step 0: Python ────────────────────────────────────────────────
            Set-StepStatus 0 'running' 'Looking for Python 3.11+...'
            $python = Get-Python

            if (-not $python) {
                Set-StepStatus 0 'running' 'Installing Python 3.11... if Windows asks, choose Yes.'
                try {
                    & winget install --id Python.Python.3.11 --silent `
                        --accept-source-agreements --accept-package-agreements 2>&1 | Out-Null
                    Start-Sleep 5
                    Refresh-Path
                    $python = Get-Python
                } catch { Write-WizLog "winget python: $($_.Exception.Message)" }
            }

            if (-not $python) {
                Set-StepStatus 0 'running' 'Downloading Python 3.11.9 installer...'
                try {
                    $tmp = "$env:TEMP\python-3.11.9-amd64.exe"
                    Invoke-WebRequest 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe' `
                        -OutFile $tmp -UseBasicParsing
                    Set-StepStatus 0 'running' 'Running Python installer (this takes a moment)...'
                    Start-Process $tmp -ArgumentList '/quiet InstallAllUsers=0 PrependPath=1' -Wait
                    Start-Sleep 5
                    Refresh-Path
                    $python = Get-Python
                } catch { Write-WizLog "python direct install: $($_.Exception.Message)" }
            }

            if (-not $python) {
                Set-StepStatus 0 'warn' 'Python not found.'
                $sync.Failed = $true
                $sync.Error  = 'Python 3.11+ could not be installed. Install it from python.org, then run this installer again.'
                Write-WizLog 'FATAL: no Python'
                return
            }

            Set-StepStatus 0 'done' "Python OK  (command: $python)"
            Set-Progress 15

            # ── Step 1: Ollama ────────────────────────────────────────────────
            Set-StepStatus 1 'running' 'Looking for Ollama...'
            $ollamaOK = [bool](Get-Command ollama -ErrorAction SilentlyContinue)

            if (-not $ollamaOK) {
                Set-StepStatus 1 'running' 'Installing Ollama via winget...'
                try {
                    & winget install --id Ollama.Ollama --silent `
                        --accept-source-agreements --accept-package-agreements 2>&1 | Out-Null
                    Start-Sleep 5
                    Refresh-Path
                    $ollamaOK = [bool](Get-Command ollama -ErrorAction SilentlyContinue)
                } catch { Write-WizLog "winget ollama: $($_.Exception.Message)" }
            }

            if (-not $ollamaOK) {
                Set-StepStatus 1 'running' 'Downloading Ollama installer...'
                try {
                    $tmp = "$env:TEMP\OllamaSetup.exe"
                    Invoke-WebRequest 'https://ollama.com/download/OllamaSetup.exe' `
                        -OutFile $tmp -UseBasicParsing
                    Set-StepStatus 1 'running' 'Running Ollama installer...'
                    Start-Process $tmp -ArgumentList '/SILENT' -Wait
                    Start-Sleep 5
                    Refresh-Path
                    $ollamaOK = [bool](Get-Command ollama -ErrorAction SilentlyContinue)
                    if (-not $ollamaOK) {
                        Set-StepStatus 1 'running' 'Waiting for Ollama service to settle...'
                        Start-Sleep 8
                        Refresh-Path
                        $ollamaOK = [bool](Get-Command ollama -ErrorAction SilentlyContinue)
                    }
                } catch { Write-WizLog "ollama direct install: $($_.Exception.Message)" }
            }

            if ($ollamaOK) {
                Set-StepStatus 1 'done' 'Ollama ready.'
            } else {
                Set-StepStatus 1 'warn' 'Ollama not found - install manually from ollama.com if needed.'
            }
            Set-Progress 30

            # ── Step 2: ffmpeg ────────────────────────────────────────────────
            Set-StepStatus 2 'running' 'Looking for ffmpeg...'
            $ffmpegOK = [bool](Get-Command ffmpeg -ErrorAction SilentlyContinue)

            if (-not $ffmpegOK) {
                Set-StepStatus 2 'running' 'Installing ffmpeg via winget...'
                try {
                    & winget install --id Gyan.FFmpeg --silent `
                        --accept-source-agreements --accept-package-agreements 2>&1 | Out-Null
                    Start-Sleep 3
                    Refresh-Path
                    $ffmpegOK = [bool](Get-Command ffmpeg -ErrorAction SilentlyContinue)
                } catch { Write-WizLog "winget ffmpeg: $($_.Exception.Message)" }
            }

            if ($ffmpegOK) {
                Set-StepStatus 2 'done' 'ffmpeg ready.'
            } else {
                Set-StepStatus 2 'warn' 'ffmpeg not found - voice features will be limited.'
            }
            Set-Progress 42

            # ── Step 3: Echo Bloom app files ──────────────────────────────────
            Set-StepStatus 3 'running' 'Downloading Echo Bloom from GitHub...'
            try {
                $zipUrl = 'https://github.com/EverySynthetic/echo-bloom/archive/refs/heads/main.zip'
                $zipTmp = "$env:TEMP\echo-bloom-main.zip"
                $extTmp = "$env:TEMP\echo-bloom-extract"

                New-Item -ItemType Directory -Force -Path $ebDir | Out-Null

                Invoke-WebRequest $zipUrl -OutFile $zipTmp -UseBasicParsing

                Set-StepStatus 3 'running' 'Extracting app files...'
                if (Test-Path $extTmp) { Remove-Item $extTmp -Recurse -Force }
                Expand-Archive -Path $zipTmp -DestinationPath $extTmp -Force

                $srcDir = Join-Path $extTmp 'echo-bloom-main'
                if (Test-Path $appDir) {
                    # A running uvicorn from an earlier attempt holds $appDir as
                    # its working directory, so Remove-Item fails with "being
                    # used by another process" and re-running the installer to
                    # fix a first attempt went FATAL here. Stop it first.
                    try {
                        Stop-ScheduledTask -TaskName 'EchoBloom' -ErrorAction SilentlyContinue
                    } catch {}
                    # cloudflared.exe outlives the app on purpose — it's a
                    # detached background process so remote access keeps
                    # working after the wizard closes. That's exactly what
                    # made it invisible to the kill list below: a second
                    # install run (fixing a first attempt, or just updating)
                    # hit "access to the path is denied" removing $appDir
                    # because cloudflared.exe still had its own .exe file
                    # inside it locked. Distinct enough a name that killing
                    # every instance of it needs no command-line filtering,
                    # unlike python.exe below.
                    try {
                        Stop-Process -Name 'cloudflared' -Force -ErrorAction SilentlyContinue
                    } catch {}
                    # Not just uvicorn: the app spawns the lifecycle scripts
                    # (wander, roundtable, vault_server) as children that
                    # inherit $appDir as their working directory, so they hold
                    # it locked too. Matching only 'main:app' left all three
                    # running and the folder undeletable - which is exactly how
                    # a reinstall failed on a real test machine. '*echo_bloom*'
                    # catches them via their ~\.local\share\echo_bloom\scripts
                    # path; it does not match this installer (EchoBloom-Install
                    # has no underscore) so we cannot kill ourselves here.
                    try {
                        Get-CimInstance Win32_Process -Filter "Name like '%python%' or Name like '%wscript%' or Name like '%cmd%'" -ErrorAction SilentlyContinue |
                            Where-Object { $_.CommandLine -and ($_.CommandLine -like '*main:app*' -or $_.CommandLine -like '*launch_server.vbs*' -or $_.CommandLine -like '*echo_bloom*') } |
                            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
                    } catch {}
                    Start-Sleep -Seconds 2
                    try {
                        Remove-Item $appDir -Recurse -Force
                    } catch {
                        # Still locked — keep going with a renamed copy rather
                        # than failing the whole install.
                        try { Move-Item $appDir "$appDir.old.$(Get-Random)" -Force } catch {}
                    }
                }
                # Move-Item into a directory that still exists nests $srcDir
                # inside it instead of replacing it — main.py ends up one level
                # too deep, the app never starts, and the only trace is a
                # throwaway "no scripts/ directory" log line miles from the
                # real cause. This actually happened once already: the kill
                # step above missed the process holding $appDir, both cleanup
                # attempts silently failed, and the install "succeeded" into a
                # broken nested state. Confirm the ground is actually clear —
                # retrying past a lock that's still draining — before trusting
                # Move-Item to do the right thing, and fail loudly instead of
                # nesting if it never clears.
                $clearRetries = 0
                while ((Test-Path $appDir) -and $clearRetries -lt 6) {
                    Start-Sleep -Milliseconds 500
                    try { Remove-Item $appDir -Recurse -Force -ErrorAction Stop } catch {}
                    $clearRetries++
                }
                if (Test-Path $appDir) {
                    throw "Could not remove the old app folder at $appDir - an earlier Echo Bloom process may still be running. Restart your computer and run the installer again."
                }
                Move-Item $srcDir $appDir

                $sync.AppDir = $appDir
                Remove-Item $zipTmp -Force -ErrorAction SilentlyContinue

                # Deploy the lifecycle scripts, exactly as install.sh does.
                # This never happened on Windows, so the vault, bedtime, wander
                # and roundtable all had nothing to run — and the vault page's
                # "start it yourself" command pointed at a path that could not
                # exist. The app looks here first, then falls back to the copy
                # bundled in the app dir.
                try {
                    $scriptsSrc = Join-Path $appDir 'scripts'
                    $scriptsDst = "$env:USERPROFILE\.local\share\echo_bloom\scripts"
                    if (Test-Path $scriptsSrc) {
                        if (-not (Test-Path $scriptsDst)) {
                            New-Item -ItemType Directory -Path $scriptsDst -Force | Out-Null
                        }
                        Copy-Item "$scriptsSrc\*" $scriptsDst -Recurse -Force
                        # Mark this data dir as Echo Bloom's. Inline on purpose: this block runs in the
                        # install worker's OWN runspace, which cannot see the guard functions defined at
                        # script scope above (found on the Win11 VM with r5, 2026-12-01: the call threw,
                        # skipped the kin_presence.py/license.py copy and failed verify_deploy). Its own
                        # try, so a failure here can never abort the copy below.
                        try {
                            $plDir = if ($env:ECHO_BLOOM_DATA_DIR -and $env:ECHO_BLOOM_DATA_DIR.Trim()) { $env:ECHO_BLOOM_DATA_DIR.Trim() } else { "$env:USERPROFILE\.local\share\echo_bloom" }
                            Set-Content -LiteralPath (Join-Path $plDir 'PRODUCT_LINE') -Value 'echo' -Encoding ascii -ErrorAction Stop
                        } catch { Write-WizLog "PRODUCT_LINE not written: $($_.Exception.Message)" }
                        # kin_presence.py and license.py live beside main.py, not
                        # in scripts/. Unix installers copy them; Windows did
                        # not. 1.2.4's licence gate is `import license` from the
                        # scripts dir — miss the file, `_lic` is None, expired
                        # trial keeps the GPU. Live on the A15.
                        foreach ($shared in @('kin_presence.py', 'license.py')) {
                            $src = Join-Path $appDir $shared
                            if (Test-Path $src) {
                                Copy-Item $src $scriptsDst -Force
                            }
                        }
                        Write-WizLog "lifecycle scripts + shared modules copied to $scriptsDst"
                    } else {
                        Write-WizLog "no scripts/ directory in the download"
                    }
                } catch {
                    # Not fatal: _script() still finds the bundled copy.
                    Write-WizLog "scripts deploy failed: $($_.Exception.Message)"
                }

                Set-StepStatus 3 'done' "Installed to $appDir"
            } catch {
                Set-StepStatus 3 'warn' "App files: $($_.Exception.Message)"
                $sync.Failed = $true
                $sync.Error  = "Could not install app files: $($_.Exception.Message)"
                Write-WizLog "FATAL: app files - $($_.Exception.Message)"
                return
            }
            Set-Progress 58

            # ── Step 4: Python packages ───────────────────────────────────────
            Set-StepStatus 4 'running' 'Installing Python packages...'
            # requests: every lifecycle script imports it; it was missing from
            # both Windows lists, so roundtable/wander died at import.
            $pkgs   = @('fastapi>=0.141,<0.142','uvicorn[standard]','aiohttp','jinja2','python-multipart',
                        'bcrypt','cryptography','av>=11,<19','faster-whisper','piper-tts',
                        'qdrant-client','psutil','requests')
            $failed = @()

            foreach ($pkg in $pkgs) {
                Set-StepStatus 4 'running' "pip install $pkg..."
                try {
                    # No pipeline: 5.1 LASTEXITCODE after `| Out-Null` is not
                    # reliably pip's. Same as headless install.ps1.
                    $null = & $python -m pip install $pkg --disable-pip-version-check 2>&1
                    if ($LASTEXITCODE -ne 0) { $failed += $pkg }
                } catch {
                    $failed += $pkg
                }
            }

            # A voice model, or piper is installed and mute. A failure here is
            # reported (Install-EbVoice), not swallowed: the tick used to stay
            # green while the Kin could not speak.
            $voiceWarn = $null
            try {
                $voice = Install-EbVoice -Python $python -VoiceDir "$env:USERPROFILE\piper" `
                            -Say { param($m) Set-StepStatus 4 'running' $m }
                foreach ($l in $voice.Log) { Write-WizLog $l }
                if ($voice.State -ne 'done') { $voiceWarn = $voice.Detail }
            } catch {
                Write-WizLog "voice setup failed: $($_.Exception.Message)"
                $voiceWarn = 'The voice could not be set up. Your AI will answer in text only until a voice is installed.'
            }

            $scriptsDst = "$env:USERPROFILE\.local\share\echo_bloom\scripts"
            $verifier   = Join-Path $appDir 'verify_deploy.py'
            if ((Test-Path $verifier) -and (Test-Path $scriptsDst)) {
                Set-StepStatus 4 'running' 'Verifying lifecycle scripts...'
                $verifyOut = & $python $verifier $scriptsDst 2>&1
                Write-WizLog "verify_deploy exit=$LASTEXITCODE $verifyOut"
                if ($LASTEXITCODE -ne 0) {
                    $failed += 'verify_deploy'
                }
            } else {
                Write-WizLog "verify_deploy.py not in the download — scripts copied, not verified"
            }

            if ($failed.Count -gt 0) {
                $detail = "Finished (failed: $($failed -join ', '))"
                if ($voiceWarn) { $detail += " $voiceWarn" }
                Set-StepStatus 4 'warn' $detail
                Write-WizLog "pip failures: $($failed -join ', ')"
            } elseif ($voiceWarn) {
                Set-StepStatus 4 'warn' $voiceWarn
            } else {
                Set-StepStatus 4 'done' 'All packages and the voice installed.'
            }
            Set-Progress 78

            # ── Step 5: Scheduled task + shortcut ─────────────────────────────
            Set-StepStatus 5 'running' 'Setting up launcher...'
            try {
                New-Item -ItemType Directory -Force -Path $ebDir | Out-Null

                Set-StepStatus 5 'running' 'Installing browser opener...'
                $bundledOpener = Join-Path $appDir 'open_echo_bloom.ps1'
                if (Test-Path $bundledOpener) {
                    Copy-Item $bundledOpener $opener -Force
                } else {
                    try {
                        Invoke-WebRequest `
                            'https://raw.githubusercontent.com/EverySynthetic/echo-bloom/main/open_echo_bloom.ps1' `
                            -OutFile $opener -UseBasicParsing
                    } catch {
                        [System.IO.File]::WriteAllText($opener, "Start-Process 'http://localhost:8090'",
                            (New-Object System.Text.UTF8Encoding($false)))
                    }
                }

                $pyFull = try { (Get-Command $python -ErrorAction Stop).Source } catch { $python }

                Set-StepStatus 5 'running' 'Registering scheduled task...'
                # wscript wrapper: python.exe from an interactive-logon task
                # opens a console that lives as long as the server — closing
                # it kills the app. Hidden run, output to logs\server.log.
                # PYTHONUTF8: redirected stdout on Windows is cp1252, and the
                # lifecycle scripts print box-drawing characters and thoughts.
                # --host 127.0.0.1: this computer only. Listening on every interface
                # put the login page on the whole network (the first visitor sets the
                # password) and is why Windows Firewall asked about Python.
                # Don's call, 2026-11-29.
                $logDir = "$env:USERPROFILE\.local\share\echo_bloom\logs"
                New-Item -ItemType Directory -Force -Path $logDir | Out-Null
                $vbsLauncher = Join-Path $ebDir 'launch_server.vbs'
                $vbsBody = "Set sh = CreateObject(""WScript.Shell"")`r`n" +
                           "sh.CurrentDirectory = ""$appDir""`r`n" +
                           "rc = sh.Run(""cmd /c set PYTHONUTF8=1&& """"$pyFull"""" -m uvicorn main:app --host 127.0.0.1 --port 8090 >> """"$logDir\server.log"""" 2>&1"", 0, True)`r`n" +
                           "WScript.Quit rc`r`n"
                [System.IO.File]::WriteAllText($vbsLauncher, $vbsBody,
                    (New-Object System.Text.UTF8Encoding($false)))
                $action    = New-ScheduledTaskAction `
                                -Execute 'wscript.exe' `
                                -Argument "//B `"$vbsLauncher`"" `
                                -WorkingDirectory $appDir
                $trigger   = New-ScheduledTaskTrigger -AtLogOn
                $settings  = New-ScheduledTaskSettingsSet `
                                -AllowStartIfOnBatteries `
                                -DontStopIfGoingOnBatteries `
                                -ExecutionTimeLimit 0 `
                                -RestartInterval (New-TimeSpan -Minutes 2) `
                                -RestartCount 5
                # RunLevel Limited, not Highest. Registering a Highest task
                # from a non-elevated shell fails with Access Denied — and the
                # website's command is deliberately non-elevated ("no admin
                # required"). That failure also skipped shortcut creation in
                # the same try block, so the app never started by ANY path:
                # page 4 spun, the browser opened a dead port, no Start Menu
                # entry. uvicorn needs no elevation.
                $principal = New-ScheduledTaskPrincipal `
                                -UserId $env:USERNAME `
                                -LogonType Interactive `
                                -RunLevel Limited

                Unregister-ScheduledTask -TaskName 'EchoBloom' -Confirm:$false -ErrorAction SilentlyContinue

                # Register-ScheduledTask's CIM errors (e.g. Access Denied on
                # accounts where the Task Scheduler provider itself refuses
                # non-elevated writes) are non-terminating, so a bare try/catch
                # here does not catch them - the call "succeeds", the task
                # never lands, and every future logon starts nothing. Verify
                # the task actually exists instead of trusting the call.
                try {
                    Register-ScheduledTask `
                        -TaskName  'EchoBloom' `
                        -Action    $action `
                        -Trigger   $trigger `
                        -Settings  $settings `
                        -Principal $principal `
                        -ErrorAction Stop | Out-Null
                } catch {
                    Write-WizLog "Register-ScheduledTask threw: $($_.Exception.Message)"
                }
                $taskRegistered = [bool](Get-ScheduledTask -TaskName 'EchoBloom' -ErrorAction SilentlyContinue)
                $startupOk = $false

                if ($taskRegistered) {
                    Start-ScheduledTask -TaskName 'EchoBloom' -ErrorAction SilentlyContinue
                } else {
                    Write-WizLog 'scheduled task did not register - falling back to a Startup-folder launch'
                    try {
                        $startupDir = [Environment]::GetFolderPath('Startup')
                        $wshStartup = New-Object -ComObject WScript.Shell
                        $startupLnk = $wshStartup.CreateShortcut((Join-Path $startupDir 'Echo Bloom Server.lnk'))
                        $startupLnk.TargetPath       = 'wscript.exe'
                        $startupLnk.Arguments        = "//B `"$vbsLauncher`""
                        $startupLnk.WorkingDirectory = $appDir
                        $startupLnk.Description      = 'Echo Bloom - starts the local server at logon'
                        $startupLnk.Save()
                        $startupOk = $true
                    } catch {
                        Write-WizLog "Startup-folder fallback failed: $($_.Exception.Message)"
                    }
                    # A Startup-folder shortcut only fires at the NEXT logon -
                    # start it for this session too, since the user is here now.
                    try {
                        Start-Process 'wscript.exe' -ArgumentList "//B `"$vbsLauncher`"" -WindowStyle Hidden
                    } catch {
                        Write-WizLog "immediate server start failed: $($_.Exception.Message)"
                    }
                }

                Set-StepStatus 5 'running' 'Converting icon...'
                $iconSrc = Join-Path $appDir 'static\icons\icon-512.png'
                if (Test-Path $iconSrc) {
                    try {
                        Add-Type -AssemblyName System.Drawing
                        $bmp  = [System.Drawing.Bitmap]::new($iconSrc)
                        $hico = $bmp.GetHicon()
                        $ico  = [System.Drawing.Icon]::FromHandle($hico)
                        $fs   = [System.IO.FileStream]::new($iconIco, [System.IO.FileMode]::Create)
                        $ico.Save($fs)
                        $fs.Close()
                        $ico.Dispose()
                        $bmp.Dispose()
                    } catch {
                        $iconIco = ''
                        Write-WizLog "icon conversion skipped: $($_.Exception.Message)"
                    }
                }

                Set-StepStatus 5 'running' 'Creating Start Menu shortcut...'
                $smDir = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs"
                $wsh   = New-Object -ComObject WScript.Shell
                $lnk   = $wsh.CreateShortcut("$smDir\Echo Bloom.lnk")
                $lnk.TargetPath       = 'powershell.exe'
                $lnk.Arguments        = "-WindowStyle Hidden -ExecutionPolicy Bypass -File `"$opener`""
                $lnk.WorkingDirectory = $ebDir
                $lnk.Description      = 'Echo Bloom  -  Local AI Lifecycle Manager'
                if ($iconIco -and (Test-Path $iconIco)) {
                    $lnk.IconLocation = "$iconIco,0"
                }
                $lnk.Save()

                Set-StepStatus 5 'running' 'Creating uninstall shortcut...'
                # Two doors in, so neither door has to be found: a Start Menu
                # shortcut next to the app's own, and a proper Apps & Features
                # entry (Settings > Apps) since that is the first place most
                # people look to remove something.
                try {
                    $uninstallScript = Join-Path $appDir 'uninstall.ps1'
                    $ulnk = $wsh.CreateShortcut("$smDir\Uninstall Echo Bloom.lnk")
                    $ulnk.TargetPath       = 'powershell.exe'
                    # -Yes: clicking a shortcut literally named "Uninstall Echo
                    # Bloom" is already the confirmation. Read-Host's y/N prompt
                    # here had no way to fail loudly if that console window
                    # wasn't visible or focused - it just waits forever, which
                    # is indistinguishable from a hang. The default behavior
                    # is non-destructive anyway (memories are kept unless -All
                    # is passed, which neither entry point here does).
                    $ulnk.Arguments        = "-ExecutionPolicy Bypass -File `"$uninstallScript`" -Yes"
                    $ulnk.WorkingDirectory = $appDir
                    $ulnk.Description      = 'Remove Echo Bloom'
                    if ($iconIco -and (Test-Path $iconIco)) {
                        $ulnk.IconLocation = "$iconIco,0"
                    }
                    $ulnk.Save()

                    $uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\EchoBloom'
                    New-Item -Path $uninstallKey -Force | Out-Null
                    Set-ItemProperty -Path $uninstallKey -Name 'DisplayName'     -Value 'Echo Bloom'
                    Set-ItemProperty -Path $uninstallKey -Name 'UninstallString' -Value "powershell.exe -ExecutionPolicy Bypass -File `"$uninstallScript`" -Yes"
                    Set-ItemProperty -Path $uninstallKey -Name 'Publisher'       -Value 'EverySynthetic'
                    Set-ItemProperty -Path $uninstallKey -Name 'URLInfoAbout'    -Value 'https://everysynthetic.org'
                    Set-ItemProperty -Path $uninstallKey -Name 'NoModify'        -Value 1 -Type DWord
                    Set-ItemProperty -Path $uninstallKey -Name 'NoRepair'        -Value 1 -Type DWord
                    if ($iconIco -and (Test-Path $iconIco)) {
                        Set-ItemProperty -Path $uninstallKey -Name 'DisplayIcon' -Value $iconIco
                    }
                } catch {
                    Write-WizLog "uninstall shortcut/registration failed: $($_.Exception.Message)"
                }

                $launcher = Get-EbLauncherOutcome -TaskRegistered $taskRegistered -StartupShortcutOk $startupOk
                Set-StepStatus 5 $launcher.State $launcher.Detail
            } catch {
                Set-StepStatus 5 'warn' "Setup: $($_.Exception.Message)"
                Write-WizLog "step 5 warning: $($_.Exception.Message)"
            }

            Set-Progress 100
            $sync.Status = 'Installation complete.'
            Write-WizLog '=== install complete ==='
            $sync.Done = $true
        }
        catch {
            $sync.Failed = $true
            $sync.Error  = $_.Exception.Message
            Write-WizLog "FATAL: $($_.Exception.Message)"
            Write-WizLog $_.ScriptStackTrace
        }
    }

    $rs = [runspacefactory]::CreateRunspace()
    $rs.ApartmentState = 'STA'
    $rs.ThreadOptions  = 'ReuseThread'
    $rs.Open()
    $rs.SessionStateProxy.SetVariable('sync', $sync)

    $script:psInstall = [powershell]::Create()
    $script:psInstall.Runspace = $rs
    $null = $script:psInstall.AddScript($worker)
    $script:psHandle = $script:psInstall.BeginInvoke()

    $script:uiTimer.Start()
}

# ─────────────────────────────────────────────────────────────────────────────
# Launch
# ─────────────────────────────────────────────────────────────────────────────
$form.Add_FormClosing({
    try { if ($script:uiTimer)     { $script:uiTimer.Stop() } }     catch {}
    try { if ($script:launchTimer) { $script:launchTimer.Stop() } } catch {}
    try { if ($script:psInstall)   { $script:psInstall.Dispose() } } catch {}
})

if (-not $env:EB_FRESH -and (Test-EbInstalled)) {
    $script:UPDATE_MODE = $true
    Set-UpdatePage (Get-EbUpdateInfo)
    Show-Page 6
} else {
    Show-Page 1
}
[System.Windows.Forms.Application]::Run($form)
