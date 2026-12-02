"""Extras (quiet-watcher step E0, 2026-12-01).

The rule these tests protect: an existing customer loses nothing. A missing or damaged `extras` block means
every feature behaves as before (ON); the update records the block from the machine's real state; only a
first install starts with everything off; no other key in kin_config.json is ever touched.
"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import extras  # noqa: E402

KIN = [{"name": "Ada", "model": "llama3.2:3b", "core_memories": ["I like rivers"], "voice": "v1"}]


def cfg_file(d, cfg, name="kin_config.json"):
    p = Path(d) / name
    p.write_text(json.dumps(cfg))
    return p


def fake_systemctl(enabled):
    """run(cmd) answering `systemctl --user is-enabled UNIT` from a dict unit -> True/False/None(error)."""
    def run(cmd):
        unit = cmd[-1]
        v = enabled.get(unit, False)
        if v is None:
            return None, ""
        return (0, "enabled\n") if v else (1, "disabled\n")
    return run


class Fallback(unittest.TestCase):
    def test_no_block_means_every_extra_is_on(self):
        for cfg in ({}, {"kin": KIN}, {"extras": None}, {"extras": "off"}, {"extras": []}, None):
            for k in extras.EXTRA_KEYS:
                self.assertTrue(extras.is_on(cfg, k), (cfg, k))
            self.assertTrue(extras.advanced_on(cfg, "cluster"))

    def test_a_missing_key_in_a_block_is_on_not_off(self):
        self.assertTrue(extras.is_on({"extras": {"wander": False}}, "news"))
        self.assertFalse(extras.is_on({"extras": {"wander": False}}, "wander"))

    def test_only_a_real_false_turns_one_off(self):
        for junk in (0, "", "no", None, "false", []):
            self.assertTrue(extras.is_on({"extras": {"wander": junk}}, "wander"), junk)

    def test_unknown_key_is_an_error_not_a_silent_on(self):
        with self.assertRaises(KeyError):
            extras.is_on({}, "teleport")

    def test_fresh_block_is_everything_off(self):
        b = extras.fresh_block()
        self.assertEqual(set(b["extras"]), set(extras.EXTRA_KEYS))
        self.assertTrue(all(v is False for v in b["extras"].values()))
        self.assertEqual(b["advanced"], {"cluster": False, "start_at_login": False})

    def test_view_lists_every_switch_with_a_plain_label(self):
        v = extras.view({})
        self.assertFalse(v["recorded"])
        self.assertEqual([r["key"] for r in v["switches"]], list(extras.EXTRA_KEYS) + ["cluster", "start_at_login"])
        self.assertIn("Thinks while you're away", [r["label"] for r in v["switches"]])
        self.assertTrue(all(r["on"] for r in v["switches"]))


class Derive(unittest.TestCase):
    def test_existing_install_keeps_what_it_runs(self):
        b = extras.derive_block({"wander": True, "reflection": True, "pulse": True, "kin_count": 1})
        self.assertEqual(b["extras"], {"wander": True, "reflection": True, "pulse": True, "more_ais": False,
                                       "naming_ritual": True, "news": True})
        self.assertEqual(b["advanced"], {"cluster": True, "start_at_login": True})   # no "login" in the state: unknown is ON

    def test_a_unit_that_is_really_off_is_recorded_off(self):
        b = extras.derive_block({"wander": False, "reflection": False, "pulse": True, "kin_count": 3})
        self.assertFalse(b["extras"]["wander"]); self.assertFalse(b["extras"]["reflection"])
        self.assertTrue(b["extras"]["more_ais"])

    def test_what_we_cannot_read_is_carried_as_on(self):
        b = extras.derive_block({"wander": None, "reflection": None, "pulse": None, "kin_count": 0})
        self.assertTrue(b["extras"]["wander"] and b["extras"]["reflection"] and b["extras"]["pulse"])


class Probe(unittest.TestCase):
    def test_linux_reads_the_three_units(self):
        run = fake_systemctl({"echo_bloom_wander.service": True, "echo_bloom_reflect.timer": False,
                              "echo_bloom_pulse.service": True})
        st = extras.probe_state({"kin": KIN}, run=run, os_name="posix", platform="linux")
        self.assertEqual((st["wander"], st["reflection"], st["pulse"], st["kin_count"]), (True, False, True, 1))

    def test_linux_without_systemctl_is_unknown_not_off(self):
        st = extras.probe_state({"kin": KIN}, run=lambda c: (None, ""), os_name="posix", platform="linux")
        self.assertEqual((st["wander"], st["reflection"], st["pulse"]), (None, None, None))
        b = extras.derive_block(st)
        self.assertTrue(b["extras"]["wander"])

    def test_windows_wander_follows_whether_an_ai_exists_and_nothing_else_runs_there(self):
        # read from a real Windows 11 install (Release B VM run, 2026-12-01): nothing runs the nightly note or the pulse
        st = extras.probe_state({"kin": KIN}, os_name="nt")
        self.assertEqual((st["wander"], st["reflection"], st["pulse"]), (True, False, False))
        self.assertFalse(extras.probe_state({"kin": []}, os_name="nt")["wander"])
        b = extras.derive_block(st)
        self.assertFalse(b["extras"]["reflection"] or b["extras"]["pulse"])      # recorded as what it really is
        self.assertTrue(b["extras"]["wander"])

    def test_an_existing_windows_install_is_not_told_its_nightly_note_is_on(self):
        d = Path(tempfile.mkdtemp()) / "kin_config.json"; d.write_text(json.dumps({"kin": KIN}))
        extras.migrate(d, probe=lambda c: extras.probe_state(c, os_name="nt"))
        e = json.loads(d.read_text())["extras"]
        self.assertEqual((e["wander"], e["reflection"], e["pulse"]), (True, False, False))

    def test_linux_empty_or_bus_error_output_is_unknown_whatever_the_exit_code(self):
        for rc, out in ((1, ""), (0, ""), (1, "Failed to connect to bus: No medium found\n"), (3, "inactive\n")):
            st = extras.probe_state({"kin": KIN}, run=lambda c, rc=rc, out=out: (rc, out), os_name="posix", platform="linux")
            self.assertEqual((st["wander"], st["reflection"], st["pulse"]), (None, None, None), (rc, out))

    def test_linux_only_the_explicit_words_mean_off(self):
        for out in ("disabled\n", "masked\n", "not-found\n",
                    "Failed to get unit file state for echo_bloom_wander.service: No such file or directory\n"):
            st = extras.probe_state({"kin": KIN}, run=lambda c, out=out: (1, out), os_name="posix", platform="linux")
            self.assertIs(st["wander"], False, out)

    def _mac(self, plists, listed, agents_exist=True, launchctl_ok=True):
        d = Path(tempfile.mkdtemp(prefix="eb_agents_"))
        if not agents_exist:
            d = d / "missing"
        else:
            for n in plists:
                (d / f"com.everysynthetic.echobloom.{n}.plist").write_text("<plist/>")
        out = "".join(f"1\t0\tcom.everysynthetic.echobloom.{n}\n" for n in listed)
        run = (lambda c: (0, out)) if launchctl_ok else (lambda c: (None, ""))
        return extras.probe_state({"kin": KIN}, run=run, os_name="posix", platform="darwin", agents_dir=d)

    def test_mac_an_installed_plist_counts_even_if_not_loaded_yet(self):
        st = self._mac(plists=["wander", "reflect", "pulse"], listed=[])
        self.assertEqual((st["wander"], st["reflection"], st["pulse"]), (True, True, True))

    def test_mac_off_only_when_no_plist_and_nothing_loaded(self):
        st = self._mac(plists=["pulse"], listed=[])
        self.assertEqual((st["wander"], st["reflection"], st["pulse"]), (False, False, True))

    def test_mac_loaded_without_a_plist_still_counts_and_unreadable_is_unknown(self):
        self.assertTrue(self._mac(plists=[], listed=["wander"])["wander"])
        st = self._mac(plists=[], listed=[], agents_exist=False)
        self.assertEqual((st["wander"], st["reflection"], st["pulse"]), (None, None, None))
        st = self._mac(plists=[], listed=[], launchctl_ok=False)
        self.assertIsNone(st["wander"])


class Migrate(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="eb_extras_")
        self.state = {"wander": True, "reflection": False, "pulse": True, "kin_count": 2}

    def rich(self):
        return {"nodes": [{"name": "Local", "ip": "localhost"}], "kin": KIN + [{"name": "Bo", "model": "m"}],
                "owner": {"name": "A"}, "vault_url": "http://localhost:8765", "wander_web": False,
                "wander_roots": ["/home/a/books"], "future_key": {"a": [1, 2]}}

    def test_migrates_from_state_and_changes_nothing_else(self):
        before = self.rich(); p = cfg_file(self.d, before)
        self.assertEqual(extras.migrate(p, state=self.state), "migrated")
        after = json.loads(p.read_text())
        added = {"extras", "advanced"}
        self.assertEqual({k: v for k, v in after.items() if k not in added}, before)   # every old key, byte-for-byte equal
        self.assertEqual(after["extras"]["wander"], True)
        self.assertEqual(after["extras"]["reflection"], False)
        self.assertEqual(after["extras"]["more_ais"], True)

    def test_the_backup_is_the_untouched_original(self):
        before = self.rich(); p = cfg_file(self.d, before)
        original = p.read_bytes()
        extras.migrate(p, state=self.state)
        self.assertEqual((Path(self.d) / extras.BACKUP_NAME).read_bytes(), original)

    def test_second_run_is_a_no_op_and_keeps_the_first_backup(self):
        p = cfg_file(self.d, self.rich()); original = p.read_bytes()
        extras.migrate(p, state=self.state)
        once = p.read_bytes()
        self.assertEqual(extras.migrate(p, state=dict(self.state, wander=False)), "already-recorded")
        self.assertEqual(p.read_bytes(), once)
        self.assertEqual((Path(self.d) / extras.BACKUP_NAME).read_bytes(), original)

    def test_an_unreadable_file_is_left_exactly_as_it_is(self):
        p = Path(self.d) / "kin_config.json"; p.write_text("{not json")
        self.assertEqual(extras.migrate(p, state=self.state), "unreadable")
        self.assertEqual(p.read_text(), "{not json")
        self.assertFalse((Path(self.d) / extras.BACKUP_NAME).exists())

    def test_no_file_and_no_ai_yet_write_nothing(self):
        p = Path(self.d) / "kin_config.json"
        self.assertEqual(extras.migrate(p, state=self.state), "missing"); self.assertFalse(p.exists())
        cfg_file(self.d, {"nodes": [], "kin": [], "owner": {}})
        self.assertEqual(extras.migrate(p, state=self.state), "no-ai-yet")
        self.assertNotIn("extras", json.loads(p.read_text()))

    def test_it_reads_the_machine_when_no_state_is_given(self):
        p = cfg_file(self.d, {"kin": KIN})
        run = fake_systemctl({"echo_bloom_wander.service": False, "echo_bloom_reflect.timer": True,
                              "echo_bloom_pulse.service": True})
        probe = lambda cfg: extras.probe_state(cfg, run=run, os_name="posix", platform="linux")
        self.assertEqual(extras.migrate(p, probe=probe), "migrated")
        e = json.loads(p.read_text())["extras"]
        self.assertEqual((e["wander"], e["reflection"], e["pulse"]), (False, True, True))

    def test_no_key_is_ever_removed_even_for_odd_files(self):
        odd = {"kin": [{"name": "A"}, "junk", 7], "weird": None, "list": [1]}
        p = cfg_file(self.d, odd)
        extras.migrate(p, state=self.state)
        after = json.loads(p.read_text())
        for k, v in odd.items():
            self.assertEqual(after[k], v)


class ConcurrentWrite(unittest.TestCase):
    """Something else (wander settings, the wizard) writes kin_config.json while we probe: its change must survive."""
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="eb_extras_")
        self.p = cfg_file(self.d, {"kin": KIN})

    def edit_during(self, key, value):
        def probe(cfg):
            c = json.loads(self.p.read_text()); c[key] = value; self.p.write_text(json.dumps(c))
            return {"wander": True, "reflection": True, "pulse": True, "kin_count": 1}
        return probe

    def test_migrate_keeps_a_change_made_while_it_was_probing(self):
        self.assertEqual(extras.migrate(self.p, probe=self.edit_during("wander_roots", ["/home/a/books"])), "migrated")
        c = json.loads(self.p.read_text())
        self.assertEqual(c["wander_roots"], ["/home/a/books"]); self.assertIn("extras", c)

    def test_migrate_stands_down_if_a_block_appeared_meanwhile(self):
        probe = self.edit_during("extras", {"wander": False, "reflection": False, "naming_ritual": False,
                                            "more_ais": False, "news": False, "pulse": False})
        self.assertEqual(extras.migrate(self.p, probe=probe), "already-recorded")
        self.assertFalse(json.loads(self.p.read_text())["extras"]["wander"])

    def test_set_switch_keeps_a_change_made_while_it_probed(self):
        def probe(cfg):
            c = json.loads(self.p.read_text()); c["wander_web"] = False; self.p.write_text(json.dumps(c))
            return {"wander": True, "reflection": True, "pulse": True, "kin_count": 1}
        with mock.patch.object(extras, "probe_state", probe):
            extras.set_switch(self.p, "extras", "news", False)
        c = json.loads(self.p.read_text())
        self.assertFalse(c["wander_web"]); self.assertFalse(c["extras"]["news"]); self.assertTrue(c["extras"]["wander"])


class Fresh(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="eb_extras_")

    def test_first_install_gets_everything_off(self):
        p = Path(self.d) / "kin_config.json"
        self.assertEqual(extras.fresh(p), "fresh")
        c = json.loads(p.read_text())
        self.assertTrue(all(v is False for v in c["extras"].values())); self.assertFalse(c["advanced"]["cluster"])

    def test_it_keeps_a_config_the_installer_just_wrote(self):
        p = cfg_file(self.d, {"kin": KIN, "nodes": [], "owner": {"n": 1}})
        self.assertEqual(extras.fresh(p), "fresh")
        c = json.loads(p.read_text())
        self.assertEqual(c["kin"], KIN); self.assertEqual(c["owner"], {"n": 1})

    def test_an_existing_block_is_never_overwritten(self):
        cfg = {"kin": KIN, "extras": {"wander": True}, "advanced": {"cluster": True}}
        p = cfg_file(self.d, cfg)
        self.assertEqual(extras.fresh(p), "already-recorded")
        self.assertEqual(json.loads(p.read_text()), cfg)

    def test_an_older_backup_is_never_overwritten(self):
        p = cfg_file(self.d, {"kin": KIN}); bak = Path(self.d) / extras.BACKUP_NAME
        bak.write_text("THE TRUE ORIGINAL")
        extras.fresh(p)
        self.assertEqual(bak.read_text(), "THE TRUE ORIGINAL")

    def test_an_unreadable_file_is_not_replaced(self):
        p = Path(self.d) / "kin_config.json"; p.write_text("{oops")
        self.assertEqual(extras.fresh(p), "unreadable"); self.assertEqual(p.read_text(), "{oops")


class SetSwitch(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="eb_extras_")

    def test_flips_exactly_one_key(self):
        cfg = dict(kin=KIN, **extras.fresh_block()); p = cfg_file(self.d, cfg)
        out = extras.set_switch(p, "extras", "wander", True)
        c = json.loads(p.read_text())
        self.assertTrue(c["extras"]["wander"])
        self.assertTrue(all(v is False for k, v in c["extras"].items() if k != "wander"))
        self.assertEqual(c["kin"], KIN)
        self.assertTrue(next(r for r in out["switches"] if r["key"] == "wander")["on"])

    def test_switching_one_off_on_an_unrecorded_install_does_not_switch_the_others_off(self):
        p = cfg_file(self.d, {"kin": KIN}); run = fake_systemctl({})
        with mock.patch.object(extras, "probe_state", lambda cfg: {"wander": True, "reflection": True, "pulse": True, "kin_count": 1}):
            extras.set_switch(p, "extras", "news", False)
        e = json.loads(p.read_text())["extras"]
        self.assertFalse(e["news"])
        self.assertTrue(e["wander"] and e["reflection"] and e["pulse"] and e["naming_ritual"])

    def test_refuses_unknown_switches_and_non_booleans_and_unreadable_files(self):
        p = cfg_file(self.d, {"kin": KIN})
        for g, k in (("extras", "teleport"), ("nope", "wander"), ("advanced", "wander")):
            with self.assertRaises(KeyError): extras.set_switch(p, g, k, True)
        for v in ("true", 1, None):
            with self.assertRaises(ValueError): extras.set_switch(p, "extras", "wander", v)
        bad = Path(self.d) / "bad.json"; bad.write_text("{")
        with self.assertRaises(RuntimeError): extras.set_switch(bad, "extras", "wander", True)
        self.assertEqual(bad.read_text(), "{")


class Cli(unittest.TestCase):
    def run_cli(self, *a):
        return subprocess.run([sys.executable, str(ROOT / "scripts/extras.py"), *a], capture_output=True, text=True)

    def test_fresh_migrate_show_through_the_command_line_install_sh_uses(self):
        d = tempfile.mkdtemp(prefix="eb_extras_"); p = Path(d) / "kin_config.json"
        r = self.run_cli("fresh", str(p)); self.assertEqual((r.returncode, r.stdout.strip()), (0, "fresh"))
        r = self.run_cli("migrate", str(p)); self.assertEqual(r.stdout.strip(), "already-recorded")
        r = self.run_cli("show", str(p)); self.assertTrue(json.loads(r.stdout)["recorded"])
        self.assertEqual(self.run_cli("bogus").returncode, 2)


class Routes(unittest.TestCase):
    def client(self, cfg):
        import main
        from fastapi.testclient import TestClient
        d = tempfile.mkdtemp(prefix="eb_extras_"); p = cfg_file(d, cfg)
        self.main, self.p = main, p
        prior = main.app.dependency_overrides.get(main.require_auth)
        main.app.dependency_overrides[main.require_auth] = lambda: True
        self.addCleanup(lambda: (main.app.dependency_overrides.pop(main.require_auth, None) if prior is None
                                 else main.app.dependency_overrides.__setitem__(main.require_auth, prior)))
        patch = mock.patch.object(main, "_KIN_CONFIG_PATH", p); patch.start(); self.addCleanup(patch.stop)
        rl = mock.patch.object(main.cl, "reload_config", lambda: None); rl.start(); self.addCleanup(rl.stop)
        return TestClient(main.app, raise_server_exceptions=False)

    def test_settings_page_renders_and_is_in_the_nav(self):
        r = self.client({"kin": KIN}).get("/settings")
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertIn("/api/extras", r.text); self.assertIn('href="/settings"', r.text)

    def test_api_shows_unrecorded_install_as_all_on(self):
        d = self.client({"kin": KIN}).get("/api/extras").json()
        self.assertFalse(d["recorded"]); self.assertTrue(all(r["on"] for r in d["switches"]))

    def test_api_shows_fresh_block_as_all_off(self):
        d = self.client(dict(kin=KIN, **extras.fresh_block())).get("/api/extras").json()
        self.assertTrue(d["recorded"]); self.assertFalse(any(r["on"] for r in d["switches"]))

    def test_post_flips_one_switch_and_validates(self):
        c = self.client(dict(kin=KIN, **extras.fresh_block()))
        r = c.post("/api/extras", json={"group": "extras", "key": "news", "on": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(json.loads(self.p.read_text())["extras"]["news"])
        for bad in ({"group": "extras", "key": "nope", "on": True}, {"group": "extras", "key": "news", "on": "yes"}, {}):
            self.assertEqual(c.post("/api/extras", json=bad).status_code, 400, bad)

    def test_post_on_an_unreadable_config_changes_nothing(self):
        c = self.client({"kin": KIN}); self.p.write_text("{broken")
        self.assertEqual(c.post("/api/extras", json={"group": "extras", "key": "news", "on": False}).status_code, 409)
        self.assertEqual(self.p.read_text(), "{broken")

    def test_both_routes_need_the_login(self):
        import main
        from fastapi.testclient import TestClient
        prior = main.app.dependency_overrides.pop(main.require_auth, None)
        try:
            c = TestClient(main.app, raise_server_exceptions=False, follow_redirects=False)
            self.assertNotEqual(c.get("/api/extras").status_code, 200)
            self.assertNotEqual(c.post("/api/extras", json={"group": "extras", "key": "news", "on": True}).status_code, 200)
            self.assertNotEqual(c.get("/settings").status_code, 200)
        finally:
            if prior is not None:
                main.app.dependency_overrides[main.require_auth] = prior

    def test_the_wizards_first_autosave_writes_the_all_off_block_too(self):
        # the setup page autosaves mid-wizard, so THIS is usually the call that creates the config
        import main
        from fastapi.testclient import TestClient
        d = Path(tempfile.mkdtemp(prefix="eb_extras_"))
        with mock.patch.object(main.Path, "home", classmethod(lambda cls: d)):
            prior = main.app.dependency_overrides.get(main.require_auth)
            main.app.dependency_overrides[main.require_auth] = lambda: True
            try:
                with mock.patch.object(main.cl, "reload_config", lambda: None), mock.patch.object(main.auth, "mark_setup_complete", lambda: None):
                    c = TestClient(main.app, raise_server_exceptions=False)
                    r = c.post("/api/onboard/autosave", json={"kin": [{"name": "Ada", "model": "m"}], "nodes": []})
                    self.assertEqual(r.status_code, 200, r.text)
                    cfgp = d / ".config/kin_app/kin_config.json"
                    cfg = json.loads(cfgp.read_text())
                    self.assertTrue(all(v is False for v in cfg["extras"].values())); self.assertIs(cfg["wander_web"], False)
                    extras.set_switch(cfgp, "extras", "news", True)
                    c.post("/api/onboard/autosave", json={"kin": [{"name": "Ada", "model": "m"}], "nodes": []})
                    self.assertTrue(json.loads(cfgp.read_text())["extras"]["news"])               # a later autosave never resets it
                    cfgp.write_text(json.dumps({"kin": KIN, "nodes": [], "owner": {}}))           # an existing install: no block invented
                    c.post("/api/onboard/autosave", json={"kin": [{"name": "Ada", "model": "m"}], "nodes": []})
                    self.assertNotIn("extras", json.loads(cfgp.read_text()))
            finally:
                if prior is None: main.app.dependency_overrides.pop(main.require_auth, None)
                else: main.app.dependency_overrides[main.require_auth] = prior

    def test_onboarding_a_brand_new_config_writes_the_all_off_block_and_an_old_one_is_left_alone(self):
        # E1: the Windows autostart and the Linux/Mac installer both honour the flags now, so a first
        # install may start with everything off and Settings still tells the truth.
        import main
        from fastapi.testclient import TestClient
        d = Path(tempfile.mkdtemp(prefix="eb_extras_"))
        with mock.patch.object(main.Path, "home", classmethod(lambda cls: d)):
            prior = main.app.dependency_overrides.get(main.require_auth)
            main.app.dependency_overrides[main.require_auth] = lambda: True
            try:
                with mock.patch.object(main.cl, "reload_config", lambda: None), mock.patch.object(main.auth, "mark_setup_complete", lambda: None):
                    c = TestClient(main.app, raise_server_exceptions=False)
                    r = c.post("/api/onboard/save", json={"kin": [{"name": "Ada", "model": "m"}], "nodes": [], "owner": {}})
                    self.assertEqual(r.status_code, 200, r.text)
                    cfgp = d / ".config/kin_app/kin_config.json"
                    e = json.loads(cfgp.read_text())["extras"]
                    self.assertTrue(all(v is False for v in e.values()))
                    extras.set_switch(cfgp, "extras", "news", True)             # a second save keeps what was switched on
                    c.post("/api/onboard/save", json={"kin": [{"name": "Ada", "model": "m"}], "nodes": [], "owner": {}})
                    self.assertTrue(json.loads(cfgp.read_text())["extras"]["news"])
                    cfgp.write_text(json.dumps({"kin": KIN, "nodes": [], "owner": {}}))   # an old install: no block, saving must not invent one
                    c.post("/api/onboard/save", json={"kin": [{"name": "Ada", "model": "m"}], "nodes": [], "owner": {}})
                    self.assertNotIn("extras", json.loads(cfgp.read_text()))
            finally:
                if prior is None: main.app.dependency_overrides.pop(main.require_auth, None)
                else: main.app.dependency_overrides[main.require_auth] = prior


class Wiring(unittest.TestCase):
    def test_install_sh_writes_the_all_off_block_only_on_a_first_install_and_after_seeding(self):
        s = (ROOT / "install.sh").read_text()
        i = s.index('EB_FRESH=0; [[ -f "$HOME/.config/kin_app/kin_config.json" ]] || EB_FRESH=1')
        j = s.index('seed_config "$SELECTED_MODEL" "$RITUAL_NAME"')
        k = s.index('scripts/extras.py" fresh')
        self.assertLess(i, s.index("\ndeploy_scripts\n", i)); self.assertLess(j, k)       # decided before anything is enabled
        self.assertIn('if [[ "$EB_FRESH" == "1" ]]; then', s[j:k + 60])

    def test_startup_records_extras_without_ever_stopping_the_app(self):
        s = (ROOT / "main.py").read_text()
        i = s.index("import extras as _extras\n        res = await asyncio.to_thread(_extras.migrate")
        self.assertIn("except Exception:", s[i:i + 600])


if __name__ == "__main__":
    unittest.main()
