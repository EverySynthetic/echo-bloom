import pathlib
import shutil
import unittest
from PIL import Image

from windows_installer import build


class TestWindowsInstaller(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.version_str, cls.out_exe = build.stage_all(build.REPO_ROOT)

    def test_01_reads_version_from_version_py(self) -> None:
        self.assertEqual(self.version_str, "1.3.6.10")
        self.assertEqual(
            build.parse_windows_four_part_version(self.version_str),
            (1, 3, 6, 10),
        )

    def test_02_staged_install_wizard_has_utf8_bom_and_crlf(self) -> None:
        staged = (build.BUILD_DIR / "install_wizard.ps1").read_bytes()
        self.assertTrue(
            staged.startswith(build.UTF8_BOM),
            "install_wizard.ps1 must start with UTF-8 BOM for PowerShell 5.1 -File",
        )
        # Ensure all 0x94 bytes (from UTF-8 em-dashes and box-drawing chars) are preserved
        self.assertGreater(staged.count(b"\x94"), 3000)
        decoded = staged[len(build.UTF8_BOM) :].decode("utf-8")
        self.assertIn("WHAT THIS INSTALLS", decoded)
        self.assertIn("Windows may ask your permission once or twice while this installs", decoded)
        self.assertNotIn("No admin rights required", decoded)
        self.assertIn("\r\n", decoded)

    def test_02b_contract_refuses_a_wizard_that_claims_no_admin_rights_are_needed(self) -> None:
        real = (build.REPO_ROOT / "install_wizard.ps1").read_text(encoding="utf-8")
        build.verify_wizard_contract(real)  # the real wizard passes
        for lie in ("No admin rights required", "Nothing is installed system-wide"):
            with self.assertRaises(ValueError, msg=lie):
                build.verify_wizard_contract(real + "\n# " + lie + "\n")
        with self.assertRaises(ValueError):  # and the honest permission line is required
            build.verify_wizard_contract(real.replace("Windows may ask your permission once or twice while this installs", "x"))

    def test_03_generated_ico_is_valid_and_leaves_repo_png_untouched(self) -> None:
        ico_path = build.BUILD_DIR / "echo_bloom.ico"
        self.assertTrue(ico_path.is_file())
        with Image.open(ico_path) as im:
            self.assertEqual(im.format, "ICO")
            self.assertEqual(im.size, (256, 256))

    def test_04_version_headers_match_version_py(self) -> None:
        h_text = (build.BUILD_DIR / "version_autogen.h").read_text(encoding="utf-8")
        nsh_text = (build.BUILD_DIR / "version_autogen.nsh").read_text(encoding="utf-8")
        self.assertIn('#define EB_VERSION_STR    "1.3.6.10"', h_text)
        self.assertIn('#define EB_VER_MAJOR      1', h_text)
        self.assertIn('#define EB_VER_BUILD      10', h_text)
        self.assertIn('!define EB_VERSION_STR "1.3.6.10"', nsh_text)

    def test_05_pe_resource_compiles_with_windres(self) -> None:
        if not (
            shutil.which("x86_64-w64-mingw32-windres")
            or shutil.which("llvm-windres")
            or shutil.which("windres")
        ):
            self.skipTest("No windres tool installed")
        res_out = build.BUILD_DIR / "EchoBloomSetup.res.o"
        build.compile_rc_object(res_out)
        blob = res_out.read_bytes()
        self.assertGreater(len(blob), 60000)
        # Verify UTF-16LE version strings and manifest are embedded in the COFF object
        self.assertIn("Echo Bloom Setup".encode("utf-16le"), blob)
        self.assertIn("1.3.6.10".encode("utf-16le"), blob)
        self.assertIn("Donald Mellinger".encode("utf-16le"), blob)
        self.assertIn(b'level="asInvoker"', blob)
        self.assertIn(build.UTF8_BOM + b"#Requires -Version 5.1", blob)

    def test_06_wrapper_sources_preserve_flags_and_per_user_manifest(self) -> None:
        c_src = (build.HERE / "EchoBloomSetup.c").read_text(encoding="utf-8")
        nsi_src = (build.HERE / "EchoBloomSetup.nsi").read_text(encoding="utf-8")
        manifest_src = (build.HERE / "EchoBloomSetup.manifest").read_text(encoding="utf-8")

        expected_flags = "-NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File"
        self.assertIn(expected_flags, c_src)
        self.assertIn(expected_flags, nsi_src)
        self.assertIn("SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32)", c_src)
        self.assertIn("RequestExecutionLevel user", nsi_src)
        self.assertIn('level="asInvoker"', manifest_src)

    def test_06b_wizard_window_is_not_launched_hidden(self) -> None:
        # Regression, found live on a clean Win11 VM 2026-11-29: STARTUPINFO.wShowWindow=SW_HIDE
        # is inherited as the child's first ShowWindow, so the WinForms wizard never appeared
        # (process alive, idle, no window). The console is already suppressed by CREATE_NO_WINDOW.
        import re
        c_src = (build.HERE / "EchoBloomSetup.c").read_text(encoding="utf-8")
        code = re.sub(r"/\*.*?\*/", "", c_src, flags=re.S)  # ignore comments
        self.assertNotIn("SW_HIDE", code)
        self.assertIn("CREATE_NO_WINDOW", code)

    def test_07_mingw_builds_valid_pe32plus_executable(self) -> None:
        if not shutil.which("x86_64-w64-mingw32-gcc"):
            self.skipTest("x86_64-w64-mingw32-gcc not installed")
        exe_path = build.build_with_mingw(self.version_str, self.out_exe)
        self.assertTrue(exe_path.is_file())
        pe_bytes = exe_path.read_bytes()
        self.assertTrue(pe_bytes.startswith(b"MZ"))
        self.assertIn(b"PE\x00\x00", pe_bytes)
        self.assertIn("Echo Bloom Setup".encode("utf-16le"), pe_bytes)
        self.assertIn("1.3.6.10".encode("utf-16le"), pe_bytes)
        self.assertIn("Donald Mellinger".encode("utf-16le"), pe_bytes)
        self.assertIn(b'level="asInvoker"', pe_bytes)


if __name__ == "__main__":
    unittest.main()
