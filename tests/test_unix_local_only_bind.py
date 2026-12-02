"""Linux and macOS: new installs listen on this computer only (127.0.0.1).

2026-11-30, after the Windows fix (tests/test_windows_local_only_bind.py): install.sh's systemd
unit and launchd plist, the manual-start lines, start.sh, README and setup.py all started the
server with --host 0.0.0.0, so anyone on the same network could reach the login page. This is
hardening, not an emergency: a first-run password claim from anywhere but this machine already
needs the setup code (main.py setup_password, is_local_request treats proxy headers as remote).
Don's call (2026-11-30): fix Linux and Mac as well.

Phones and other devices get in through the installer's Cloudflare choice (connects to
localhost) or its Tailscale choice, which now runs `tailscale serve` to carry traffic to
localhost. An update never changes an existing install's bind by itself (someone may use it from
another device on purpose); it says so and `--local-only` does it, keeping a copy of the old file.
"""
import os, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_install_update import Box  # noqa: E402

INSTALL = (ROOT / "install.sh").read_text(encoding="utf-8")


def function_body(text, name):
    m = re.search(r"^" + re.escape(name) + r"\(\) \{\n.*?^\}\n", text, re.S | re.M)
    assert m, name + " not found"
    return m.group(0)


class InstallShSource(unittest.TestCase):
    def test_install_sh_never_names_0_0_0_0(self):
        self.assertNotIn("0.0.0.0", INSTALL)

    def test_service_files_name_127_0_0_1(self):
        body = function_body(INSTALL, "install_service")
        self.assertIn("<string>--host</string><string>127.0.0.1</string>", body)          # launchd
        self.assertRegex(body, r"ExecStart=.*uvicorn main:app --host 127\.0\.0\.1 --port \$\{PORT\}")  # systemd

    def test_every_uvicorn_start_line_in_install_sh_is_local(self):
        lines = re.findall(r"uvicorn main:app[^\n]*", INSTALL)
        self.assertGreaterEqual(len(lines), 3)
        for ln in lines:
            self.assertIn("--host 127.0.0.1", ln, ln)

    def test_tailscale_choice_carries_traffic_to_localhost(self):
        body = function_body(INSTALL, "setup_tailscale")
        serve = body.find("tailscale serve --bg --http=\"${PORT}\" \"http://127.0.0.1:${PORT}\"")
        self.assertGreater(serve, 0, "Tailscale option must forward to localhost now that the app is not on the network")
        self.assertLess(serve, body.find("reachable on your Tailscale network"))
        self.assertIn("sudo tailscale serve --bg --http=${PORT} http://127.0.0.1:${PORT}", body)  # the fallback to tell the user


class RemoteAccessStep(unittest.TestCase):
    def test_step_6_does_not_say_the_network_can_reach_it(self):
        # found in the Debian VM run (2026-11-30): the page said "on this network" after the bind became localhost
        self.assertIn("you can only talk to it from this computer.", INSTALL)
        self.assertNotIn("you can only talk to them when you're on this network", INSTALL)


class OtherFiles(unittest.TestCase):
    def test_start_readme_setup_and_main_docs_are_local(self):
        for name in ("start.sh", "README.md", "setup.py", "main.py"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"uvicorn main:app --host 0\.0\.0\.0", name)
            self.assertRegex(text, r"uvicorn main:app --host 127\.0\.0\.1 --port 8090", name)


class Migration(unittest.TestCase):
    """an install made before this fix"""
    UNIT = ("[Service]\nWorkingDirectory=/x\nExecStart=/usr/bin/python3 -m uvicorn main:app --host 0.0.0.0 --port 8090\nRestart=on-failure\n")

    def setUp(self):
        self.b = Box(); self.addCleanup(self.b.cleanup)
        self.unit = self.b.home / ".config/systemd/user/echo_bloom.service"
        self.unit.parent.mkdir(parents=True, exist_ok=True)

    def test_update_does_not_change_the_bind_but_says_so_and_how(self):
        self.unit.write_text(self.UNIT); self.b.release()
        rc, out = self.b.run("--yes", active="echo_bloom")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.unit.read_text(), self.UNIT)               # a LAN user is not cut off by an update
        self.assertFalse(Path(str(self.unit) + ".bak-before-localhost").exists())
        self.assertIn("still answers to your whole network", out); self.assertIn("--local-only", out)
        self.assertNotIn("daemon-reload", self.b.calls())

    def test_update_on_a_local_unit_says_nothing_about_it(self):
        self.unit.write_text(self.UNIT.replace("0.0.0.0", "127.0.0.1")); self.b.release()
        rc, out = self.b.run("--yes", active="echo_bloom")
        self.assertEqual(rc, 0, out); self.assertNotIn("whole network", out)

    def test_local_only_flag_moves_the_service_and_keeps_a_copy(self):
        self.unit.write_text(self.UNIT)
        rc, out = self.b.run("--local-only", active="echo_bloom")
        self.assertEqual(rc, 0, out)
        text = self.unit.read_text()
        self.assertIn("--host 127.0.0.1 --port 8090", text); self.assertNotIn("0.0.0.0", text)
        self.assertEqual(text.count("\n"), self.UNIT.count("\n"))       # nothing else in the file moved
        self.assertEqual(Path(str(self.unit) + ".bak-before-localhost").read_text(), self.UNIT)
        self.assertIn("answers on this computer only", out); self.assertIn("bak-before-localhost", out)
        calls = self.b.calls()
        self.assertIn("daemon-reload", calls)
        self.assertLess(calls.index("daemon-reload"), calls.index("restart echo_bloom"))   # restart picks up the new file
        self.assertNotIn("SUDO CALLED", calls)
        self.assertFalse(any(w in out for w in ("Update now", "Model")))                # it does nothing but this

    def test_local_only_on_an_already_local_unit_changes_nothing(self):
        self.unit.write_text(self.UNIT.replace("0.0.0.0", "127.0.0.1"))
        rc, out = self.b.run("--local-only", active="echo_bloom")
        self.assertEqual(rc, 0, out); self.assertIn("already answers on this computer only", out)
        self.assertFalse(Path(str(self.unit) + ".bak-before-localhost").exists()); self.assertNotIn("daemon-reload", self.b.calls())

    def test_a_tailscale_user_is_told_the_one_command_and_nothing_runs_with_sudo(self):
        self.unit.write_text(self.UNIT)
        ts = self.b.stubs / "tailscale"; ts.write_text('#!/bin/bash\n[ "$1" = ip ] && echo 100.64.0.7\nexit 0\n'); ts.chmod(0o755)
        rc, out = self.b.run("--local-only", active="echo_bloom")
        self.assertEqual(rc, 0, out)
        self.assertIn("sudo tailscale serve --bg --http=8090 http://127.0.0.1:8090", out)
        self.assertNotIn("SUDO CALLED", self.b.calls())

    def test_macos_plist_is_rewritten_and_reloaded(self):
        # run the real function with IS_MACOS=true and a stub launchctl; the plist format is the one install_service writes
        d = Path(tempfile.mkdtemp(prefix="eb_plist_")); self.addCleanup(shutil.rmtree, d, True)
        plist = d / "LaunchAgents" / "com.example.app.plist"; plist.parent.mkdir()
        plist.write_text("<array>\n<string>--host</string><string>0.0.0.0</string>\n<string>--port</string><string>8090</string>\n</array>\n")
        script = (
            "ok(){ echo \"OK $*\"; }; warn(){ echo \"WARN $*\"; }; info(){ echo \"INFO $*\"; }\n"
            f"IS_MACOS=true; LAUNCHD_DIR='{plist.parent}'; LAUNCHD_PREFIX=com.example; PORT=8090\n"
            "launchctl_load(){ echo \"LOADED $1\"; }\n"
            + function_body(INSTALL, "_eb_service_file") + function_body(INSTALL, "_eb_localize_service") + "\n_eb_localize_service\n")
        r = subprocess.run(["bash", "-c", script, "install.sh"], capture_output=True, text=True, env=dict(os.environ, PATH="/usr/bin:/bin"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("<string>--host</string><string>127.0.0.1</string>", plist.read_text()); self.assertNotIn("0.0.0.0", plist.read_text())
        self.assertIn("LOADED " + str(plist), r.stdout)
        self.assertTrue((plist.parent / "com.example.app.plist.bak-before-localhost").exists())


class LaunchdPath(unittest.TestCase):
    """Mac, found by reading install.sh (2026-11-30): launchd starts an agent with only
    /usr/bin:/bin:/usr/sbin:/sbin, so ollama and Homebrew tools were not found when the app or a
    Kin job spawned them. Every plist now sets PATH."""
    WANT = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"

    def test_the_path_constant(self):
        self.assertIn('LAUNCHD_PATH="' + self.WANT + '"', INSTALL)

    def test_every_plist_environment_block_sets_it(self):
        blocks = re.findall(r"<key>EnvironmentVariables</key>\n\s*<dict>(.*?)</dict>", INSTALL, re.S)
        self.assertEqual(len(blocks), 4)                       # app, continuous agents, bedtime, reflect
        for b in blocks:
            self.assertIn("<key>PATH</key><string>${LAUNCHD_PATH}</string>", b)

    def test_the_app_plist_as_written_has_the_path_and_homebrew_first(self):
        d = Path(tempfile.mkdtemp(prefix="eb_plist_")); self.addCleanup(shutil.rmtree, d, True)
        script = (
            "ok(){ :; }; warn(){ :; }; info(){ :; }\n"
            f"IS_MACOS=true; export HOME='{d}'; LAUNCHD_DIR='{d}'; LAUNCHD_LOG_DIR='{d}/logs'; LAUNCHD_PREFIX=com.example; PORT=8090; APP_DIR=/x\n"
            + re.search(r"^LAUNCHD_PATH=.*$", INSTALL, re.M).group(0) + "\n"
            "_real_python(){ echo /usr/bin/python3; }; launchctl_load(){ return 0; }\n"
            + function_body(INSTALL, "_mac_login_xml") + "\n" + function_body(INSTALL, "_mac_write_launchers") + "\n"
            + function_body(INSTALL, "install_service") + "\ninstall_service\n")
        r = subprocess.run(["bash", "-c", script, "install.sh"], capture_output=True, text=True, env=dict(os.environ, PATH="/usr/bin:/bin"))
        self.assertEqual(r.returncode, 0, r.stderr)
        text = (d / "com.example.app.plist").read_text()
        self.assertIn("<key>PATH</key><string>" + self.WANT + "</string>", text)
        self.assertIn("<key>PYTHONUNBUFFERED</key><string>1</string>", text)       # the old setting is kept


class ReleaseNotes(unittest.TestCase):
    """1.3.6.5 says the bind change reaches Mac and Linux too, and how an existing install switches"""
    def test_changelog_md_names_all_three_systems_in_its_bold_line_and_the_flag(self):
        md = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        m = re.search(r"^## 1\.3\.6\.5\n\n\*\*(.+?)\*\*", md, re.M)
        self.assertTrue(m); self.assertIn("Windows, Mac and Linux", m.group(1))
        self.assertIn("--local-only", md); self.assertIn("bak-before-localhost", md)

    def test_about_line_is_not_windows_only(self):
        sys.path.insert(0, str(ROOT)); import version
        line = dict(version.CHANGELOG)["1.3.6.5"]
        self.assertIn("Windows, Mac and Linux", line); self.assertIn("--local-only", line)


if __name__ == "__main__":
    unittest.main()
