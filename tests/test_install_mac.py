"""A Mac's own bash is 3.2, and the Mac command on the install page is the same installer as everyone's (2026-12-30: it named an old branch)."""
import re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Mac(unittest.TestCase):
    def test_every_install_command_on_the_page_is_the_current_installer(self):
        page = (ROOT / "templates/install.html").read_text(encoding="utf-8")
        cmds = re.findall(r'id="(linux|mac)-cmd">(.*?)</code>', page)
        self.assertEqual(len(cmds), 2); self.assertEqual({c for _n, c in cmds}, {"bash &lt;(curl -fsSL https://everysynthetic.org/install.sh)"})
        self.assertNotIn("clone -b", page)

    def test_nothing_in_the_scripts_needs_a_newer_bash(self):
        newer = re.compile(r"\$\{\w+(,,|\^\^|@[A-Z]\})|\b(declare|local|typeset) -[aA-Zg]*[An]\b|\b(mapfile|readarray|coproc)\b|&>>|\|&|\bwait -n\b")
        for name in ("install.sh", "uninstall.sh", "product_line_guard.sh"):
            for i, line in enumerate((ROOT / name).read_text(encoding="utf-8").splitlines(), 1):
                code = re.split(r"\s#", line)[0]
                if not code.lstrip().startswith("#"):
                    self.assertIsNone(newer.search(code), f"{name}:{i}: {line.strip()}")


if __name__ == "__main__":
    unittest.main()
