"""1.3.6.5: the version, the changelog and the exe wrapper's manifest agree.

The wizard's update check reads VERSION from version.py and the first bold phrase under each
"## <version>" heading in CHANGELOG.md; /about shows version.CHANGELOG. If any of them is
missed on a release, installs are told the wrong thing (or nothing). The wrapper's manifest
carries the version by hand, so it can fall behind unnoticed.
"""
import re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys; sys.path.insert(0, str(ROOT))
import version


class VersionAgrees(unittest.TestCase):
    def test_changelog_md_has_a_heading_with_a_bold_first_phrase_for_this_version(self):
        md = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        m = re.search(r"^## " + re.escape(version.VERSION) + r"\n\n\*\*(.+?)\*\*", md, re.M)
        self.assertTrue(m, f"CHANGELOG.md needs '## {version.VERSION}' followed by a **bold** line")

    def test_about_changelog_leads_with_this_version(self):
        self.assertEqual(version.CHANGELOG[0][0], version.VERSION)
        self.assertTrue(version.CHANGELOG[0][1])

    def test_exe_wrapper_manifest_carries_this_version(self):
        man = (ROOT / "windows_installer" / "EchoBloomSetup.manifest").read_text(encoding="utf-8")
        self.assertIn(f'version="{version.VERSION}"', man)

    def test_this_release_is_newer_than_the_last(self):
        a = [int(x) for x in version.CHANGELOG[0][0].split(".")]
        b = [int(x) for x in version.CHANGELOG[1][0].split(".")]
        self.assertGreater(a, b)


if __name__ == "__main__":
    unittest.main()
