"""Wizard page 2 and the Python step: say the true thing about permission boxes, and lay it out so it can be read.

Clean Win11 test, 2026-11-29 (standard account): page 2 said "No admin rights required",
then Python's installer raised a Windows permission box (the taskbar just flashed an orange
shield while the wizard sat on 'Installing Python 3.11 via winget...'), and Windows Firewall
asked about Python. The same page's last list row ran into that footer line.
"""
import re, unittest
from pathlib import Path

WIZ = (Path(__file__).resolve().parent.parent / "install_wizard.ps1").read_text(encoding="utf-8")


def page2_layout():
    items = re.search(r"\$pg2_items = @\((.*?)\n\)", WIZ, re.S).group(1)
    n = len(re.findall(r"^\s*['\"]", items, re.M))
    start = int(re.search(r"\$yRow = (\d+)", WIZ).group(1))
    step = int(re.search(r"\$yRow \+= (\d+)", WIZ).group(1))
    foot = re.search(r"New-Lbl '([^']*)' 40 (\d+) 480 (\d+) ", WIZ[WIZ.index("$pg2_items"):])
    back_y = int(re.search(r"\$pg2_back = New-Btn '[^']*' 254 (\d+)", WIZ).group(1))
    return n, start, step, foot.group(1), int(foot.group(2)), int(foot.group(3)), back_y


class PermissionCopy(unittest.TestCase):
    def test_no_false_no_admin_claim(self):
        self.assertFalse("No admin rights required" in WIZ, "the false 'no admin rights' claim is back")
        self.assertFalse("Nothing is installed system-wide" in WIZ, "the false 'nothing system-wide' claim is back")

    def test_page_two_tells_people_to_expect_and_accept_the_permission_box(self):
        text = page2_layout()[3]
        self.assertIn("permission", text); self.assertIn("choose Yes", text); self.assertIn("Firewall", text)

    def test_python_step_says_what_the_flashing_shield_is(self):
        self.assertIn("Installing Python 3.11... if Windows asks, choose Yes.", WIZ)

    def test_last_list_row_does_not_run_into_the_footer_and_footer_clears_the_buttons(self):
        n, start, step, _, foot_y, foot_h, back_y = page2_layout()
        last_row_bottom = start + step * (n - 1) + 20          # rows are 20 px tall
        self.assertGreater(n, 5)
        self.assertGreaterEqual(foot_y, last_row_bottom, "footer overlaps the last list row")
        self.assertLessEqual(foot_y + foot_h, back_y, "footer runs into the buttons")


if __name__ == "__main__":
    unittest.main()
