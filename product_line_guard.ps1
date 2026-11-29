# Echo Bloom product-line guard (2026-11-29).
# KinLife installs carry PRODUCT_LINE=kinlife next to scripts/.
# Also refuse when the marker is missing but scripts/kin_memory.py defines get_ambush.
# Dot-source this file, then call:
#   Get-EchoBloomDataDir
#   Get-ProductLine -DataDir <path>
#   Test-HouseFingerprint -DataDir <path>
#   Assert-NotKinLifeInstall -DataDir <path>          # throws / exits for install+deploy
#   Assert-NotKinLifeUninstall -DataDir <path>        # unless $env:KINLIFE_UNINSTALL=1
#   Write-ProductLine -DataDir <path> -Line echo|kinlife

function Get-EchoBloomDataDir {
    if ($env:ECHO_BLOOM_DATA_DIR -and $env:ECHO_BLOOM_DATA_DIR.Trim()) {
        return $env:ECHO_BLOOM_DATA_DIR.Trim()
    }
    return (Join-Path $env:USERPROFILE '.local\share\echo_bloom')
}

function Get-ProductLine {
    param([string]$DataDir)
    if (-not $DataDir) { return '' }
    $f = Join-Path $DataDir 'PRODUCT_LINE'
    if (-not (Test-Path -LiteralPath $f)) { return '' }
    $raw = Get-Content -LiteralPath $f -ErrorAction SilentlyContinue
    foreach ($line in $raw) {
        $t = ([string]$line).Trim()
        if (-not $t) { continue }
        if ($t.StartsWith('#')) { continue }
        $tok = ($t -split '\s+')[0].ToLowerInvariant()
        return $tok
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
    $line = Get-ProductLine -DataDir $DataDir
    if ($line -eq 'kinlife') {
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
    $line = Get-ProductLine -DataDir $DataDir
    if ($line -eq 'kinlife') {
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
    if (-not (Test-Path -LiteralPath $DataDir)) {
        New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
    }
    Set-Content -LiteralPath (Join-Path $DataDir 'PRODUCT_LINE') -Value $Line -Encoding ascii
}
