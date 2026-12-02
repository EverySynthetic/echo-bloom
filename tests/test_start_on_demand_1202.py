"""Don's decision of 2026-12-02: nothing starts at login by default. The installer starts the app ONCE at the end (so the person can
finish setup and name their AI) and does not set it to start at login. An install that already starts at login keeps doing so, and
"Start at login" (Settings, Advanced) is the switch. The notice the installer prints comes from the same decision as the units, so it
cannot say something the units do not do. Everything runs against stubs in a throwaway HOME."""
import json, os, plistlib, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(Path(__file__).resolve().parent))
import extras, extras_units as eu  # noqa: E402

SRC = (ROOT / "install.sh").read_text()
KIN = [{"name": "Ada", "model": "m"}]


def fn(name):
    m = re.search(rf"^{re.escape(name)}\(\) \{{\n.*?^\}}\n", SRC, re.S | re.M)
    assert m, name
    return m.group(0)


def actions(text):
    """The lines of install.sh that DO something (not comments, not text printed to the person)."""
    return [l for l in text.splitlines() if not l.lstrip().startswith("#") and not l.lstrip().startswith(("echo ", "info ", "ok ", "warn "))]


class Sandbox:
    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="eb_login_")); self.home = self.root / "home"; self.stubs = self.root / "stubs"
        self.home.mkdir(); self.stubs.mkdir(); self.log = self.root / "calls.log"; self.log.write_text("")
        for name, body in (("systemctl", f'echo "systemctl $*" >> {self.log}\ncase "$*" in *is-enabled*) echo "${{EB_ENABLED:-disabled}}"; [ "${{EB_ENABLED:-disabled}}" = enabled ] && exit 0 || exit 1;; esac\nexit 0\n'),
                           ("loginctl", f'echo "loginctl $*" >> {self.log}\nexit 0\n'),
                           ("sudo", f'echo "SUDO $*" >> {self.log}\nexit 1\n'),
                           ("launchctl", f'echo "launchctl $*" >> {self.log}\nexit 0\n')):
            p = self.stubs / name; p.write_text("#!/bin/bash\n" + body); p.chmod(0o755)

    def run(self, script, **env):
        e = dict(os.environ, HOME=str(self.home), PATH=f"{self.stubs}:{os.environ['PATH']}", **env)
        return subprocess.run(["bash", "-c", script, "install.sh"], capture_output=True, text=True, env=e, timeout=60)

    def calls(self): return self.log.read_text()
    def cleanup(self): shutil.rmtree(self.root, ignore_errors=True)


def box(testcase):
    b = Sandbox(); testcase.addCleanup(b.cleanup); return b


LINUX_SCRIPT = ("ok(){ :; }; warn(){ echo \"WARN $*\"; }; info(){ :; }; IS_MACOS=false; SERVICE_NAME=echo_bloom; APP_DIR=/x; PORT=8090\n"
                + fn("install_service") + "\ninstall_service\n")


class LinuxUnits(unittest.TestCase):
    def test_a_new_install_starts_the_app_once_and_does_not_enable_it_at_login(self):
        b = box(self); r = b.run(LINUX_SCRIPT, EB_LOGIN="0"); self.assertEqual(r.returncode, 0, r.stderr)
        calls = b.calls()
        self.assertIn("systemctl --user restart echo_bloom", calls)                       # running after install
        self.assertNotRegex(calls, r"systemctl --user enable echo_bloom\b")                # not at login
        self.assertIn("systemctl --user disable echo_bloom", calls)                       # and a leftover enable is undone
        self.assertNotIn("loginctl", calls); self.assertNotIn("SUDO", calls)               # no linger, no sudo for it
        self.assertLess(calls.index("disable echo_bloom"), calls.index("restart echo_bloom"))

    def test_an_install_that_already_starts_at_login_keeps_doing_so(self):
        b = box(self); r = b.run(LINUX_SCRIPT, EB_LOGIN="1"); self.assertEqual(r.returncode, 0, r.stderr)
        calls = b.calls()
        self.assertRegex(calls, r"systemctl --user enable echo_bloom\n"); self.assertIn("systemctl --user restart echo_bloom", calls)
        self.assertNotRegex(calls, r"systemctl --user disable echo_bloom\b")

    def test_the_default_when_nothing_decided_is_not_at_login(self):
        b = box(self); b.run(LINUX_SCRIPT)                                                  # EB_LOGIN unset
        self.assertNotRegex(b.calls(), r"systemctl --user enable echo_bloom\b")

    def test_the_app_unit_pulls_the_memory_store_in_and_the_store_follows_the_app(self):
        b = box(self); b.run(LINUX_SCRIPT, EB_LOGIN="0")
        unit = (b.home / ".config/systemd/user/echo_bloom.service").read_text()
        self.assertIn("Wants=echo_bloom_vault.service", unit); self.assertRegex(unit, r"After=.*echo_bloom_vault\.service")
        self.assertIn("PartOf=echo_bloom.service", SRC[SRC.index("Description=Echo Bloom — Vault Server"):][:400])

    def test_the_memory_store_is_enabled_at_login_only_with_the_app(self):
        i = SRC.index("echo_bloom_vault   2>/dev/null || true")
        block = SRC[i - 260:i + 260]
        self.assertRegex(block, r'if \[\[ "\$\{EB_LOGIN:-0\}" == "1" \]\]; then\s+systemctl --user enable echo_bloom_vault')
        self.assertRegex(block, r"else\s+systemctl --user disable echo_bloom_vault")
        self.assertIn("systemctl --user start  echo_bloom_vault", block)                   # still started now

    def test_no_linger_anywhere_in_what_the_installer_does_or_asks(self):
        self.assertFalse([l for l in actions(SRC) if "linger" in l], "linger is not needed: nothing runs when nobody is signed in")
        self.assertNotIn("enable-linger", fn("sudo_notice"))


class MacUnits(unittest.TestCase):
    def script(self, b):
        return ("ok(){ :; }; warn(){ echo \"WARN $*\"; }; info(){ :; }; IS_MACOS=true; LAUNCHD_PREFIX=com.example; PORT=8090; APP_DIR=/x\n"
                f"LAUNCHD_DIR='{b.home}/LA'; LAUNCHD_LOG_DIR='{b.home}/logs'; LAUNCHD_PATH=/usr/bin; _real_python(){{ echo /usr/bin/python3; }}\n"
                "launchctl_load(){ launchctl load -w \"$1\"; }\n"
                + fn("_mac_login_xml") + fn("_mac_write_launchers") + fn("install_service") + "\ninstall_service\n")

    def test_a_new_install_is_loaded_and_started_once_but_does_not_start_at_login(self):
        b = box(self); r = b.run(self.script(b), EB_LOGIN="0"); self.assertEqual(r.returncode, 0, r.stderr)
        plist = plistlib.loads((b.home / "LA/com.example.app.plist").read_bytes())
        self.assertIs(plist["RunAtLoad"], False); self.assertNotIn("KeepAlive", plist)     # KeepAlive would start it at load
        self.assertIn("launchctl kickstart gui/", b.calls()); self.assertIn("com.example.app", b.calls())

    def test_an_install_that_starts_at_login_keeps_run_at_load_and_keep_alive(self):
        b = box(self); r = b.run(self.script(b), EB_LOGIN="1"); self.assertEqual(r.returncode, 0, r.stderr)
        plist = plistlib.loads((b.home / "LA/com.example.app.plist").read_bytes())
        self.assertIs(plist["RunAtLoad"], True); self.assertEqual(plist["KeepAlive"], {"SuccessfulExit": False})

    def test_the_desktop_launcher_starts_the_app_and_its_store_and_opens_the_browser_and_there_is_a_stop(self):
        b = box(self); b.run(self.script(b), EB_LOGIN="0")
        start = (b.home / "Desktop/Echo Bloom.command"); stop = (b.home / "Desktop/Stop Echo Bloom.command")
        self.assertTrue(os.access(start, os.X_OK) and os.access(stop, os.X_OK))
        t = start.read_text()
        for want in ("com.example.$n", "http://localhost:8090/login", 'open "http://localhost:8090"'): self.assertIn(want, t)
        self.assertIn("for n in vault app", t)
        self.assertIn("for n in app vault", stop.read_text())
        for f in (start, stop): self.assertEqual(subprocess.run(["bash", "-n", str(f)]).returncode, 0, f)

    def test_the_memory_store_agent_follows_the_same_choice(self):
        body = fn("deploy_scripts_macos")
        self.assertIn('if [[ "$name" == "vault" ]]; then _mac_login_xml;', body)
        self.assertIn('[[ "${EB_LOGIN:-0}" == "1" ]] || launchctl kickstart "gui/$(id -u)/${LAUNCHD_PREFIX}.vault"', body)


class TheDecision(unittest.TestCase):
    """_eb_login_decide: one answer per run, from the config first and the machine second."""
    def decide(self, b, fresh, cfg=None, enabled="disabled", unit=False):
        cfgp = b.home / ".config/kin_app/kin_config.json"; cfgp.parent.mkdir(parents=True, exist_ok=True)
        if cfg is not None: cfgp.write_text(json.dumps(cfg))
        if unit:
            (b.home / ".config/systemd/user").mkdir(parents=True, exist_ok=True); (b.home / ".config/systemd/user/echo_bloom.service").write_text("[Service]\n")
        s = (f"IS_MACOS=false; SERVICE_NAME=echo_bloom; APP_DIR='{ROOT}'; EB_FRESH={1 if fresh else 0}\n" + fn("_eb_unit_present") + fn("_eb_login_now")
             + fn("_eb_login_decide") + "\n_eb_login_decide\n")
        r = b.run(s, EB_ENABLED=enabled); self.assertEqual(r.returncode, 0, r.stderr); return r.stdout.strip()

    def test_a_first_install_is_never_at_login_whatever_a_stray_file_says(self):
        self.assertEqual(self.decide(box(self), True), "0")
        self.assertEqual(self.decide(box(self), True, cfg={"advanced": {"start_at_login": True}}, enabled="enabled", unit=True), "0")

    def test_an_existing_install_that_starts_at_login_keeps_it(self):
        self.assertEqual(self.decide(box(self), False, cfg={"kin": KIN}, enabled="enabled", unit=True), "1")

    def test_an_existing_install_whose_owner_switched_it_off_stays_off(self):
        self.assertEqual(self.decide(box(self), False, cfg={"kin": KIN, "advanced": {"start_at_login": False}}, enabled="enabled", unit=True), "0")

    def test_an_existing_install_whose_service_was_never_enabled_is_not_switched_on(self):
        self.assertEqual(self.decide(box(self), False, cfg={"kin": KIN}, enabled="disabled", unit=True), "0")

    def test_the_machine_cannot_be_read_but_the_service_file_is_there_keeps_it_on(self):
        b = box(self); (b.stubs / "systemctl").write_text("#!/bin/bash\nexit 1\n")          # no answer at all
        self.assertEqual(self.decide(b, False, cfg={"kin": KIN}, unit=True), "1")

    def test_the_login_is_decided_before_anything_is_deployed_or_enabled(self):
        self.assertLess(SRC.index('EB_LOGIN="$(_eb_login_decide)"'), SRC.index("\ndeploy_scripts\n"))
        self.assertLess(SRC.index('EB_LOGIN="$(_eb_login_decide)"'), SRC.index("\ninstall_service\n"))

    def test_the_update_path_decides_nothing_and_never_disables_the_app(self):
        upd = SRC[SRC.index("_eb_restart_running() {"):][:900]
        self.assertNotIn("EB_LOGIN", upd); self.assertNotRegex(upd, r"disable|enable")


class TheNotice(unittest.TestCase):
    def notice(self, login):
        i = SRC.index('if [[ "${EB_LOGIN:-0}" == "1" ]]; then\n    info "Echo Bloom starts when you sign in')
        j = SRC.index("\ninstall_service\n", i)
        b = box(self)
        r = b.run('info(){ echo "$*"; }; EB_FRESH=0\n' + SRC[i:j], EB_LOGIN=login); self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_off_it_says_the_true_thing_and_where_the_switch_is(self):
        out = self.notice("0")
        self.assertIn("Echo Bloom can run all the time if you want it to (Settings → Advanced → Start at login). By default it only runs when you start it.", out)
        self.assertIn("It is starting now so you can finish setup and name your AI.", out)
        self.assertNotIn("when you sign in", out.replace("Start at login", ""))

    def test_on_it_does_not_claim_it_only_runs_when_started(self):
        out = self.notice("1")
        self.assertIn("starts when you sign in", out); self.assertNotIn("only runs when you start it", out)

    def test_the_notice_and_the_units_read_the_same_variable(self):
        i = SRC.index('if [[ "${EB_LOGIN:-0}" == "1" ]]; then\n    info "Echo Bloom starts when you sign in')
        self.assertIn('"${EB_LOGIN:-0}" == "1"', SRC[i:i + 60])                              # the notice
        for name in ("install_service", "_mac_login_xml"):                                   # and the units
            self.assertIn('"${EB_LOGIN:-0}" == "1"', fn(name), name)

    def test_the_old_untrue_sentences_are_gone(self):
        for gone in ("starts when this computer starts", "auto-starts at login", "auto-starts on boot", "keep running after you log out", "day and night"):
            self.assertNotIn(gone, SRC, gone)

    def test_the_installer_still_opens_the_browser_at_the_end_so_the_person_can_name_their_ai(self):
        self.assertIn("if $APP_UP; then\n    open_browser\nfi", SRC)


class Probe(unittest.TestCase):
    def test_linux_reads_whether_the_app_starts_at_login(self):
        for state, want in (("enabled\n", True), ("disabled\n", False)):
            run = lambda c, s=state: (0 if s.startswith("enabled") else 1, s)
            st = extras.probe_state({"kin": KIN}, run=run, os_name="posix", platform="linux")
            self.assertIs(st["login"], want)

    def test_an_unreadable_machine_is_unknown_and_unknown_is_on(self):
        st = extras.probe_state({"kin": KIN}, run=lambda c: (None, ""), os_name="posix", platform="linux")
        self.assertIsNone(st["login"]); self.assertTrue(extras.derive_block(st)["advanced"]["start_at_login"])

    def test_mac_reads_run_at_load_from_the_app_plist(self):
        for rl, want in ((True, True), (False, False)):
            d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
            (d / "com.everysynthetic.echobloom.app.plist").write_bytes(plistlib.dumps({"Label": "x", "RunAtLoad": rl}))
            st = extras.probe_state({"kin": KIN}, run=lambda c: (0, ""), platform="darwin", agents_dir=d)
            self.assertIs(st["login"], want)
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.assertIsNone(extras.probe_state({"kin": KIN}, run=lambda c: (0, ""), platform="darwin", agents_dir=d)["login"])

    def test_windows_is_unknown_so_an_existing_windows_install_is_left_as_it_is(self):
        st = extras.probe_state({"kin": KIN}, os_name="nt")
        self.assertIsNone(st["login"]); self.assertTrue(extras.derive_block(st)["advanced"]["start_at_login"])

    def test_an_existing_install_that_does_not_start_at_login_is_recorded_off(self):
        self.assertFalse(extras.derive_block({"login": False, "kin_count": 1})["advanced"]["start_at_login"])


class Decision(unittest.TestCase):
    def cfgfile(self, cfg):
        p = Path(tempfile.mkdtemp()) / "kin_config.json"; self.addCleanup(shutil.rmtree, p.parent, True)
        if cfg is not None: p.write_text(cfg if isinstance(cfg, str) else json.dumps(cfg))
        return p

    def test_fresh_wins_over_everything(self):
        self.assertFalse(extras.login_wanted(self.cfgfile({"advanced": {"start_at_login": True}}), fresh=True, unit_present=True))

    def test_the_config_answer_wins_over_the_machine(self):
        self.assertFalse(extras.login_wanted(self.cfgfile({"advanced": {"start_at_login": False}}), unit_present=True))
        self.assertTrue(extras.login_wanted(self.cfgfile({"advanced": {"start_at_login": True}}), unit_present=False))

    def test_no_answer_keeps_what_the_machine_does(self):
        self.assertTrue(extras.login_wanted(self.cfgfile({"kin": KIN}), unit_present=True))
        self.assertFalse(extras.login_wanted(self.cfgfile({"kin": KIN}), unit_present=False))

    def test_a_damaged_or_missing_config_never_switches_off_what_runs(self):
        for cfg in ("{not json", None, {"advanced": {"start_at_login": "no"}}):
            self.assertTrue(extras.login_wanted(self.cfgfile(cfg), unit_present=True), cfg)

    def test_a_new_install_writes_it_off(self):
        self.assertFalse(extras.fresh_block()["advanced"]["start_at_login"])
        self.assertFalse(extras.advanced_on(extras.merge_fresh({}), "start_at_login"))
        self.assertTrue(extras.advanced_on({}, "start_at_login"))                           # no block: as before


class FakeSystemd:
    def __init__(self, fail=()): self.calls = []; self.fail = set(fail)
    def __call__(self, cmd):
        self.calls.append(cmd)
        return (1, "Access denied\n") if cmd[-1] in self.fail else (0, "")


class SwitchLinux(unittest.TestCase):
    def test_on_enables_the_app_and_its_store_without_touching_what_is_running(self):
        sd = FakeSystemd(); r = eu.apply("start_at_login", True, "linux", run=sd); self.assertTrue(r["ok"], r)
        self.assertEqual(sd.calls, [["systemctl", "--user", "enable", "echo_bloom.service"], ["systemctl", "--user", "enable", "echo_bloom_vault.service"]])

    def test_off_disables_both_and_never_stops_the_app_you_are_using(self):
        sd = FakeSystemd(); r = eu.apply("start_at_login", False, "linux", run=sd); self.assertTrue(r["ok"], r)
        self.assertEqual([c[2] for c in sd.calls], ["disable", "disable"])
        for c in sd.calls: self.assertNotIn("--now", c); self.assertNotIn("stop", c)

    def test_a_failure_on_the_second_unit_puts_the_first_back(self):
        sd = FakeSystemd(fail=["echo_bloom_vault.service"]); r = eu.apply("start_at_login", True, "linux", run=sd)
        self.assertFalse(r["ok"]); self.assertIn("echo_bloom_vault.service", r["detail"])
        self.assertEqual(sd.calls[-1], ["systemctl", "--user", "disable", "echo_bloom.service"])


class SwitchMac(unittest.TestCase):
    def agents(self, rl=True):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        for n in ("app", "vault"):
            data = {"Label": n, "ProgramArguments": ["/x"]}
            if rl: data.update(RunAtLoad=True, KeepAlive={"SuccessfulExit": False})
            else: data.update(RunAtLoad=False)
            (d / f"{eu.PREFIX}.{n}.plist").write_bytes(plistlib.dumps(data))
        return d

    def test_off_rewrites_both_plists_and_unloads_nothing(self):
        d = self.agents(); calls = []
        r = eu.apply("start_at_login", False, "mac", run=lambda c: calls.append(c) or (0, ""), agents_dir=d); self.assertTrue(r["ok"], r)
        for n in ("app", "vault"):
            p = plistlib.loads((d / f"{eu.PREFIX}.{n}.plist").read_bytes()); self.assertIs(p["RunAtLoad"], False); self.assertNotIn("KeepAlive", p)
            self.assertEqual(p["ProgramArguments"], ["/x"])                                  # nothing else touched
        self.assertEqual(calls, [])

    def test_on_sets_run_at_load_and_keep_alive(self):
        d = self.agents(rl=False)
        self.assertTrue(eu.apply("start_at_login", True, "mac", run=lambda c: (0, ""), agents_dir=d)["ok"])
        p = plistlib.loads((d / f"{eu.PREFIX}.app.plist").read_bytes()); self.assertIs(p["RunAtLoad"], True); self.assertEqual(p["KeepAlive"], {"SuccessfulExit": False})

    def test_a_failure_on_the_second_plist_puts_the_first_back_exactly(self):
        d = self.agents(rl=True); app = d / f"{eu.PREFIX}.app.plist"; before = app.read_bytes()
        (d / f"{eu.PREFIX}.vault.plist").write_bytes(b"not a plist at all")               # unreadable: fails after the app's was rewritten
        r = eu.apply("start_at_login", False, "mac", run=lambda c: (0, ""), agents_dir=d)
        self.assertFalse(r["ok"]); self.assertEqual(app.read_bytes(), before)

    def test_a_missing_plist_changes_nothing_and_says_so(self):
        d = self.agents(); (d / f"{eu.PREFIX}.vault.plist").unlink(); before = (d / f"{eu.PREFIX}.app.plist").read_bytes()
        r = eu.apply("start_at_login", False, "mac", run=lambda c: (0, ""), agents_dir=d)
        self.assertFalse(r["ok"]); self.assertEqual((d / f"{eu.PREFIX}.app.plist").read_bytes(), before)


class SwitchWindowsAndPage(unittest.TestCase):
    def test_windows_has_no_switch_until_the_start_menu_launcher_ships(self):
        self.assertFalse(eu.available("start_at_login", "windows")); self.assertTrue(eu.available("start_at_login", "linux")); self.assertTrue(eu.available("start_at_login", "mac"))
        self.assertFalse(eu.apply("start_at_login", True, "windows")["ok"])
        row = [r for r in extras.view({}, kind="windows")["switches"] if r["key"] == "start_at_login"][0]
        self.assertFalse(row["available"]); self.assertEqual(row["label"], "Start at login"); self.assertEqual(row["group"], "advanced")

    def test_the_settings_page_has_an_advanced_panel_and_the_plain_sentence(self):
        t = (ROOT / "templates/settings.html").read_text()
        self.assertIn('<div class="q-overline">Advanced</div>', t); self.assertIn('id="st-adv"', t)
        self.assertIn("By default it only runs when you start it.", t)
        self.assertIn("r.group === 'advanced'", t); self.assertIn("r.group !== 'advanced'", t)


class Route(unittest.TestCase):
    def client(self, cfg, kind="linux"):
        import main
        from fastapi.testclient import TestClient
        d = Path(tempfile.mkdtemp(prefix="eb_login_route_")); self.addCleanup(shutil.rmtree, d, True)
        self.p = d / "kin_config.json"; self.p.write_text(json.dumps(cfg)); self.sd = FakeSystemd()
        prior = main.app.dependency_overrides.get(main.require_auth)
        main.app.dependency_overrides[main.require_auth] = lambda: True
        self.addCleanup(lambda: (main.app.dependency_overrides.pop(main.require_auth, None) if prior is None
                                 else main.app.dependency_overrides.__setitem__(main.require_auth, prior)))
        for patch in (mock.patch.object(main, "_KIN_CONFIG_PATH", self.p), mock.patch.object(main.cl, "reload_config", lambda: None),
                      mock.patch.object(eu, "platform_kind", lambda os_name=None, platform=None: kind), mock.patch.object(eu, "_run", self.sd)):
            patch.start(); self.addCleanup(patch.stop)
        return TestClient(main.app, raise_server_exceptions=False)

    def test_switching_it_on_changes_the_units_first_then_records_it(self):
        c = self.client(dict(kin=KIN, **extras.fresh_block()))
        r = c.post("/api/extras", json={"group": "advanced", "key": "start_at_login", "on": True}); self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([x[2] for x in self.sd.calls], ["enable", "enable"])
        self.assertIs(json.loads(self.p.read_text())["advanced"]["start_at_login"], True)

    def test_a_unit_failure_leaves_the_flag_as_it_was_and_says_why(self):
        c = self.client(dict(kin=KIN, **extras.fresh_block())); self.sd.fail = {"echo_bloom_vault.service"}
        r = c.post("/api/extras", json={"group": "advanced", "key": "start_at_login", "on": True})
        self.assertEqual(r.status_code, 409); self.assertIn("nothing was changed", r.text.lower())
        self.assertIs(json.loads(self.p.read_text())["advanced"]["start_at_login"], False)

    def test_on_windows_it_refuses_and_changes_nothing(self):
        c = self.client(dict(kin=KIN, **extras.fresh_block()), kind="windows")
        r = c.post("/api/extras", json={"group": "advanced", "key": "start_at_login", "on": True})
        self.assertEqual(r.status_code, 409); self.assertEqual(self.sd.calls, [])
        self.assertIs(json.loads(self.p.read_text())["advanced"]["start_at_login"], False)

    def test_an_old_config_with_no_block_reads_it_as_on_and_switching_off_records_the_rest_as_they_were(self):
        c = self.client({"kin": KIN})
        rows = {r["key"]: r for r in c.get("/api/extras").json()["switches"]}; self.assertTrue(rows["start_at_login"]["on"])
        self.assertEqual(c.post("/api/extras", json={"group": "advanced", "key": "start_at_login", "on": False}).status_code, 200)
        cfg = json.loads(self.p.read_text()); self.assertIs(cfg["advanced"]["start_at_login"], False); self.assertIn("extras", cfg)


class Panel(unittest.TestCase):
    """The panel is the launcher: opening it starts the app when it is stopped, and opens the browser once it answers."""
    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec = importlib.util.spec_from_file_location("eb_panel", ROOT / "echo_bloom_panel.py"); cls.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(cls.m)

    def run_it(self, states, answering=True):
        calls = []; it = iter(states)
        status = lambda: next(it, states[-1])
        out = self.m.ensure_running(status=status, control=lambda a: calls.append(("control", a)), open_page=lambda: calls.append(("open",)),
                                    answering=lambda: answering, sleep=lambda s: None, wait=5)
        return out, calls

    def test_stopped_it_starts_it_then_opens_the_browser_once(self):
        out, calls = self.run_it(["inactive", "activating", "active"])
        self.assertEqual(out, "started"); self.assertEqual(calls, [("control", "start"), ("open",)])

    def test_already_running_it_changes_nothing_and_opens_nothing(self):
        for s in ("active", "activating"):
            out, calls = self.run_it([s]); self.assertEqual((out, calls), ("already-running", []))

    def test_it_never_opens_a_browser_onto_an_app_that_is_not_answering(self):
        out, calls = self.run_it(["inactive", "active"], answering=False)
        self.assertEqual(out, "did-not-start"); self.assertEqual(calls, [("control", "start")])

    def test_the_panel_runs_it_on_launch(self):
        t = (ROOT / "echo_bloom_panel.py").read_text()
        self.assertIn("threading.Thread(target=ensure_running, daemon=True).start()", t)


if __name__ == "__main__":
    unittest.main()
