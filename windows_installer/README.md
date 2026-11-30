# Echo Bloom Windows Installer (`EchoBloomSetup.exe`)

Signable Windows x86_64 installer wrapper for Echo Bloom's 5-page dark-themed
PowerShell WinForms installer (`install_wizard.ps1`).

## What It Does
- **Reads `VERSION` dynamically from `../version.py`** (`1.3.6.4`) at build time and embeds it into the PE `VS_VERSION_INFO` resource (`FileVersion`, `ProductVersion`, `CompanyName: Donald Mellinger (EverySynthetic)`, `ProductName: Echo Bloom`) and `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\EchoBloom\DisplayVersion`.
- **Requests `asInvoker` (`user`) execution level** via `EchoBloomSetup.manifest` (`RequestExecutionLevel user` in NSIS) — never triggers a UAC Administrator prompt, so the exe itself never asks. The tools it installs can: Page 2 of the wizard says Windows may ask permission once or twice (Python's installer, a Microsoft runtime for the voice) and to choose Yes. `build.py` refuses a wizard that goes back to claiming no admin rights are needed.
- **Preserves the 5-page WinForms transparency wizard (`install_wizard.ps1`) unchanged**, including Page 2 (`WHAT THIS INSTALLS`) before anything is downloaded or written.
- **Prepends a UTF-8 BOM (`\xEF\xBB\xBF`) + CRLF to the staged `install_wizard.ps1`** so Windows PowerShell 5.1 (`-File`) parses all UTF-8 box-drawing (`─`), geometric (`■`, `○`), arrow (`→`, `←`), and em-dash (`—`) characters as UTF-8 instead of Windows-1252 smart quotes.
- **Repairs the `IHDR` `color_type` header on `static/icons/icon-512.png` in memory** at build time to generate a 7-size Windows icon (`echo_bloom.ico`: `16x16` through `256x256`) and seeds `%LOCALAPPDATA%\EchoBloom\static\icons\echo_bloom.ico` after installation so shortcuts and Windows `Installed apps` show the Echo Bloom icon.

---

## Prerequisite Packages on Arch Linux (Frosty)

### 1. Compiler Backend (pick one — `build.py` supports both)
- **Option A (Recommended — Official Arch `extra` repo, MinGW-w64 native PE wrapper):**
  ```bash
  sudo pacman -S mingw-w64-gcc
  ```
- **Option B (Alternative — AUR, NSIS `makensis` script wrapper):**
  ```bash
  paru -S nsis
  ```

### 2. Azure Artifact Signing / Trusted Signing on Linux (when ready to sign)
- **`jsign` (Recommended for Azure Artifact Signing / Trusted Signing on Linux — talks directly to `*.codesigning.azure.net` over REST without Windows `signtool.exe`):**
  ```bash
  paru -S jsign
  # Plus azure-cli if using `az account get-access-token`:
  sudo pacman -S azure-cli
  ```
- **`osslsigncode` (For PKCS#11 / PEM / PFX Authenticode verification and signing):**
  ```bash
  paru -S osslsigncode
  ```

---

## Building `EchoBloomSetup.exe`

```bash
# Stage scripts, generate .ico & headers, and verify COFF resources (works now with llvm-windres):
python3 windows_installer/build.py --stage-only

# Build unsigned EchoBloomSetup.exe (auto-detects mingw-w64-gcc or makensis):
python3 windows_installer/build.py

# Or explicitly pick a backend:
python3 windows_installer/build.py --backend mingw
python3 windows_installer/build.py --backend nsis
```

Outputs:
- `windows_installer/dist/EchoBloomSetup.exe`
- `windows_installer/dist/EchoBloomSetup-1.3.6.4.exe`

---

## Signing with Azure Artifact Signing (for Don / Claude — do not run until approved)

Using `jsign` against Don's Azure Artifact Signing (Trusted Signing) endpoint:
```bash
TOKEN="$(az account get-access-token --resource https://codesigning.azure.net --query accessToken -o tsv)"

jsign \
  --storetype TRUSTEDSIGNING \
  --keystore "<region>.codesigning.azure.net" \
  --storepass "$TOKEN" \
  --alias "<CodeSigningAccountName>/<CertificateProfileName>" \
  --tsaurl "http://timestamp.acs.microsoft.com" \
  --alg SHA-256 \
  --name "Echo Bloom" \
  --url "https://everysynthetic.org" \
  windows_installer/dist/EchoBloomSetup.exe
```

Verify the Authenticode signature and timestamp on Linux:
```bash
osslsigncode verify windows_installer/dist/EchoBloomSetup.exe
```

---

## Running Automated Tests on Linux

```bash
python3 -m unittest discover -s windows_installer -v
```
- **The server listens on this computer only** (`--host 127.0.0.1`, in the wizard's launcher and in `install.ps1`). Other devices reach it through the Cloudflare step (page 5), which connects to localhost. Sharing it on a trusted network means editing `--host` in `launch_server.vbs` by hand; reinstalling puts it back. `tests/test_windows_local_only_bind.py`.
