"""The Linux install that failed on 2026-12-01 (curl | bash on the Unicorn): the naming ritual ran on a new install, the prompts read from the pipe,
a half install was called up to date, and the power notice was untrue. Each fix is pinned here, run for real where it can be."""
import json, os, pty, re, select, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_install_update import Box  # noqa: E402

SRC = (ROOT / "install.sh").read_text()


def fn(name):
    m = re.search(rf"^{re.escape(name)}\(\) \{{.*?^\}}", SRC, re.S | re.M)
    assert m, name
    return m.group(0)


def one_liners(*names):
    out = []
    for n in names:
        m = re.search(rf"^{re.escape(n)}\(\) \{{.*$", SRC, re.M); out.append(m.group(0))
    return "\n".join(out)


HELPERS = one_liners("_tty_ok", "_tty_src") + "\n" + fn("_ask")


def run_with_pipe_and_tty(script, pipe_text, typed=None, timeout=10):
    """bash running `script` with stdin = a PIPE holding pipe_text (as under curl | bash). If `typed` is given the process has a
    controlling terminal and `typed` is what the person types; if None it has no terminal at all (setsid)."""
    r, w = os.pipe(); os.write(w, pipe_text.encode()); os.close(w)
    if typed is None:                                  # a new session has no controlling terminal: /dev/tty cannot be opened
        p = subprocess.Popen(["bash", "-c", script], stdin=r, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        os.close(r)
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:              # a hang is a failure, and must not leave the shell running
            import signal; os.killpg(p.pid, signal.SIGKILL); p.communicate()
            raise AssertionError("the script hung waiting for input that can never come")
        return p.returncode, out, err
    pid, master = pty.fork()
    if pid == 0:
        os.dup2(r, 0); os.close(r)
        os.execvp("bash", ["bash", "-c", script])
    os.close(r)
    out = b""; sent = False; deadline = time.time() + timeout
    while time.time() < deadline:
        ready, _, _ = select.select([master], [], [], 0.2)
        if ready:
            try: chunk = os.read(master, 4096)
            except OSError: break
            if not chunk: break
            out += chunk
            if not sent and b":" in out: os.write(master, typed.encode()); sent = True
        try:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done: break
        except ChildProcessError: break
    try: os.waitpid(pid, 0)
    except ChildProcessError: pass
    return 0, out.decode(errors="replace"), ""


class Prompts(unittest.TestCase):
    def test_with_no_terminal_nothing_is_asked_the_default_is_taken_and_the_script_text_is_not_swallowed(self):
        script = HELPERS + '\n_ask NAME "  Name? [Companion]: "\necho "NAME=[$NAME]"\ncat\n'
        rc, out, err = run_with_pipe_and_tty(script, "NEXT LINE OF THE SCRIPT\n", typed=None)
        self.assertIn("NAME=[]", out)                                              # empty: the caller's own default applies
        self.assertIn("NEXT LINE OF THE SCRIPT", out)                              # the pipe was left alone for whatever reads it next
        self.assertIn("no terminal to ask on", err)                                # and it said so

    def test_under_curl_pipe_bash_the_answer_comes_from_the_terminal_not_the_pipe(self):
        script = HELPERS + '\n_ask NAME "  Name? [Companion]: "\necho "NAME=[$NAME]"\ncat\n'
        rc, out, err = run_with_pipe_and_tty(script, "NEXT LINE OF THE SCRIPT\n", typed="Zeph\n")
        self.assertIn("NAME=[Zeph]", out)
        self.assertIn("NEXT LINE OF THE SCRIPT", out)                              # still there: not eaten by the question

    def test_when_stdin_is_a_terminal_it_is_used(self):
        self.assertIn('[ -t 0 ]', fn("_tty_ok") if "_tty_ok() {\n" in SRC else one_liners("_tty_ok"))

    def test_no_bare_read_is_left_in_the_installer(self):
        lines = [l for l in SRC.splitlines() if re.search(r"\bread\s+-[a-z]*p", l) and "_ask" not in l and not l.lstrip().startswith("#")]
        self.assertEqual([l.strip() for l in lines], ['IFS= read -rp "$__prompt" __ans <"$(_tty_src)" || __ans=""'])      # only _ask itself

    def test_every_question_goes_through_ask(self):
        self.assertGreaterEqual(len(re.findall(r"\b_ask [A-Za-z_]+ ", SRC)), 11)

    def test_whiptail_takes_its_keys_from_the_terminal_and_is_only_used_when_there_is_one(self):
        calls = [i for i, l in enumerate(SRC.splitlines()) if re.search(r"\bwhiptail\s+--", l)]
        self.assertGreaterEqual(len(calls), 2)
        lines = SRC.splitlines()
        for i in calls:
            block = "\n".join(lines[i:i + 8])
            self.assertIn('<"$(_tty_src)"', block, f"whiptail at line {i + 1} still reads the pipe")
        self.assertRegex(SRC, r"\$REAL_TTY && _tty_ok && HAS_WHIPTAIL=true")

    def test_whiptail_really_gets_the_terminal_as_stdin_when_the_script_is_piped(self):
        stub = Path(tempfile.mkdtemp()) / "whiptail"
        flag = Path(tempfile.mkdtemp()) / "stdin_kind"
        stub.write_text(f'#!/bin/bash\nif [ -t 0 ]; then echo TTY > {flag}; else echo PIPE > {flag}; fi\necho 3 >&2\n'); stub.chmod(0o755)
        script = (f'export PATH="{stub.parent}:$PATH"\nHAS_WHIPTAIL=true\n' + HELPERS + "\n" + fn("setup_remote_access")
                  + '\nwarn(){ :; }; report_existing_tunnel(){ :; }; setup_cloudflare(){ :; }; setup_tailscale(){ :; }\nsetup_remote_access\necho DONE\n')
        # the function references whiptail inside $(...) with fd juggling; give it a controlling terminal
        run_with_pipe_and_tty(script, "SCRIPT TEXT\n", typed="\n")
        self.assertEqual(flag.read_text().strip(), "TTY", "whiptail was given the pipe instead of the terminal")

    def test_the_plain_model_picker_does_not_loop_forever_without_a_terminal(self):
        # _ask is replaced by a counter: if the picker ever asks with no terminal, it would ask forever, so the second ask ends the script
        script = (one_liners("_tty_ok", "_tty_src") + "\nASKS=0\n_ask(){ ASKS=$((ASKS+1)); if [ $ASKS -gt 1 ]; then echo LOOPED; exit 9; fi; printf -v \"$1\" ''; }\n"
                  + "info(){ echo \"$*\"; }\nwarn(){ :; }\nbuild_overflow_model_menu(){ :; }\nMODEL_IDS=(\"llama3.2:3b\" \"qwen2.5:7b\")\nOVERFLOW_IDS=()\n"
                  + fn("pick_model_plain") + '\npick_model_plain 8 16\necho "SELECTED=$SELECTED_MODEL"\n')
        rc, out, err = run_with_pipe_and_tty(script, "", typed=None, timeout=10)
        self.assertNotIn("LOOPED", out); self.assertIn("SELECTED=llama3.2:3b", out); self.assertIn("No terminal to ask on", out)

    def test_the_password_step_does_not_hand_the_pipe_to_getpass(self):
        i = SRC.index('python3 "$APP_DIR/setup.py"')
        block = SRC[i - 200:i + 400]
        self.assertIn("if _tty_ok; then", block); self.assertIn('setup.py" <"$(_tty_src)"', block); self.assertIn("set your password there", block)


class NamingRitual(unittest.TestCase):
    BLOCK = re.search(r'# The naming ritual is an Extra[^\n]*\n(?:#[^\n]*\n)*(if [^\n]*; then\n.*?\nfi\n)', SRC, re.S).group(1)       # whatever the condition is, run it

    def run_block(self, fresh, cfg):
        home = Path(tempfile.mkdtemp()); (home / ".config/kin_app").mkdir(parents=True)
        if cfg is not None: (home / ".config/kin_app/kin_config.json").write_text(json.dumps(cfg))
        script = (f'HOME="{home}"; APP_DIR="{ROOT}"; EB_FRESH={fresh}; SELECTED_MODEL=m\n' + fn("_x_wanted")
                  + '\nrun_naming_ritual(){ echo RITUAL; }\n_naming_manual(){ echo MANUAL; }\n' + self.BLOCK)
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout.strip()

    def test_a_new_install_is_asked_for_a_name_and_never_runs_the_ritual(self):
        self.assertEqual(self.run_block(1, None), "MANUAL")
        self.assertEqual(self.run_block(1, {"kin": [], "extras": {"naming_ritual": True}}), "MANUAL")      # even if a stray block says on: it is a first install

    def test_a_re_run_keeps_the_ritual_only_if_the_person_uses_it(self):
        self.assertEqual(self.run_block(0, {"kin": [{"name": "A"}], "extras": {"naming_ritual": False, "wander": False}}), "MANUAL")
        self.assertEqual(self.run_block(0, {"kin": [{"name": "A"}], "extras": {"naming_ritual": True}}), "RITUAL")
        self.assertEqual(self.run_block(0, {"kin": [{"name": "A"}]}), "RITUAL")                             # an old install with no block: as before

    def test_the_manual_name_prompt_asks_for_a_name_only(self):
        body = fn("_naming_manual")
        self.assertIn("_ask RITUAL_NAME", body); self.assertIn("Companion", body); self.assertNotIn("Pronoun:", body)
        self.assertIn('RITUAL_PRONOUN="${RITUAL_PRONOUN:-they}"', body)


class HalfInstall(unittest.TestCase):
    def box(self, unit=True, config="ok"):
        b = Box(); self.addCleanup(b.cleanup)
        u = b.home / ".config/systemd/user/echo_bloom.service"
        if not unit: u.unlink()
        cfg = b.home / ".config/kin_app/kin_config.json"
        if config == "none": cfg.unlink()
        elif config == "empty": cfg.write_text('{"kin": []}')
        elif config == "corrupt": cfg.write_text("{not json")
        return b

    def test_a_finished_install_is_an_update_and_says_what_it_found(self):
        b = self.box(); rc, which = b.run("--which-mode"); self.assertEqual(which.strip().splitlines()[-1], "update")
        rc, out = b.run("--check", active="echo_bloom")
        self.assertIn("Found Echo Bloom 1.0.0", out); self.assertIn("the app's service:     installed", out); self.assertIn("your AI's settings:    present (1 AI)", out)

    def test_an_app_folder_with_no_service_is_not_an_install(self):
        b = self.box(unit=False)
        self.assertEqual(b.run("--which-mode")[1].strip().splitlines()[-1], "install")
        rc, out = b.run("--yes")
        self.assertIn("Your last install didn't finish, so this run will finish it.", out); self.assertIn("the app's service:     MISSING", out)
        self.assertNotIn("up to date", out.split("Your last install didn't finish")[0]); self.assertNotIn("Echo Bloom is up to date", out)
        self.assertIn("Detecting your hardware", out)                               # it went on to do the install steps

    def test_no_ai_settings_means_unfinished_whatever_the_reason(self):
        for how in ("none", "empty", "corrupt"):
            b = self.box(config=how)
            self.assertEqual(b.run("--which-mode")[1].strip().splitlines()[-1], "install", how)
            out = b.run("--yes")[1]
            self.assertIn("didn't finish", out, how); self.assertIn("your AI's settings:    MISSING", out, how)

    def test_the_forced_install_flag_still_forces_it(self):
        b = self.box(); self.assertEqual(b.run("--which-mode", "--install")[1].strip().splitlines()[-1], "install")

    def test_the_state_check_names_both_halves(self):
        body = fn("_eb_install_state")
        self.assertIn("_eb_unit_present", body); self.assertIn("_eb_ai_count", body); self.assertIn("unfinished", body)


class PowerNotice(unittest.TestCase):
    def test_a_new_install_has_no_power_prompt_and_nothing_to_confirm(self):
        for gone in ("Power Notice", "Understood — continue with installation", "runs day and night", "around the clock", "24/7", "keeps your AI running", "even when you're not at the machine"):
            self.assertNotIn(gone, SRC, gone)

    def test_the_wording_is_tied_to_what_the_units_really_do(self):
        # the notice says it starts with the computer / at sign-in and waits: the service must be enabled to start that way on each platform
        self.assertIn("starts when this computer starts or you sign in, and then waits", SRC)
        svc = fn("install_service")
        self.assertIn('systemctl --user enable "${SERVICE_NAME}"', svc)             # Linux: starts with the computer (and linger keeps it)
        self.assertIn("enable-linger", svc)
        self.assertRegex(svc, r"RunAtLoad</key><true/>")                            # macOS: at sign-in
        self.assertIn("Thinks while you're away" if False else "while you're away", SRC)

    def test_the_wander_sentence_is_shown_only_when_it_is_on_for_an_existing_install(self):
        i = SRC.index("Thinking while you're away is on here")
        self.assertIn('[[ "$EB_FRESH" != "1" ]] && _x_wanted wander', SRC[i - 160:i])

    def test_the_notice_claims_nothing_that_would_be_false_when_the_service_is_not_enabled(self):
        # if a future change stops enabling the service, this fails and the sentence must change with it
        self.assertEqual(len(re.findall(r'systemctl --user enable "\$\{SERVICE_NAME\}"', SRC)), 1)


if __name__ == "__main__":
    unittest.main()
