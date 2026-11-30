"""The install page must not promise phone access the Windows install no longer gives.

2026-11-29: the Windows launchers now listen on 127.0.0.1 only. The page said a phone
can open the dashboard "once it's running on a computer at home", which on Windows is
true only through the Cloudflare step on the installer's last page.
"""
import re, unittest
from pathlib import Path

HTML = (Path(__file__).resolve().parent.parent / "templates" / "install.html").read_text(encoding="utf-8")
TEXT = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", HTML))


class PhoneCopy(unittest.TestCase):
    def test_phone_line_says_windows_is_this_computer_only_and_names_the_way_in(self):
        self.assertIn("Phones and tablets can't run it, but they can use it", TEXT)
        self.assertIn("On Windows the app answers on that computer only", TEXT)
        self.assertIn("free Cloudflare link the installer offers on its last page", TEXT)


if __name__ == "__main__":
    unittest.main()
