"""PRODUCT_LINE refuse: KinLife trees are never overwritten by Echo deploy/install.

Scratch-dir canary + mutation. Never touches the live ~/.local/share/echo_bloom.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / "product_line_guard.sh"
DEPLOY = ROOT / "deploy.sh"


def _run(args, env=None, cwd=None):
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
    )


class ProductLineRefuse(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp(prefix="eb_pl_"))
        self.data = self.td / "echo_bloom"
        self.scripts = self.data / "scripts"
        self.scripts.mkdir(parents=True)
        self.canary = self.scripts / "canary_house_only.py"
        self.canary.write_text("# kinlife canary — must not change\n", encoding="utf-8")
        self.canary_bytes = self.canary.read_bytes()
        (self.data / "PRODUCT_LINE").write_text("kinlife\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _env(self, **extra):
        env = os.environ.copy()
        env["ECHO_BLOOM_DATA_DIR"] = str(self.data)
        env["HOME"] = str(self.td / "home")  # keep deploy away from real HOME scripts
        Path(env["HOME"]).mkdir(exist_ok=True)
        env.update(extra)
        return env

    def test_guard_refuses_kinlife(self):
        script = f'''
set -e
. "{GUARD}"
product_line_refuse_kinlife "{self.data}"
'''
        r = _run(["bash", "-c", script])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("KinLife", r.stderr)
        self.assertEqual(self.canary.read_bytes(), self.canary_bytes)

    def test_guard_allows_echo(self):
        (self.data / "PRODUCT_LINE").write_text("echo\n", encoding="utf-8")
        script = f'''
set -e
. "{GUARD}"
product_line_refuse_kinlife "{self.data}"
'''
        r = _run(["bash", "-c", script])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_guard_allows_missing_marker(self):
        """No marker and no house fingerprint → fresh/customer tree, allow."""
        (self.data / "PRODUCT_LINE").unlink()
        script = f'''
set -e
. "{GUARD}"
product_line_refuse_kinlife "{self.data}"
'''
        r = _run(["bash", "-c", script])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_guard_refuses_missing_marker_with_fingerprint(self):
        """Marker gone/missing but kin_memory defines get_ambush → refuse."""
        (self.data / "PRODUCT_LINE").unlink()
        (self.scripts / "kin_memory.py").write_text(
            "# house stub\ndef get_ambush(kin_name, db_path=None, now=None):\n    return None\n",
            encoding="utf-8",
        )
        script = f'''
set -e
. "{GUARD}"
product_line_refuse_kinlife "{self.data}"
'''
        r = _run(["bash", "-c", script])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("KinLife", r.stderr)
        self.assertIn("get_ambush", r.stderr)
        self.assertEqual(self.canary.read_bytes(), self.canary_bytes)

    def test_mutation_fingerprint_remove_allows(self):
        """Mutation: strip get_ambush from kin_memory → allow; put it back → refuse."""
        (self.data / "PRODUCT_LINE").unlink()
        km = self.scripts / "kin_memory.py"
        km.write_text(
            "# house stub\ndef get_ambush(kin_name, db_path=None, now=None):\n    return None\n",
            encoding="utf-8",
        )
        script = f'''
set -e
. "{GUARD}"
product_line_refuse_kinlife "{self.data}"
'''
        r = _run(["bash", "-c", script])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

        # Mutation: rename the def so the fingerprint no longer matches.
        km.write_text(
            "# customer-shaped stub\ndef get_memory(kin_name):\n    return None\n",
            encoding="utf-8",
        )
        script_ok = f'''
set -e
. "{GUARD}"
product_line_refuse_kinlife "{self.data}"
echo ALLOWED
'''
        r2 = _run(["bash", "-c", script_ok])
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("ALLOWED", r2.stdout)

        # Restore fingerprint — must refuse again.
        km.write_text(
            "# house stub\ndef get_ambush(kin_name, db_path=None, now=None):\n    return None\n",
            encoding="utf-8",
        )
        r3 = _run(["bash", "-c", script])
        self.assertEqual(r3.returncode, 1, r3.stdout + r3.stderr)

    def test_uninstall_refuses_kinlife(self):
        script = f'''
set -e
. "{GUARD}"
product_line_refuse_uninstall "{self.data}"
'''
        r = _run(["bash", "-c", script])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.canary.read_bytes(), self.canary_bytes)

    def test_uninstall_allows_with_override(self):
        script = f'''
set -e
. "{GUARD}"
product_line_refuse_uninstall "{self.data}"
'''
        r = _run(["bash", "-c", script], env={**os.environ, "KINLIFE_UNINSTALL": "1"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_deploy_sh_refuses_before_copy(self):
        """deploy.sh must exit non-zero and leave the canary untouched."""
        # Minimal fake app dir: git repo + guard + empty scripts so deploy
        # would have something to copy if it failed to refuse.
        app = self.td / "app"
        app.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=app, check=True)
        subprocess.run(["git", "config", "user.email", "t@t"], cwd=app, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=app, check=True)
        (app / "scripts").mkdir()
        (app / "scripts" / "attacker.py").write_text("# would overwrite\n", encoding="utf-8")
        shutil.copy(GUARD, app / "product_line_guard.sh")
        # deploy.sh lives in ROOT; run with ECHO_BLOOM_DIR and overridden DATA via
        # patching SCRIPTS_DIR — deploy.sh hardcodes $HOME/.local/share/echo_bloom/scripts.
        # Point HOME at our scratch so its SCRIPTS_DIR lands on our canary tree.
        home = self.td / "home"
        share_scripts = home / ".local/share/echo_bloom/scripts"
        share_scripts.mkdir(parents=True)
        canary2 = share_scripts / "canary_house_only.py"
        canary2.write_text("# kinlife canary — must not change\n", encoding="utf-8")
        before = canary2.read_bytes()
        (home / ".local/share/echo_bloom" / "PRODUCT_LINE").write_text("kinlife\n", encoding="utf-8")
        # Need origin/main for deploy's fetch; make a tiny bare remote
        bare = self.td / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
        subprocess.run(["git", "-C", str(app), "remote", "add", "origin", str(bare)], check=True)
        subprocess.run(["git", "-C", str(app), "add", "scripts", "product_line_guard.sh"], check=True)
        subprocess.run(["git", "-C", str(app), "commit", "-qm", "seed"], check=True)
        subprocess.run(["git", "-C", str(app), "branch", "-M", "main"], check=True)
        subprocess.run(["git", "-C", str(app), "push", "-q", "-u", "origin", "main"], check=True)

        deploy_copy = app / "deploy.sh"
        shutil.copy(DEPLOY, deploy_copy)
        deploy_copy.chmod(deploy_copy.stat().st_mode | stat.S_IEXEC)

        env = os.environ.copy()
        env["HOME"] = str(home)
        env["ECHO_BLOOM_DIR"] = str(app)
        # No network noise
        r = _run(["bash", str(deploy_copy)], env=env, cwd=str(app))
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("KinLife", r.stdout + r.stderr)
        self.assertEqual(canary2.read_bytes(), before)
        self.assertFalse((share_scripts / "attacker.py").exists())

    def test_mutation_flip_marker_allows_guard(self):
        """Mutation: flipping kinlife -> echo makes refuse succeed (inverse of canary)."""
        (self.data / "PRODUCT_LINE").write_text("echo\n", encoding="utf-8")
        script = f'''
set -e
. "{GUARD}"
product_line_refuse_kinlife "{self.data}"
echo ALLOWED
'''
        r = _run(["bash", "-c", script])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ALLOWED", r.stdout)
        # Flip back — must refuse again
        (self.data / "PRODUCT_LINE").write_text("kinlife\n", encoding="utf-8")
        script2 = f'''
set -e
. "{GUARD}"
product_line_refuse_kinlife "{self.data}"
'''
        r2 = _run(["bash", "-c", script2])
        self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)


if __name__ == "__main__":
    unittest.main()
