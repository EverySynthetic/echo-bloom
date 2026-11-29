# Echo Bloom product-line guard (2026-11-29).
# KinLife installs carry PRODUCT_LINE=kinlife next to scripts/.
# Dot-source this file, then call:
#   Get-EchoBloomDataDir
#   Get-ProductLine -DataDir <path>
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
}

function Assert-NotKinLifeUninstall {
    param([string]$DataDir)
    $line = Get-ProductLine -DataDir $DataDir
    if ($line -eq 'kinlife' -and $env:KINLIFE_UNINSTALL -ne '1') {
        Write-Host ''
        Write-Host "  This is a KinLife install. Echo Bloom's uninstaller will not touch it." -ForegroundColor Red
        Write-Host "  (PRODUCT_LINE=kinlife in $DataDir)" -ForegroundColor DarkGray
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
