"""No test may reach this computer's real AIs, memories or settings.

On 2026-12-30 a test of "forget everything" ran with the developer's own configuration and emptied six real memory files.
So before any test imports the app, HOME becomes an empty throwaway folder, and a test that still ends up with a memory
file or a settings file outside it is stopped before it runs.
"""
import os
import site
import sys
import tempfile
from pathlib import Path

import pytest

_REAL = Path(os.path.expanduser("~")).resolve()
os.environ.setdefault("PYTHONUSERBASE", site.getuserbase())           # programs a test starts still find their packages
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(_REAL / ".cache/ms-playwright"))
_TMP = tempfile.TemporaryDirectory(prefix="echo_test_home_")
HOME = Path(_TMP.name).resolve()
os.environ["HOME"] = os.environ["USERPROFILE"] = str(HOME)
for _k in [k for k in os.environ if k.startswith(("ECHO_BLOOM_", "KIN_"))]:
    del os.environ[_k]


def _outside(p):
    p = Path(str(p)).expanduser()
    p = p.resolve() if p.is_absolute() else p
    return p.is_absolute() and p.exists() and not str(p).startswith((str(HOME), tempfile.gettempdir(), "/dev/shm"))


@pytest.fixture(autouse=True)
def nothing_real():
    cl = sys.modules.get("cluster")
    if cl is not None:
        real = [k.get("name") for k in getattr(cl, "KIN", None) or [] if k.get("db") and _outside(k["db"])]
        assert not real, f"this test would reach real memory files: {real}"
        assert not _outside(getattr(cl, "CONFIG_PATH", HOME)), "this test would reach the real settings"
    yield
