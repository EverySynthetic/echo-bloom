/*
 * EchoBloomSetup.c — Native Win32 x86_64 GUI wrapper for Echo Bloom's
 * PowerShell WinForms installer (install_wizard.ps1).
 *
 * Design principles:
 *   1. Per-user only ("asInvoker" manifest — no UAC elevation prompt).
 *   2. Preserves Echo Bloom's 5-page dark-themed WinForms wizard and its
 *      Page 2 "WHAT THIS INSTALLS" transparency screen unchanged.
 *   3. Extracts install_wizard.ps1 with a UTF-8 BOM (\xEF\xBB\xBF) so Windows
 *      PowerShell 5.1 (-File) parses UTF-8 box-drawing & arrow characters as
 *      UTF-8 rather than Windows-1252 smart quotes.
 *   4. Hardened against Downloads-folder DLL sideloading and CWD binary
 *      planting via SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32),
 *      explicit GetSystemDirectoryW path resolution for powershell.exe, and
 *      reparse-point (junction/symlink) refusal on the staging directory.
 */

#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <shellapi.h>
#include <wchar.h>

#include "resource_ids.h"
#include "build/version_autogen.h"

#ifndef LOAD_LIBRARY_SEARCH_SYSTEM32
#define LOAD_LIBRARY_SEARCH_SYSTEM32 0x00000800
#endif

#define UNINSTALL_REG_KEY L"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\EchoBloom"

static void ShowErrorBox(const wchar_t *msg) {
    MessageBoxW(
        NULL,
        msg,
        L"Echo Bloom Setup",
        MB_OK | MB_ICONERROR | MB_SETFOREGROUND
    );
}

static BOOL IsReparsePoint(const wchar_t *path) {
    DWORD attr = GetFileAttributesW(path);
    if (attr == INVALID_FILE_ATTRIBUTES) {
        return FALSE;
    }
    return (attr & FILE_ATTRIBUTE_REPARSE_POINT) != 0;
}

static BOOL ExtractResourceToFile(
    HINSTANCE hInst,
    int resourceId,
    const wchar_t *destPath
) {
    HRSRC hRes = FindResourceW(hInst, MAKEINTRESOURCEW(resourceId), MAKEINTRESOURCEW(RT_RCDATA));
    if (!hRes) return FALSE;

    HGLOBAL hLoaded = LoadResource(hInst, hRes);
    if (!hLoaded) return FALSE;

    DWORD size = SizeofResource(hInst, hRes);
    const unsigned char *data = (const unsigned char *)LockResource(hLoaded);
    if (!data && size > 0) return FALSE;

    if (IsReparsePoint(destPath)) {
        return FALSE;
    }

    HANDLE hFile = CreateFileW(
        destPath,
        GENERIC_WRITE,
        0,
        NULL,
        CREATE_ALWAYS,
        FILE_ATTRIBUTE_NORMAL,
        NULL
    );
    if (hFile == INVALID_HANDLE_VALUE) {
        return FALSE;
    }

    DWORD written = 0;
    BOOL ok = TRUE;

    if (size > 0) {
        if (!WriteFile(hFile, data, size, &written, NULL) || written != size) {
            ok = FALSE;
        }
    }

    CloseHandle(hFile);
    return ok;
}

static void StampUninstallVersionIfInstalled(void) {
    HKEY hKey = NULL;
    /* Only open if install_wizard.ps1 actually registered the Uninstall key
       (so cancelling the wizard leaves zero registry footprint). */
    LONG rc = RegOpenKeyExW(
        HKEY_CURRENT_USER,
        UNINSTALL_REG_KEY,
        0,
        KEY_QUERY_VALUE | KEY_SET_VALUE,
        &hKey
    );
    if (rc == ERROR_SUCCESS && hKey != NULL) {
        const wchar_t *ver = EB_VERSION_WSTR;
        DWORD cb = (DWORD)((wcslen(ver) + 1) * sizeof(wchar_t));
        RegSetValueExW(hKey, L"DisplayVersion", 0, REG_SZ, (const BYTE *)ver, cb);
        RegCloseKey(hKey);
    }
}

static BOOL BuildPowerShellPath(wchar_t *outBuf, size_t cchBuf) {
    wchar_t sysDir[MAX_PATH];
    UINT n = GetSystemDirectoryW(sysDir, MAX_PATH);
    if (n == 0 || n >= MAX_PATH) {
        return FALSE;
    }
    int written = _snwprintf(
        outBuf,
        cchBuf,
        L"%s\\WindowsPowerShell\\v1.0\\powershell.exe",
        sysDir
    );
    return (written > 0 && (size_t)written < cchBuf);
}

static BOOL CreateStagingDirectory(wchar_t *outDir, size_t cchDir) {
    wchar_t baseDir[MAX_PATH];
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", baseDir, MAX_PATH);
    if (n > 0 && n < MAX_PATH) {
        wchar_t ebRoot[MAX_PATH];
        _snwprintf(ebRoot, MAX_PATH, L"%s\\EchoBloom", baseDir);
        CreateDirectoryW(ebRoot, NULL);
        if (!IsReparsePoint(ebRoot)) {
            _snwprintf(
                outDir,
                cchDir,
                L"%s\\.setup-staging-%lu-%lu",
                ebRoot,
                (unsigned long)GetCurrentProcessId(),
                (unsigned long)GetTickCount()
            );
            if (CreateDirectoryW(outDir, NULL) && !IsReparsePoint(outDir)) {
                return TRUE;
            }
        }
    }

    wchar_t tempRoot[MAX_PATH];
    DWORD t = GetTempPathW(MAX_PATH, tempRoot);
    if (t == 0 || t >= MAX_PATH) {
        return FALSE;
    }
    _snwprintf(
        outDir,
        cchDir,
        L"%sEchoBloomSetup-%lu-%lu",
        tempRoot,
        (unsigned long)GetCurrentProcessId(),
        (unsigned long)GetTickCount()
    );
    if (!CreateDirectoryW(outDir, NULL) || IsReparsePoint(outDir)) {
        return FALSE;
    }
    return TRUE;
}

int WINAPI wWinMain(
    HINSTANCE hInstance,
    HINSTANCE hPrevInstance,
    LPWSTR lpCmdLine,
    int nCmdShow
) {
    (void)hPrevInstance;
    (void)lpCmdLine;
    (void)nCmdShow;

    /* Mitigate Downloads-folder DLL sideloading before any delayed loads. */
    SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32);

    BOOL modeUninstall = FALSE;
    BOOL modeAll = FALSE;
    int argc = 0;
    LPWSTR *argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (argv) {
        for (int i = 1; i < argc; i++) {
            if (_wcsicmp(argv[i], L"/Uninstall") == 0 ||
                _wcsicmp(argv[i], L"--uninstall") == 0 ||
                _wcsicmp(argv[i], L"-Uninstall") == 0) {
                modeUninstall = TRUE;
            } else if (_wcsicmp(argv[i], L"/All") == 0 ||
                       _wcsicmp(argv[i], L"--all") == 0 ||
                       _wcsicmp(argv[i], L"-All") == 0) {
                modeAll = TRUE;
            }
        }
        LocalFree(argv);
    }

    wchar_t psExe[MAX_PATH];
    if (!BuildPowerShellPath(psExe, MAX_PATH)) {
        ShowErrorBox(L"Could not locate Windows PowerShell in System32.");
        return 1;
    }

    wchar_t stageDir[MAX_PATH];
    if (!CreateStagingDirectory(stageDir, MAX_PATH)) {
        ShowErrorBox(L"Could not create a private temporary folder for Echo Bloom Setup.");
        return 1;
    }

    wchar_t wizardPath[MAX_PATH];
    wchar_t launcherPath[MAX_PATH];
    wchar_t uninstallPath[MAX_PATH];
    _snwprintf(wizardPath, MAX_PATH, L"%s\\install_wizard.ps1", stageDir);
    _snwprintf(launcherPath, MAX_PATH, L"%s\\open_echo_bloom.ps1", stageDir);
    _snwprintf(uninstallPath, MAX_PATH, L"%s\\uninstall.ps1", stageDir);

    BOOL extracted =
        ExtractResourceToFile(hInstance, IDR_INSTALL_WIZARD_PS1, wizardPath) &&
        ExtractResourceToFile(hInstance, IDR_OPEN_ECHO_BLOOM_PS1, launcherPath) &&
        ExtractResourceToFile(hInstance, IDR_UNINSTALL_PS1, uninstallPath);

    if (!extracted) {
        DeleteFileW(wizardPath);
        DeleteFileW(launcherPath);
        DeleteFileW(uninstallPath);
        RemoveDirectoryW(stageDir);
        ShowErrorBox(L"Could not extract Echo Bloom Setup scripts.");
        return 1;
    }

    wchar_t cmdLine[1024];
    if (modeUninstall) {
        _snwprintf(
            cmdLine,
            1024,
            L"\"%s\" -NoProfile -ExecutionPolicy Bypass -File \"%s\" -Yes%s",
            psExe,
            uninstallPath,
            modeAll ? L" -All" : L""
        );
    } else {
        /* Exact PowerShell invocation flags required by install_wizard.ps1:
           -STA ensures current thread is already STA so install_wizard.ps1 runs
           synchronously in this process instead of respawning itself. */
        _snwprintf(
            cmdLine,
            1024,
            L"\"%s\" -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File \"%s\"",
            psExe,
            wizardPath
        );
    }

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);
    /* NOT SW_HIDE for the wizard: wShowWindow is inherited as the child's first ShowWindow,
       so SW_HIDE hid the wizard's own form (found on a clean Win11 VM, 2026-11-29: the
       process ran, idle, with no window). CREATE_NO_WINDOW below already keeps the console away. */
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_SHOWNORMAL;

    DWORD creationFlags = modeUninstall ? 0 : CREATE_NO_WINDOW;

    BOOL started = CreateProcessW(
        psExe,
        cmdLine,
        NULL,
        NULL,
        FALSE,
        creationFlags,
        NULL,
        stageDir,
        &si,
        &pi
    );

    DWORD exitCode = 1;
    if (!started) {
        ShowErrorBox(L"Could not start Windows PowerShell to run the Echo Bloom wizard.");
    } else {
        WaitForSingleObject(pi.hProcess, INFINITE);
        GetExitCodeProcess(pi.hProcess, &exitCode);
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);

        if (!modeUninstall) {
            StampUninstallVersionIfInstalled();
        }
    }

    /* Clean up staged files and directory. */
    DeleteFileW(wizardPath);
    DeleteFileW(launcherPath);
    DeleteFileW(uninstallPath);
    RemoveDirectoryW(stageDir);

    return (int)exitCode;
}
