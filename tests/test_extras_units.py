"""Release B step E1: the Extras switches start and stop the real things, and Settings never lies.

The rules: a first install starts with only the memory store; a switch changes the units FIRST and the flag
only if that worked; an update or re-run never disables anything and never re-enables what a person
switched off; Windows autostart honours the wander flag; nothing is ever deleted.
"""
import json, os, re, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT))
import extras, extras_units as eu  # noqa: E402

KIN = [{"name": "Ada", "model": "m"}]


class FakeSystemd:
    """A stateful `systemctl --user`: enable/disable [--now] and is-enabled over a dict of units."""
    def __init__(self, enabled=(), fail=()):
        self.state = {u: True for u in enabled}; self.calls = []; self.fail = set(fail)
    def __call__(self, cmd):
        self.calls.append(cmd)
        verb, unit = cmd[2], cmd[-1]
        if unit in self.fail and verb in ("enable", "disable"):
            return 1, "Failed to enable unit: Access denied\n"
        if verb == "enable": self.state[unit] = True; return 0, ""
        if verb == "disable": self.state[unit] = False; return 0, ""
        if verb == "stop": return 0, ""
        if verb == "is-enabled":
            return (0, "enabled\n") if self.state.get(unit) else (1, "disabled\n")
        return 0, ""


class Linux(unittest.TestCase):
    def test_each_switch_starts_and_stops_its_units(self):
        for key, units in (("wander", ["echo_bloom_wander.service"]),
                           ("reflection", ["echo_bloom_bedtime.timer", "echo_bloom_reflect.timer"]),
                           ("pulse", ["echo_bloom_pulse.service"])):
            sd = FakeSystemd()
            r = eu.apply(key, True, "linux", run=sd)
            self.assertTrue(r["ok"], r); self.assertTrue(all(sd.state[u] for u in units), key)
            self.assertIn(["systemctl", "--user", "enable", "--now", units[0]], sd.calls)
            r = eu.apply(key, False, "linux", run=sd)
            self.assertTrue(r["ok"], r); self.assertFalse(any(sd.state[u] for u in units), key)
            self.assertIn(["systemctl", "--user", "disable", "--now", units[0]], sd.calls)

    def test_switching_off_stops_only_what_the_switch_owns_and_never_deletes(self):
        sd = FakeSystemd(enabled=["echo_bloom_wander.service", "echo_bloom_pulse.service", "echo_bloom_vault"])
        eu.apply("wander", False, "linux", run=sd)
        self.assertTrue(sd.state["echo_bloom_pulse.service"]); self.assertTrue(sd.state["echo_bloom_vault"])   # untouched
        for c in sd.calls:
            self.assertNotIn("echo_bloom_vault", c)
            self.assertNotIn("rm", c); self.assertNotIn("delete", " ".join(c))

    def test_a_failure_is_reported_with_the_reason_and_never_raises(self):
        sd = FakeSystemd(fail=["echo_bloom_reflect.timer"])
        r = eu.apply("reflection", True, "linux", run=sd)
        self.assertFalse(r["ok"]); self.assertIn("echo_bloom_reflect.timer", r["detail"]); self.assertIn("Access denied", r["detail"])
        self.assertFalse(eu.apply("wander", True, "linux", run=lambda c: (_ for _ in ()).throw(OSError("no systemctl")))["ok"])

    def test_switches_with_nothing_to_start_just_succeed(self):
        for key in ("naming_ritual", "more_ais", "news"):
            self.assertTrue(eu.apply(key, True, "linux", run=lambda c: self.fail("ran a command"))["ok"])


class Mac(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="eb_agents_")); self.calls = []
    def run_cmd(self, cmd):
        self.calls.append(cmd); return 0, ""
    def plist(self, name, off=False):
        p = self.d / f"{eu.PREFIX}.{name}.plist{'.off' if off else ''}"; p.write_text("<plist/>"); return p

    def test_on_renames_the_parked_plist_back_and_loads_it(self):
        self.plist("wander", off=True)
        self.assertTrue(eu.apply("wander", True, "mac", run=self.run_cmd, agents_dir=self.d)["ok"])
        self.assertTrue((self.d / f"{eu.PREFIX}.wander.plist").exists()); self.assertFalse((self.d / f"{eu.PREFIX}.wander.plist.off").exists())
        self.assertEqual(self.calls, [["launchctl", "load", "-w", str(self.d / f"{eu.PREFIX}.wander.plist")]])

    def test_off_unloads_then_parks_the_plist_and_the_machine_reads_as_off(self):
        self.plist("bedtime"); self.plist("reflect")
        self.assertTrue(eu.apply("reflection", False, "mac", run=self.run_cmd, agents_dir=self.d)["ok"])
        self.assertEqual([c[1] for c in self.calls], ["unload", "unload"])
        for n in ("bedtime", "reflect"):
            self.assertFalse((self.d / f"{eu.PREFIX}.{n}.plist").exists()); self.assertTrue((self.d / f"{eu.PREFIX}.{n}.plist.off").exists())
        st = extras.probe_state({"kin": KIN}, run=lambda c: (0, ""), os_name="posix", platform="darwin", agents_dir=self.d)
        self.assertIs(st["reflection"], False)                                  # Settings and the machine agree

    def test_on_with_no_plist_anywhere_says_so_and_changes_nothing(self):
        r = eu.apply("pulse", True, "mac", run=self.run_cmd, agents_dir=self.d)
        self.assertFalse(r["ok"]); self.assertIn("re-run the installer", r["detail"]); self.assertEqual(self.calls, [])


class Windows(unittest.TestCase):
    def test_only_wander_is_a_real_switch_on_windows_today(self):
        self.assertTrue(eu.available("wander", "windows"))
        self.assertFalse(eu.available("reflection", "windows")); self.assertFalse(eu.available("pulse", "windows"))
        self.assertTrue(eu.available("news", "windows"))

    def test_wander_runs_the_apps_own_start_and_stop_and_the_others_refuse(self):
        seen = []
        self.assertTrue(eu.apply("wander", True, "windows", win_wander=lambda on: seen.append(on) or True)["ok"])
        self.assertTrue(eu.apply("wander", False, "windows", win_wander=lambda on: seen.append(on) or True)["ok"])
        self.assertEqual(seen, [True, False])
        self.assertFalse(eu.apply("wander", True, "windows", win_wander=lambda on: False)["ok"])
        for k in ("reflection", "pulse"):
            self.assertFalse(eu.apply(k, True, "windows", win_wander=lambda on: True)["ok"])

    def test_the_app_only_autostarts_the_roundtable_when_wander_is_on(self):
        s = (ROOT / "main.py").read_text()
        self.assertRegex(s, r'if os\.name == "nt" and cl\.KIN and auth\.is_configured\(\) and _ex_gate\.is_on\(_load_kin_cfg\(\), "wander"\):')

    def test_the_view_marks_unavailable_switches_for_windows(self):
        rows = {r["key"]: r for r in extras.view({}, kind="windows")["switches"]}
        self.assertFalse(rows["reflection"]["available"]); self.assertTrue(rows["wander"]["available"])
        self.assertTrue(all(r["available"] for r in extras.view({}, kind="linux")["switches"]))


class Agreement(unittest.TestCase):
    """The page and the machine must say the same thing."""
    def agree(self, cfg, sd):
        st = extras.probe_state(cfg, run=sd, os_name="posix", platform="linux")
        for key in ("wander", "reflection", "pulse"):
            self.assertEqual(extras.is_on(cfg, key), st[key], f"{key}: settings say {extras.is_on(cfg, key)}, machine says {st[key]}")

    def test_a_fresh_install_has_every_extra_off_in_settings_and_in_systemd(self):
        cfg = dict(kin=KIN, **extras.fresh_block())
        self.agree(cfg, FakeSystemd(enabled=["echo_bloom_vault"]))                  # only the memory store is enabled

    def test_an_existing_install_is_recorded_as_what_it_runs(self):
        sd = FakeSystemd(enabled=["echo_bloom_wander.service", "echo_bloom_pulse.service", "echo_bloom_reflect.timer", "echo_bloom_bedtime.timer"])
        d = Path(tempfile.mkdtemp()) / "kin_config.json"; d.write_text(json.dumps({"kin": KIN}))
        extras.migrate(d, probe=lambda c: extras.probe_state(c, run=sd, os_name="posix", platform="linux"))
        self.agree(json.loads(d.read_text()), sd)

    def test_after_every_switch_flip_the_page_and_the_units_still_agree(self):
        sd = FakeSystemd(enabled=["echo_bloom_vault"]); d = Path(tempfile.mkdtemp()) / "kin_config.json"
        d.write_text(json.dumps(dict(kin=KIN, **extras.fresh_block())))
        for key in ("wander", "reflection", "pulse"):
            for on in (True, False, True):
                self.assertTrue(eu.apply(key, on, "linux", run=sd)["ok"])
                extras.set_switch(d, "extras", key, on)
                cfg = json.loads(d.read_text())
                st = extras.probe_state(cfg, run=sd, os_name="posix", platform="linux")
                self.assertEqual(extras.is_on(cfg, key), st[key], (key, on))


class Routes(unittest.TestCase):
    def client(self, cfg, kind="linux", sd=None):
        import main
        from fastapi.testclient import TestClient
        d = Path(tempfile.mkdtemp(prefix="eb_e1_")); p = d / "kin_config.json"; p.write_text(json.dumps(cfg))
        self.p, self.sd, self.main = p, sd or FakeSystemd(), main
        prior = main.app.dependency_overrides.get(main.require_auth)
        main.app.dependency_overrides[main.require_auth] = lambda: True
        self.addCleanup(lambda: (main.app.dependency_overrides.pop(main.require_auth, None) if prior is None
                                 else main.app.dependency_overrides.__setitem__(main.require_auth, prior)))
        for patch in (mock.patch.object(main, "_KIN_CONFIG_PATH", p), mock.patch.object(main.cl, "reload_config", lambda: None),
                      mock.patch.object(eu, "platform_kind", lambda os_name=None, platform=None: kind),
                      mock.patch.object(eu, "_run", self.sd)):
            patch.start(); self.addCleanup(patch.stop)
        return TestClient(main.app, raise_server_exceptions=False)

    def flags(self): return json.loads(self.p.read_text())["extras"]

    def test_turning_wander_on_starts_the_unit_then_records_it(self):
        c = self.client(dict(kin=KIN, wander_roots=["/home/a/books"], **extras.fresh_block()))
        r = c.post("/api/extras", json={"group": "extras", "key": "wander", "on": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(self.sd.state["echo_bloom_wander.service"]); self.assertTrue(self.flags()["wander"])
        self.assertTrue(next(x for x in r.json()["switches"] if x["key"] == "wander")["on"])

    def test_the_nightly_note_brings_the_pulse_with_it_and_takes_it_away(self):
        c = self.client(dict(kin=KIN, **extras.fresh_block()))
        c.post("/api/extras", json={"group": "extras", "key": "reflection", "on": True})
        self.assertTrue(all(self.sd.state[u] for u in ("echo_bloom_bedtime.timer", "echo_bloom_reflect.timer", "echo_bloom_pulse.service")))
        self.assertTrue(self.flags()["reflection"] and self.flags()["pulse"])
        c.post("/api/extras", json={"group": "extras", "key": "reflection", "on": False})
        self.assertFalse(any(self.sd.state[u] for u in ("echo_bloom_bedtime.timer", "echo_bloom_reflect.timer", "echo_bloom_pulse.service")))
        self.assertFalse(self.flags()["reflection"] or self.flags()["pulse"])

    def test_when_the_unit_cannot_be_changed_the_flag_does_not_move_and_the_person_is_told(self):
        c = self.client(dict(kin=KIN, wander_roots=["/home/a/books"], **extras.fresh_block()), sd=FakeSystemd(fail=["echo_bloom_wander.service"]))
        r = c.post("/api/extras", json={"group": "extras", "key": "wander", "on": True})
        self.assertEqual(r.status_code, 409); self.assertIn("nothing was changed", r.text)
        self.assertFalse(self.flags()["wander"])

    def test_a_half_done_change_is_put_back(self):
        sd = FakeSystemd(fail=["echo_bloom_reflect.timer"])
        c = self.client(dict(kin=KIN, **extras.fresh_block()), sd=sd)
        r = c.post("/api/extras", json={"group": "extras", "key": "reflection", "on": True})
        self.assertEqual(r.status_code, 409)
        self.assertFalse(sd.state.get("echo_bloom_pulse.service")); self.assertFalse(sd.state.get("echo_bloom_bedtime.timer"))
        self.assertFalse(self.flags()["reflection"] or self.flags()["pulse"])

    def test_windows_refuses_what_it_cannot_do_and_runs_the_roundtable_for_wander(self):
        c = self.client(dict(kin=KIN, wander_roots=["/home/a/books"], **extras.fresh_block()), kind="windows")
        r = c.post("/api/extras", json={"group": "extras", "key": "reflection", "on": True})
        self.assertEqual(r.status_code, 409); self.assertFalse(self.flags()["reflection"])
        with mock.patch.object(self.main, "_start_roundtable", lambda: {"started": True}):
            r = c.post("/api/extras", json={"group": "extras", "key": "wander", "on": True})
        self.assertEqual(r.status_code, 200, r.text); self.assertTrue(self.flags()["wander"])
        self.assertEqual(self.sd.calls, [])                                       # no systemctl on Windows

    def test_switches_without_units_just_flip_and_unknown_ones_are_refused(self):
        c = self.client(dict(kin=KIN, **extras.fresh_block()))
        self.assertEqual(c.post("/api/extras", json={"group": "extras", "key": "news", "on": True}).status_code, 200)
        self.assertEqual(c.post("/api/extras", json={"group": "advanced", "key": "cluster", "on": True}).status_code, 200)
        self.assertEqual(self.sd.calls, [])
        for bad in ({"group": "extras", "key": "teleport", "on": True}, {"group": "advanced", "key": "wander", "on": True},
                    {"group": "extras", "key": "wander", "on": "yes"}):
            self.assertEqual(c.post("/api/extras", json=bad).status_code, 400, bad)

    def test_the_page_has_real_switches_and_the_always_on_abilities(self):
        html = self.client({"kin": KIN}).get("/settings").text
        for s in ("st-toggle", 'role="switch"', "Not available on this computer yet", "Your AI may say no or not now",
                  "may end a conversation", "two minutes later", "deletes nothing", "Always on", "Conversation boundaries"):
            self.assertIn(s, html)
        self.assertNotIn("arrive in a following update", html)


class FoldersFirst(unittest.TestCase):
    """Don's yes #2: choose folders first; the web is its own switch; existing installs are left as they are."""
    def client(self, cfg, sd=None):
        return Routes.client(self, cfg, sd=sd)
    flags = Routes.flags
    addCleanup = unittest.TestCase.addCleanup

    def test_a_fresh_install_cannot_turn_wandering_on_until_folders_are_chosen(self):
        sd = FakeSystemd(enabled=["echo_bloom_vault"])
        c = self.client(dict(kin=KIN, **extras.fresh_block()), sd=sd)
        r = c.post("/api/extras", json={"group": "extras", "key": "wander", "on": True})
        self.assertEqual(r.status_code, 409); self.assertIn("Choose the folders it may read first", r.text)
        self.assertEqual(sd.calls, [])                                           # no unit was touched
        self.assertFalse(self.flags()["wander"]); self.assertNotIn("wander_roots", json.loads(self.p.read_text()))

    def test_with_folders_chosen_it_turns_on_and_uses_only_those_folders(self):
        c = self.client(dict(kin=KIN, **extras.fresh_block()))
        folder = tempfile.mkdtemp(prefix="eb_books_")
        r = c.post("/api/wander-settings", json={"web": False, "roots": [folder]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(json.loads(self.p.read_text())["wander_roots"], [folder])
        self.assertEqual(c.post("/api/extras", json={"group": "extras", "key": "wander", "on": True}).status_code, 200)
        self.assertTrue(self.sd.state["echo_bloom_wander.service"]); self.assertTrue(self.flags()["wander"])
        import config as cfgmod
        self.assertEqual(cfgmod.wander_settings(json.loads(self.p.read_text())), {"web": False, "roots": [folder]})

    def test_choosing_only_the_home_folder_is_not_a_choice(self):
        c = self.client(dict(kin=KIN, **extras.fresh_block()))
        c.post("/api/wander-settings", json={"web": False, "roots": [str(Path.home())]})
        self.assertEqual(c.post("/api/extras", json={"group": "extras", "key": "wander", "on": True}).status_code, 409)

    def test_switching_wandering_off_never_needs_folders(self):
        sd = FakeSystemd(enabled=["echo_bloom_wander.service"])
        c = self.client({"kin": KIN, "extras": {"wander": True, "reflection": False, "naming_ritual": True, "more_ais": False, "news": True, "pulse": False}, "advanced": {"cluster": True}}, sd=sd)
        self.assertEqual(c.post("/api/extras", json={"group": "extras", "key": "wander", "on": False}).status_code, 200)
        self.assertFalse(sd.state["echo_bloom_wander.service"])

    def test_a_fresh_install_has_the_web_off_and_the_news_switch_is_that_setting(self):
        b = extras.fresh_block()
        self.assertIs(b["wander_web"], False); self.assertIs(b["extras"]["news"], False)
        import config as cfgmod
        self.assertFalse(cfgmod.wander_settings(dict(kin=KIN, **b))["web"])        # what the wander script will read
        d = Path(tempfile.mkdtemp()) / "kin_config.json"; d.write_text(json.dumps({"kin": KIN}))
        extras.fresh(d); self.assertIs(json.loads(d.read_text())["wander_web"], False)

    def test_an_installer_run_never_overwrites_a_web_setting_the_person_already_has(self):
        d = Path(tempfile.mkdtemp()) / "kin_config.json"; d.write_text(json.dumps({"kin": KIN, "wander_web": True}))
        extras.fresh(d); self.assertIs(json.loads(d.read_text())["wander_web"], True)

    def test_the_news_switch_changes_the_real_setting_and_restarts_wandering_if_it_runs(self):
        sd = FakeSystemd(enabled=["echo_bloom_wander.service"])
        cfg = dict(kin=KIN, wander_roots=["/home/a/books"], **extras.fresh_block()); cfg["extras"]["wander"] = True
        c = self.client(cfg, sd=sd)
        self.assertEqual(c.post("/api/extras", json={"group": "extras", "key": "news", "on": True}).status_code, 200)
        self.assertIs(json.loads(self.p.read_text())["wander_web"], True); self.assertTrue(self.flags()["news"])
        self.assertIn(["systemctl", "--user", "restart", "echo_bloom_wander.service"], sd.calls)   # it reads the setting at start
        sd.calls.clear()
        c.post("/api/extras", json={"group": "extras", "key": "news", "on": False})
        self.assertIs(json.loads(self.p.read_text())["wander_web"], False)

    def test_the_news_switch_does_not_restart_anything_when_wandering_is_off(self):
        sd = FakeSystemd()
        c = self.client(dict(kin=KIN, **extras.fresh_block()), sd=sd)
        c.post("/api/extras", json={"group": "extras", "key": "news", "on": True})
        self.assertEqual(sd.calls, [])

    def test_the_old_web_checkbox_and_the_news_switch_stay_one_setting(self):
        c = self.client(dict(kin=KIN, **extras.fresh_block()))
        c.post("/api/wander-settings", json={"web": True, "roots": []})
        self.assertTrue(self.flags()["news"]); self.assertIs(json.loads(self.p.read_text())["wander_web"], True)
        c.post("/api/wander-settings", json={"web": False, "roots": []})
        self.assertFalse(self.flags()["news"])

    def test_existing_installs_keep_their_folders_and_web_setting_byte_for_byte(self):
        d = Path(tempfile.mkdtemp()) / "kin_config.json"
        before = {"kin": KIN, "wander_roots": ["/home/a/books", "/home/a/notes"], "wander_web": False, "nodes": [], "owner": {}}
        d.write_text(json.dumps(before))
        extras.migrate(d, probe=lambda c: extras.probe_state(c, run=FakeSystemd(enabled=["echo_bloom_wander.service"]), os_name="posix", platform="linux"))
        after = json.loads(d.read_text())
        for k in ("wander_roots", "wander_web", "nodes", "owner", "kin"):
            self.assertEqual(after[k], before[k], k)
        self.assertFalse(after["extras"]["news"])                                   # recorded as what it really is
        d.write_text(json.dumps({"kin": KIN}))                                       # no web setting at all: it was on by default
        extras.migrate(d, probe=lambda c: extras.probe_state(c, run=FakeSystemd(), os_name="posix", platform="linux"))
        self.assertTrue(json.loads(d.read_text())["extras"]["news"]); self.assertNotIn("wander_web", json.loads(d.read_text()))

    def test_settings_shows_the_folder_chooser_and_says_why(self):
        html = self.client({"kin": KIN}).get("/settings").text
        for s in ('id="st-folders"', 'id="st-roots"', "Save folders", "/api/wander-settings", "Choose the folders it may read first"):
            self.assertIn(s, html)

    def test_the_view_tells_the_page_whether_folders_are_needed(self):
        c = self.client(dict(kin=KIN, **extras.fresh_block()))
        self.assertTrue(c.get("/api/extras").json()["needs_folders"])
        c2 = self.client(dict(kin=KIN, wander_roots=["/x"], **extras.fresh_block()))
        d = c2.get("/api/extras").json(); self.assertFalse(d["needs_folders"]); self.assertEqual(d["wander_roots"], ["/x"])


def fn(src, name):
    m = re.search(rf"^{re.escape(name)}\(\) \{{.*?^\}}", src, re.S | re.M)
    assert m, name
    return m.group(0)


class Installer(unittest.TestCase):
    SRC = (ROOT / "install.sh").read_text()

    def wanted(self, key, fresh, cfg=None, python_works=True):
        home = Path(tempfile.mkdtemp(prefix="eb_inst_")); (home / ".config/kin_app").mkdir(parents=True)
        if cfg is not None:
            (home / ".config/kin_app/kin_config.json").write_text(cfg if isinstance(cfg, str) else json.dumps(cfg))
        stubs = Path(tempfile.mkdtemp()); (stubs / "python3").write_text("#!/bin/bash\nexit 1\n"); (stubs / "python3").chmod(0o755)
        path = f"{stubs}:{os.environ['PATH']}" if not python_works else os.environ["PATH"]
        script = f'HOME="{home}"; APP_DIR="{ROOT}"; EB_FRESH={1 if fresh else 0}\n{fn(self.SRC, "_x_wanted")}\n_x_wanted {key} && echo YES || echo NO\n'
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=dict(os.environ, PATH=path))
        return r.stdout.strip()

    def test_a_first_install_enables_none_of_the_extras(self):
        for key in ("wander", "reflection", "pulse"):
            self.assertEqual(self.wanted(key, fresh=True), "NO", key)

    def test_a_re_run_keeps_exactly_what_the_config_says(self):
        cfg = {"kin": KIN, "extras": {"wander": False, "reflection": True, "pulse": True}, "advanced": {"cluster": True}}
        self.assertEqual(self.wanted("wander", False, cfg), "NO")             # switched off by the person: not turned back on
        self.assertEqual(self.wanted("reflection", False, cfg), "YES")

    def test_an_old_install_with_no_block_keeps_everything(self):
        for key in ("wander", "reflection", "pulse"):
            self.assertEqual(self.wanted(key, False, {"kin": KIN}), "YES", key)
            self.assertEqual(self.wanted(key, False, "{not json"), "YES", key)        # unreadable: as before
            self.assertEqual(self.wanted(key, False, None), "YES", key)               # no file at all on a re-run

    def test_if_the_check_itself_cannot_run_a_first_install_stays_off_and_a_re_run_stays_as_before(self):
        self.assertEqual(self.wanted("wander", True, python_works=False), "NO")
        self.assertEqual(self.wanted("wander", False, {"kin": KIN}, python_works=False), "YES")

    def test_every_extra_unit_is_enabled_only_behind_its_own_check_and_the_memory_store_is_not(self):
        lines = self.SRC.splitlines()
        # (what the line starts), and which Extra's check must govern it
        rules = [(re.compile(r"systemctl --user (enable|start|restart)\s+echo_bloom_pulse\b"), "pulse"),
                 (re.compile(r"systemctl --user (enable|start|restart)\s+echo_bloom_wander\b"), "wander"),
                 (re.compile(r"systemctl --user (enable|start|restart)\s+echo_bloom_(bedtime|reflect)\.timer"), "reflection"),
                 (re.compile(r'launchctl_load "\$\{?LAUNCHD_DIR\}?/\$\{LAUNCHD_PREFIX\}\.pulse\.plist"|launchctl_load "\$pulse_plist"'), "pulse"),
                 (re.compile(r'launchctl_load "\$\{?LAUNCHD_DIR\}?/\$\{LAUNCHD_PREFIX\}\.(bedtime|reflect)\.plist"'), "reflection"),
                 (re.compile(r'launchctl_load "\$wander_plist"'), "wander")]
        seen = 0
        for i, l in enumerate(lines):
            if l.lstrip().startswith("#") or l.lstrip().startswith("echo ") or "ok \"" in l or "warn \"" in l:
                continue
            for pat, key in rules:
                if pat.search(l):
                    seen += 1
                    ctx = "\n".join(lines[max(0, i - 4):i + 1])
                    self.assertRegex(ctx, rf"_x_wanted {key}\b", f"install.sh line {i + 1} starts the {key} unit without checking the {key} Extra:\n{l}")
        self.assertGreaterEqual(seen, 8)
        for l in lines:
            if re.search(r"vault", l) and "_x_wanted" in l:
                self.fail("the memory store must not depend on an Extra")

    def test_the_installer_and_updater_never_disable_or_stop_an_extra(self):
        for l in self.SRC.splitlines():
            if l.lstrip().startswith("#") or l.lstrip().startswith("echo "): continue        # advice printed to a person is not an action
            if re.search(r'systemctl --user disable +("\$\{SERVICE_NAME\}"|echo_bloom_vault)\s', l): continue   # the app and its memory store: only when "start at login" is off (tests/test_start_on_demand_1202.py)
            self.assertNotRegex(l, r"systemctl --user (disable|mask)", l)
            if "echo_bloom_pulse" in l or "echo_bloom_bedtime" in l or "echo_bloom_reflect.timer" in l:
                self.assertNotRegex(l, r"\bstop\b", l)
        update = self.SRC[self.SRC.index("_eb_restart_running() {"):self.SRC.index("_eb_restart_running() {") + 900]
        self.assertNotIn("_x_wanted", update)                                     # the update path decides nothing about Extras

    def test_wander_start_messages_say_it_is_off_not_failed(self):
        self.assertEqual(self.SRC.count("Wandering is off."), 2)                    # linux and mac


if __name__ == "__main__":
    unittest.main()
