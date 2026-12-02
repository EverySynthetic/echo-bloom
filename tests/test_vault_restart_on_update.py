"""An update that changes vault_server.py must leave the NEW vault running (E2 release item, 2026-12-01).

If the old process keeps running, the new /export and /forget answer 404 until the next reboot and the
"What it remembers" buttons fail with no explanation.
  - Linux/macOS: install.sh's update path restarts the vault unit if it is running, AFTER the new
    scripts are in place.
  - Windows: the wizard's update kills every process whose command line contains echo_bloom (the vault
    server's does) BEFORE it copies the new scripts, so no old vault survives.
"""
import fnmatch, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_install_update import Box, sh  # noqa: E402


class LinuxUpdate(unittest.TestCase):
    def setUp(self):
        self.b = Box(); self.addCleanup(self.b.cleanup)
        # the stub systemctl also records what the deployed vault_server.py says at the moment of a vault restart
        dst = self.b.home / ".local/share/echo_bloom/scripts/vault_server.py"
        stub = self.b.stubs / "systemctl"
        body = stub.read_text().replace(
            'case "$*" in *"is-active"*)',
            f'case "$*" in *"restart echo_bloom_vault"*) echo "VAULT_AT_RESTART: $(cat {dst} 2>/dev/null)" >> {self.b.log};; esac\ncase "$*" in *"is-active"*)', 1)
        stub.write_text(body)

    def release_vault(self, text):
        self.b.write(self.b.work, "scripts/vault_server.py", text)
        self.b.release()

    def test_a_running_vault_is_restarted_after_the_new_file_is_in_place(self):
        self.release_vault("VERSION_OF_VAULT = 'new'\n")
        rc, out = self.b.run("--yes", active="echo_bloom,echo_bloom_vault")
        self.assertEqual(rc, 0, out)
        calls = self.b.calls()
        self.assertIn("systemctl --user restart echo_bloom_vault", calls)
        self.assertIn("VAULT_AT_RESTART: VERSION_OF_VAULT = 'new'", calls)       # new code was already deployed

    def test_a_vault_that_is_not_running_is_left_alone(self):
        self.release_vault("VERSION_OF_VAULT = 'new'\n")
        rc, out = self.b.run("--yes", active="echo_bloom")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("restart echo_bloom_vault", self.b.calls())


class WindowsWizard(unittest.TestCase):
    def setUp(self):
        self.src = (ROOT / "install_wizard.ps1").read_text()

    def test_the_kill_list_matches_the_vault_servers_command_line(self):
        m = re.search(r"\$_\.CommandLine -like '\*echo_bloom\*'", self.src)
        self.assertTrue(m, "wizard no longer stops processes running from the echo_bloom folders")
        vault_cmd = r'python.exe C:\Users\a\.local\share\echo_bloom\scripts\vault_server.py --port 8765'
        self.assertTrue(fnmatch.fnmatchcase(vault_cmd.lower(), "*echo_bloom*"))

    def test_old_processes_are_stopped_before_the_new_scripts_are_copied(self):
        kill = self.src.index("-like '*echo_bloom*'")
        copy = self.src.index('Copy-Item "$scriptsSrc\\*" $scriptsDst')
        self.assertLess(kill, copy)


if __name__ == "__main__":
    unittest.main()
