#!/usr/bin/env python3
"""Echo Bloom "Extras": one switch each, off for new installs, grandfathered for existing ones.

kin_config.json gains two blocks:

    "extras":   {"wander", "reflection", "naming_ritual", "more_ais", "news", "pulse"}   (booleans)
    "advanced": {"cluster", "start_at_login"}                                              (boolean)

THE RULE THAT PROTECTS EVERY EXISTING CUSTOMER
    If the block (or a key in it) is missing, the feature behaves exactly as it did before this file
    existed: ON. So nothing changes for anyone until a block is written, and a block that is damaged,
    partial or hand-edited can only ever fall back to "as before", never to "off".

    migrate() writes the block for an existing install from the machine's real state (which units are
    enabled, how many AIs exist), so the behaviour after the update is identical and merely becomes
    visible and switchable. fresh() writes everything off, for a first install.
    Neither deletes, renames or rewrites any other key. A backup is written first.

This module only reads and writes the flags. What a flag starts or stops is wired in later steps.
Standard library only: install.sh calls it with the system python3.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

CONFIG_PATH = Path.home() / ".config/kin_app/kin_config.json"
BACKUP_NAME = "kin_config.json.bak-before-extras"

EXTRA_KEYS = ("wander", "reflection", "naming_ritual", "more_ais", "news", "pulse")
ADVANCED_KEYS = ("cluster", "start_at_login")

# Plain words for the Settings page (Opus + Don, 12-01).
LABELS = {
    "wander": "Thinks while you're away",
    "reflection": "Nightly note",
    "naming_ritual": "Name ritual",
    "more_ais": "More than one AI",
    "news": "Reads the news",
    "pulse": "Computer activity notes (they feed the nightly note)",
    "cluster": "Several computers (cluster)",
    "start_at_login": "Start at login",
}


def _block(cfg, name):
    b = cfg.get(name) if isinstance(cfg, dict) else None
    return b if isinstance(b, dict) else {}


def is_on(cfg, key):
    """True unless the config says False for this extra. Missing or malformed means ON (as before)."""
    if key not in EXTRA_KEYS:
        raise KeyError(key)
    return _block(cfg, "extras").get(key) is not False


def advanced_on(cfg, key):
    if key not in ADVANCED_KEYS:
        raise KeyError(key)
    return _block(cfg, "advanced").get(key) is not False


def has_block(cfg):
    return isinstance(cfg, dict) and isinstance(cfg.get("extras"), dict)


def view(cfg, kind=None):
    """What the Settings page shows: every switch, its label, whether it is on, and whether flipping it
    changes anything on this computer (kind: "linux" | "mac" | "windows" | None = assume yes)."""
    try:
        import extras_units as _eu
        avail = (lambda k: _eu.available(k, kind)) if kind else (lambda k: True)
    except Exception:
        avail = lambda k: True
    rows = []
    for k in EXTRA_KEYS:
        rows.append({"key": k, "group": "extras", "label": LABELS[k], "on": is_on(cfg, k), "available": avail(k)})
    for k in ADVANCED_KEYS:
        rows.append({"key": k, "group": "advanced", "label": LABELS[k], "on": advanced_on(cfg, k), "available": avail(k)})
    roots = [r for r in (cfg.get("wander_roots") or []) if isinstance(r, str) and r.strip()] if isinstance(cfg, dict) else []
    return {"recorded": has_block(cfg), "kind": kind, "switches": rows,
            "wander_roots": roots, "needs_folders": not roots}


def fresh_block():
    """A first install: every Extra off, and the web off as its own setting (wander_web is the key the wander
    script already reads; the "Reads the news" switch IS that setting). No folders are recorded, so wandering
    cannot be turned on until the person has chosen what it may read."""
    return {"extras": {k: False for k in EXTRA_KEYS}, "advanced": {k: False for k in ADVANCED_KEYS},
            "wander_web": False}


def merge_fresh(cfg):
    """Add the fresh block to a config without overwriting a wander_web the person already has."""
    out = dict(cfg)
    for k, v in fresh_block().items():
        if k == "wander_web":
            out.setdefault(k, v)
        else:
            out[k] = v
    return out


def derive_block(state):
    """The block an EXISTING install gets: what it already does today.

    state: {"wander": bool|None, "reflection": bool|None, "pulse": bool|None, "login": bool|None, "kin_count": int}
    None means "could not tell", and an unknown is carried as ON: we never switch off what we cannot see.
    """
    def on(v):
        return v is not False

    return {
        "extras": {
            "wander": on(state.get("wander")),
            "reflection": on(state.get("reflection")),
            "pulse": on(state.get("pulse")),
            "more_ais": int(state.get("kin_count") or 0) > 1,
            "naming_ritual": True,   # the button is there today
            "news": state.get("web") is not False,   # the real wander_web setting; on by default today
        },
        "advanced": {"cluster": True,    # the cluster pages stay reachable for existing customers
                     # An existing install already starts at login (that is how every earlier install was set up).
                     # Unknown stays ON: we never switch off what we cannot see.
                     "start_at_login": on(state.get("login"))},
    }


# ── reading the machine ────────────────────────────────────────────────────────

def _run(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return p.returncode, p.stdout + (("\n" + p.stderr) if p.stderr else "")
    except Exception:
        return None, ""


def _mac_login(agents, prefix):
    """Does the app's LaunchAgent start at login? Read from its plist. Anything unreadable is None (carried as ON)."""
    import plistlib
    try:
        with open(Path(agents) / f"{prefix}.app.plist", "rb") as f:
            return plistlib.load(f).get("RunAtLoad") is True
    except Exception:
        return None


def probe_state(cfg, run=_run, os_name=None, platform=None, agents_dir=None):
    """Read what this machine actually runs. Anything we cannot read for certain is None (carried as ON).

    Only an explicit "this unit is not there / is disabled" may say False. An empty answer, a bus error,
    a timeout or a command that is missing is "unknown", never "off".
    """
    os_name = os_name or os.name
    platform = platform or sys.platform
    kin_count = len([k for k in (cfg.get("kin") or []) if isinstance(k, dict)]) if isinstance(cfg, dict) else 0
    web = (cfg.get("wander_web", True) is not False) if isinstance(cfg, dict) else True
    st = {"wander": None, "reflection": None, "pulse": None, "login": None, "kin_count": kin_count, "web": web}

    if os_name == "nt":
        # Windows: main.py starts the roundtable (wander) once an AI exists. Read from a real Windows 11 install on
        # 2026-12-01 (Release B VM run): the wizard schedules nothing but the app's own launcher (a scheduled task
        # for an admin, a Startup shortcut for a standard user), and nothing on Windows ever runs the nightly note
        # or the pulse. So they are known to be off, not unknown: Settings must not say they are on.
        st["wander"] = kin_count > 0
        st["reflection"] = False
        st["pulse"] = False
        return st

    if platform == "darwin":
        prefix = os.environ.get("LAUNCHD_PREFIX", "com.everysynthetic.echobloom")
        agents = Path(agents_dir) if agents_dir else Path.home() / "Library/LaunchAgents"
        rc, loaded = run(["launchctl", "list"])
        try:
            installed = {p.name for p in agents.iterdir()} if agents.is_dir() else None
        except OSError:
            installed = None

        def mac(label):
            if installed is not None and f"{label}.plist" in installed:
                return True                      # installed counts, loaded or not yet
            if rc is None or installed is None:
                return None                      # cannot tell
            return label in loaded               # absent file: on only if something loaded it anyway

        st["login"] = _mac_login(agents, prefix)
        st["wander"] = mac(f"{prefix}.wander")
        st["reflection"] = mac(f"{prefix}.reflect")
        st["pulse"] = mac(f"{prefix}.pulse")
        return st

    def enabled(unit):
        rc, out = run(["systemctl", "--user", "is-enabled", unit])
        if rc is None:
            return None
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        first = lines[0] if lines else ""
        if first in ("enabled", "enabled-runtime", "static", "alias", "linked", "indirect", "generated"):
            return True
        if first in ("disabled", "masked", "masked-runtime", "not-found"):
            return False
        if "No such file or directory" in out or "does not exist" in out or "not-found" in out:
            return False                          # systemd says this unit is not installed
        return None                               # empty output, bus not reachable, anything else

    st["login"] = enabled("echo_bloom.service")
    st["wander"] = enabled("echo_bloom_wander.service")
    st["reflection"] = enabled("echo_bloom_reflect.timer")
    st["pulse"] = enabled("echo_bloom_pulse.service")
    return st


# ── writing the file ───────────────────────────────────────────────────────────

def _atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".kin_config.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _read(path):
    """(cfg, problem). A file that is missing is ({}, 'missing'); one that will not parse is (None, 'unreadable')."""
    path = Path(path)
    if not path.exists():
        return {}, "missing"
    try:
        cfg = json.loads(path.read_text())
    except Exception:
        return None, "unreadable"
    if not isinstance(cfg, dict):
        return None, "unreadable"
    return cfg, None


def _backup(path):
    path = Path(path)
    bak = path.with_name(BACKUP_NAME)
    if not bak.exists():          # the first backup is the true "before"; never overwrite it
        bak.write_bytes(path.read_bytes())
    return bak


def migrate(path=CONFIG_PATH, state=None, probe=None):
    """Give an EXISTING install its extras block from its real state. Returns a short status string.

    Does nothing (and says why) when: the file is missing or unreadable, a block already exists,
    or no AI exists yet (a first install that has not named anyone: onboarding writes the fresh block).
    """
    cfg, problem = _read(path)
    if problem:
        return problem
    if has_block(cfg):
        return "already-recorded"
    if not [k for k in (cfg.get("kin") or []) if isinstance(k, dict)]:
        return "no-ai-yet"
    if state is None:
        state = (probe or probe_state)(cfg)
    _backup(path)
    # Something else (wander settings, the wizard) may have written the file while we probed. Read it again
    # now and add only our two blocks to what is there, so their change is not lost.
    cfg, problem = _read(path)
    if problem:
        return problem
    if has_block(cfg):
        return "already-recorded"
    new = dict(cfg)
    new.update(derive_block(state))
    _atomic_write(path, new)
    return "migrated"


def fresh(path=CONFIG_PATH):
    """First install: everything off. Never touches a file that already has a block."""
    cfg, problem = _read(path)
    if problem == "unreadable":
        return problem
    if has_block(cfg):
        return "already-recorded"
    if problem != "missing":
        _backup(path)
    cfg, problem = _read(path)                    # re-read just before writing; keep a concurrent change
    if problem == "unreadable":
        return problem
    if has_block(cfg):
        return "already-recorded"
    new = merge_fresh(cfg)
    _atomic_write(path, new)
    return "fresh"


def set_switch(path, group, key, value):
    """Change one switch. Only ever flips that key; refuses anything unknown or non-boolean."""
    if group == "extras" and key in EXTRA_KEYS:
        pass
    elif group == "advanced" and key in ADVANCED_KEYS:
        pass
    else:
        raise KeyError(f"{group}.{key}")
    if not isinstance(value, bool):
        raise ValueError("value must be true or false")
    cfg, problem = _read(path)
    if problem:
        raise RuntimeError("kin_config.json could not be read, so nothing was changed" if problem == "unreadable"
                           else "kin_config.json does not exist yet")
    derived = None
    if not has_block(cfg):
        # Writing one switch must not flip the others from "as before" to "off": record real state first.
        _backup(path)
        derived = derive_block(probe_state(cfg))
    cfg, problem = _read(path)                    # re-read just before writing; keep a concurrent change
    if problem:
        raise RuntimeError("kin_config.json could not be read, so nothing was changed")
    if not has_block(cfg) and derived is not None:
        cfg.update(derived)
    cfg.setdefault(group, {})
    if not isinstance(cfg[group], dict):
        cfg[group] = {}
    cfg[group][key] = value
    if (group, key) == ("extras", "news"):
        cfg["wander_web"] = value          # the switch and the setting are one thing
    _atomic_write(path, cfg)
    return view(cfg)


def wanted(path, key, fresh=False):
    """Should the installer enable this Extra's units? A first install: no. Otherwise exactly what the config
    says (missing or unreadable means as before: yes), so a re-run never switches back on what the person
    switched off, and never switches off what they had."""
    if fresh:
        return False
    cfg, problem = _read(path)
    return True if problem else is_on(cfg, key)


def login_wanted(path, fresh=False, unit_present=True):
    """Should the app's service start when this person signs in? The installer asks once and uses the answer for
    the app's service, the memory store and the notice it prints, so they cannot disagree.

    A first install: no. Otherwise what the config says. With no answer in the config, an install that already
    has its app service keeps starting at login (as it always did); one that never got a service has nothing to
    keep, so no."""
    if fresh:
        return False
    cfg, problem = _read(path)
    if not problem:
        v = _block(cfg, "advanced").get("start_at_login")
        if isinstance(v, bool):
            return v
    return bool(unit_present)


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    path = Path(argv[2]) if len(argv) > 2 and cmd != "wanted" else CONFIG_PATH
    if cmd == "migrate":
        print(migrate(path))
    elif cmd == "fresh":
        print(fresh(path))
    elif cmd == "wanted":                      # wanted <key> <path> [fresh]  -> prints 1 or 0
        key = argv[2]; path = Path(argv[3]) if len(argv) > 3 else CONFIG_PATH
        print(1 if wanted(path, key, fresh=(len(argv) > 4 and argv[4] == "fresh")) else 0)
    elif cmd == "login":                       # login <path> fresh|existing present|absent  -> prints 1 or 0
        path = Path(argv[2]) if len(argv) > 2 else CONFIG_PATH
        print(1 if login_wanted(path, fresh=(len(argv) > 3 and argv[3] == "fresh"),
                                unit_present=(len(argv) <= 4 or argv[4] != "absent")) else 0)
    elif cmd == "show":
        cfg, problem = _read(path)
        print(json.dumps(view(cfg or {}), indent=2))
    else:
        print("usage: extras.py migrate|fresh|show [kin_config.json] | wanted KEY [kin_config.json] [fresh] | login [kin_config.json] [fresh|existing] [present|absent]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
