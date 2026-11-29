; EchoBloomSetup.nsi — NSIS self-extracting launcher for Echo Bloom's
; PowerShell WinForms installer (install_wizard.ps1).
;
; Built by windows_installer/build.py (--backend nsis).
; Runs in SilentInstall mode so the user goes straight into Echo Bloom's own
; 5-page dark-themed WinForms wizard (including Page 2: "WHAT THIS INSTALLS")
; without clicking through a redundant outer NSIS wizard first.

Unicode True

!include "build/version_autogen.nsh"

Name "Echo Bloom"
OutFile "${EB_OUTFILE}"
Icon "build/echo_bloom.ico"

; Strictly per-user (never prompt for UAC Administrator elevation)
RequestExecutionLevel user

; Skip outer NSIS pages so Echo Bloom's own WinForms transparency wizard opens
; immediately on double-click.
SilentInstall silent
AutoCloseWindow true
ShowInstDetails nevershow
CRCCheck on

; PE Version Information (read from version.py by build.py)
VIProductVersion "${EB_VI_VERSION}"
VIFileVersion "${EB_VI_VERSION}"
VIAddVersionKey /LANG=1033 "ProductName"      "Echo Bloom"
VIAddVersionKey /LANG=1033 "CompanyName"      "Donald Mellinger (EverySynthetic)"
VIAddVersionKey /LANG=1033 "FileDescription"  "Echo Bloom Setup"
VIAddVersionKey /LANG=1033 "FileVersion"      "${EB_VERSION_STR}"
VIAddVersionKey /LANG=1033 "ProductVersion"   "${EB_VERSION_STR}"
VIAddVersionKey /LANG=1033 "InternalName"     "EchoBloomSetup"
VIAddVersionKey /LANG=1033 "OriginalFilename" "EchoBloomSetup.exe"
VIAddVersionKey /LANG=1033 "LegalCopyright"   "Copyright (c) 2026 Donald Mellinger (EverySynthetic)"

Section "Main"
    InitPluginsDir
    SetOutPath "$PLUGINSDIR"

    ; Extract staged PowerShell scripts (install_wizard.ps1 includes UTF-8 BOM
    ; so Windows PowerShell 5.1 -File parses UTF-8 box-drawing chars cleanly).
    File "build/install_wizard.ps1"
    File "build/open_echo_bloom.ps1"
    File "build/uninstall.ps1"
    File "build/echo_bloom.ico"

    ; Execute install_wizard.ps1 using the exact System32 PowerShell path and
    ; flags (-STA prevents install_wizard.ps1 from respawning itself).
    ExecWait '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File "$PLUGINSDIR\install_wizard.ps1"' $0

    ; If the user completed installation (HKCU Uninstall key exists), stamp
    ; DisplayVersion from version.py without leaving any key behind on cancel.
    ReadRegStr $1 HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\EchoBloom" "DisplayName"
    StrCmp $1 "" done_reg
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\EchoBloom" "DisplayVersion" "${EB_VERSION_STR}"
done_reg:

    SetOutPath "$TEMP"
    SetErrorLevel $0
SectionEnd
