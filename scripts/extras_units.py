#!/usr/bin/env python3
"""What each Extra switch starts and stops (quiet-watcher step E1).

Settings must show what is running, never what we intend. So a switch changes the units FIRST, and the
flag in kin_config.json only after that worked; if the units could not be changed the flag stays as it
was and the person is told why. Nothing is ever deleted: switching an Extra off stops a process or a
schedule and leaves every memory, thought, reflection and AI where it is.

  Linux (systemd --user):  wander      -> echo_bloom_wander.service
                           reflection  -> echo_bloom_bedtime.timer + echo_bloom_reflect.timer
                           pulse       -> echo_bloom_pulse.service
  macOS (launchd):         the same three, as <prefix>.wander / .bedtime+.reflect / .pulse plists in
                           ~/Library/LaunchAgents. Off = unloaded and renamed to .plist.off (so the
                           machine reads as off); on = renamed back and loaded.
  Windows:                 wander -> the roundtable the app starts itself (main.py supplies start/stop).
                           Nothing else is scheduled on Windows, so reflection and pulse have no
                           switch there ("available" is false) until a Windows schedule exists.
  start_at_login (Advanced): whether the app comes up by itself when you sign in. Linux: enable/disable the app's
                           service and the memory store's (never --now: switching it off must not stop the app you are
                           using). macOS: RunAtLoad/KeepAlive in the two plists (read at the next sign-in; nothing is
                           unloaded). Windows: not available until the Start Menu launcher ships.
  naming_ritual, more_ais, news, cluster: shown or hidden by the app, no process to start or stop.

Standard library only. Every function takes the command runner so tests use a fake.
"""
import os
import subprocess
import sys
from pathlib import Path

PREFIX = os.environ.get("LAUNCHD_PREFIX", "com.everysynthetic.echobloom")

# extra key -> (systemd unit names, launchd label suffixes)
LINUX = {"wander": ["echo_bloom_wander.service"],
         "reflection": ["echo_bloom_bedtime.timer", "echo_bloom_reflect.timer"],
         "pulse": ["echo_bloom_pulse.service"]}
MAC = {"wander": ["wander"], "reflection": ["bedtime", "reflect"], "pulse": ["pulse"]}
UNIT_BACKED = ("wander", "reflection", "pulse")
LOGIN_KEY = "start_at_login"
SWITCH_BACKED = UNIT_BACKED + (LOGIN_KEY,)
LOGIN_UNITS = ["echo_bloom.service", "echo_bloom_vault.service"]      # Linux
LOGIN_PLISTS = ["app", "vault"]                                      # macOS: <prefix>.<name>.plist


def _run(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return None, str(e)


def platform_kind(os_name=None, platform=None):
    if (os_name or os.name) == "nt":
        return "windows"
    return "mac" if (platform or sys.platform) == "darwin" else "linux"


def available(key, kind):
    """Does flipping this switch actually change a running thing on this platform?"""
    if key == LOGIN_KEY:
        return kind != "windows"
    if key not in UNIT_BACKED:
        return True                      # shown/hidden by the app itself
    if kind == "windows":
        return key == "wander"
    return True


def _agents_dir(agents_dir=None):
    return Path(agents_dir) if agents_dir else Path.home() / "Library/LaunchAgents"


def apply(key, on, kind=None, run=_run, agents_dir=None, win_wander=None):
    """Make the machine match. Returns {"ok": bool, "detail": str}. Never raises.

    win_wander: callable(on: bool) -> bool, supplied by the app for the Windows roundtable.
    """
    try:
        kind = kind or platform_kind()
        if key == LOGIN_KEY:
            return _apply_login(bool(on), kind, run, agents_dir)
        if key not in UNIT_BACKED:
            return {"ok": True, "detail": "nothing to start or stop"}
        if kind == "windows":
            if key != "wander" or win_wander is None:
                return {"ok": False, "detail": "This one is not available on Windows yet."}
            return {"ok": bool(win_wander(bool(on))), "detail": "roundtable " + ("started" if on else "stopped")}
        if kind == "linux":
            units = LINUX[key]
            verb = ["enable", "--now"] if on else ["disable", "--now"]
            undo = ["disable", "--now"] if on else ["enable", "--now"]
            changed = []
            for u in units:
                rc, out = run(["systemctl", "--user", *verb, u])
                if rc != 0:
                    for done in changed:                       # a half-done change is put back, best effort
                        run(["systemctl", "--user", *undo, done])
                    return {"ok": False, "detail": f"systemctl {' '.join(verb)} {u} failed: {out.strip()[:160]}"}
                changed.append(u)
            if not on and key == "reflection":
                run(["systemctl", "--user", "stop", "echo_bloom_reflect.service"])      # a run in flight finishes its sentence, not the next
            return {"ok": True, "detail": ("started " if on else "stopped ") + ", ".join(units)}
        # macOS
        d = _agents_dir(agents_dir)
        done = []
        for name in MAC[key]:
            on_p, off_p = d / f"{PREFIX}.{name}.plist", d / f"{PREFIX}.{name}.plist.off"
            if on:
                if off_p.exists() and not on_p.exists():
                    off_p.rename(on_p)
                if not on_p.exists():
                    return {"ok": False, "detail": f"{on_p.name} is not installed; re-run the installer"}
                rc, out = run(["launchctl", "load", "-w", str(on_p)])
            else:
                if on_p.exists():
                    rc, out = run(["launchctl", "unload", "-w", str(on_p)])
                    if rc not in (0, None) or rc is None:
                        return {"ok": False, "detail": f"launchctl unload {on_p.name} failed: {out.strip()[:160]}"}
                    on_p.rename(off_p)
                rc, out = 0, ""
            if rc != 0:
                return {"ok": False, "detail": f"launchctl failed for {name}: {out.strip()[:160]}"}
            done.append(name)
        return {"ok": True, "detail": ("loaded " if on else "unloaded ") + ", ".join(done)}
    except Exception as e:
        return {"ok": False, "detail": f"{type(e).__name__}: {e}"}


def _apply_login(on, kind, run, agents_dir):
    """Start at login: change when the app comes up, never whether it is running right now."""
    if kind == "windows":
        return {"ok": False, "detail": "This one is not available on Windows yet."}
    if kind == "linux":
        verb, undo = ("enable", "disable") if on else ("disable", "enable")
        changed = []
        for u in LOGIN_UNITS:
            rc, out = run(["systemctl", "--user", verb, u])
            if rc != 0:
                for done in changed:                           # a half-done change is put back, best effort
                    run(["systemctl", "--user", undo, done])
                return {"ok": False, "detail": f"systemctl {verb} {u} failed: {out.strip()[:160]}"}
            changed.append(u)
        return {"ok": True, "detail": ("will start at login: " if on else "will not start at login: ") + ", ".join(LOGIN_UNITS)}
    import plistlib
    d = _agents_dir(agents_dir)
    before = {}
    try:
        for name in LOGIN_PLISTS:
            path = d / f"{PREFIX}.{name}.plist"
            with open(path, "rb") as f:
                before[path] = f.read()
        for path, raw in before.items():
            data = plistlib.loads(raw)
            if on:
                data["RunAtLoad"] = True
                data["KeepAlive"] = {"SuccessfulExit": False}
            else:
                data["RunAtLoad"] = False
                data.pop("KeepAlive", None)        # KeepAlive starts a job the moment it is loaded
            with open(path, "wb") as f:
                plistlib.dump(data, f)
    except Exception as e:
        for path, raw in before.items():               # put every file back exactly as it was
            try:
                with open(path, "wb") as f:
                    f.write(raw)
            except Exception:
                pass
        return {"ok": False, "detail": f"could not change the launch agents: {type(e).__name__}: {e}"}
    return {"ok": True, "detail": ("will start at login" if on else "will not start at login") + " (from the next sign-in)"}


def restart_wander(kind=None, run=_run, win_wander=None):
    """Wandering reads its settings only when it starts. When a setting it reads changes while it runs, restart it
    so the page and the process agree. Returns {"ok", "detail"}; never raises."""
    try:
        kind = kind or platform_kind()
        if kind == "linux":
            rc, out = run(["systemctl", "--user", "restart", "echo_bloom_wander.service"])
        elif kind == "mac":
            rc, out = run(["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{PREFIX}.wander"])
        else:
            if win_wander is None:
                return {"ok": False, "detail": "no way to restart wandering here"}
            win_wander(False)
            return {"ok": bool(win_wander(True)), "detail": "roundtable restarted"}
        return {"ok": rc == 0, "detail": "restarted wandering" if rc == 0 else out.strip()[:160]}
    except Exception as e:
        return {"ok": False, "detail": f"{type(e).__name__}: {e}"}
