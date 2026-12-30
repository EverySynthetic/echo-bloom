"""While you were away (quiet-watcher step E3, 2026-12-01).

Every place the AI acts on its own writes one content-free line; the list is readable and exportable;
old lines are pruned; a broken log can never stop the AI or the app. The acting scripts are run for real
in a subprocess with a throwaway HOME, so "each actor writes a line" is checked on the actual code paths.
"""
import csv, io, json, os, subprocess, sys, tempfile, textwrap, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT))
import away_log  # noqa: E402

KIN = {"name": "Ada", "model": "m", "host": "http://localhost:11434", "node": "Local", "db": "", "space": ""}


def tmpdb():
    return Path(tempfile.mkdtemp(prefix="eb_away_")) / "away_log.db"


class Log(unittest.TestCase):
    def test_a_line_is_written_and_read_newest_first(self):
        p = tmpdb()
        self.assertTrue(away_log.record("Ada", "read a file", "/home/a/notes.txt", path=p))
        self.assertTrue(away_log.record("Bo", "looked something up on the web", "rivers (wikipedia)", path=p))
        rows = away_log.recent(path=p)
        self.assertEqual([r["actor"] for r in rows], ["Bo", "Ada"])
        self.assertEqual(rows[1]["detail"], "/home/a/notes.txt")
        self.assertEqual(away_log.count(path=p), 2); self.assertEqual(away_log.count("Ada", path=p), 1)
        self.assertEqual(away_log.actors(path=p), ["Ada", "Bo"])

    def test_nothing_acted_means_nothing_written_and_reading_creates_no_file(self):
        p = tmpdb()
        self.assertEqual(away_log.recent(path=p), []); self.assertEqual(away_log.count(path=p), 0)
        self.assertEqual(away_log.export_rows(path=p), []); self.assertFalse(p.exists())

    def test_record_never_raises_even_when_it_cannot_write(self):
        blocker = Path(tempfile.mkdtemp(prefix="eb_away_")) / "afile"; blocker.write_text("x")
        self.assertFalse(away_log.record("Ada", "read a file", "x", path=blocker / "away.db"))    # parent is a file
        for bad in ((None, "x"), ("a", None), ("", "x"), ("a", "")):
            self.assertFalse(away_log.record(*bad, path=tmpdb()))

    def test_detail_is_flattened_and_capped(self):
        p = tmpdb()
        away_log.record("Ada", "read a file", "line one\n\nline   two " + "x" * 1000, path=p)
        d = away_log.recent(path=p)[0]["detail"]
        self.assertNotIn("\n", d); self.assertLessEqual(len(d), away_log.DETAIL_MAX); self.assertTrue(d.startswith("line one line two"))

    def test_old_lines_are_pruned_and_recent_ones_stay(self):
        p = tmpdb(); now = datetime(2026, 12, 1, 12, 0, 0)
        away_log.record("Ada", "old", "", path=p, now=now - timedelta(days=91))
        away_log.record("Ada", "edge", "", path=p, now=now - timedelta(days=89))
        away_log.record("Ada", "new", "", path=p, now=now)                  # this write prunes the 91-day-old one
        self.assertEqual([r["action"] for r in away_log.recent(path=p)], ["new", "edge"])
        away_log.record("Ada", "older", "", path=p, now=now - timedelta(days=200))
        self.assertEqual(away_log.prune(path=p, now=now), 1)
        self.assertEqual(away_log.count(path=p), 2)

    def test_a_runaway_loop_cannot_fill_the_disk(self):
        p = tmpdb()
        with mock.patch.object(away_log, "MAX_ROWS", 5):
            for i in range(12):
                away_log.record("Ada", f"act {i}", "", path=p)
        rows = away_log.recent(limit=100, path=p)
        self.assertLessEqual(len(rows), 6); self.assertEqual(rows[0]["action"], "act 11")

    def test_export_is_every_line_oldest_first(self):
        p = tmpdb()
        for i in range(3):
            away_log.record("Ada", f"act {i}", "", path=p)
        self.assertEqual([r["action"] for r in away_log.export_rows(path=p)], ["act 0", "act 1", "act 2"])


def run_in_box(code, files=None):
    """Run code in a subprocess with a throwaway HOME holding a Kin config. Returns (rows, process)."""
    home = Path(tempfile.mkdtemp(prefix="eb_away_home_")); data = home / "data"
    (home / ".config/kin_app").mkdir(parents=True)
    (home / ".config/kin_app/kin_config.json").write_text(json.dumps(
        {"kin": [KIN], "nodes": [], "owner": {"name": "Sam", "email": "sam@example.org", "gmail_pass": "x"}}))
    env = dict(os.environ, HOME=str(home), ECHO_BLOOM_DATA_DIR=str(data), PYTHONIOENCODING="utf-8")
    pre = f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); sys.path.insert(0, {str(ROOT)!r})\n"
    p = subprocess.run([sys.executable, "-c", pre + textwrap.dedent(code)], env=env, capture_output=True, text=True, timeout=60)
    rows = away_log.export_rows(path=data / "away_log.db")
    return rows, p, home


class ActingPoints(unittest.TestCase):
    def test_wander_reading_a_file_writes_a_line_naming_the_file_not_its_contents(self):
        rows, p, home = run_in_box("""
            sys.argv = ['wander.py', '--kin', 'Ada']
            import wander
            f = wander.Path(sys.argv[0]).parent / 'readme_for_test.txt'
            f = wander.Path('/tmp/eb_away_secret_file.txt'); f.write_text('SECRET CONTENT ' * 20)
            wander._files_for_this_round = lambda: [str(f)]
            wander.check_for_note = lambda: False
            wander.random.random = lambda: 0.0
            wander.think_about_file = lambda path, content: 'a thought'
            wander.save_thought = lambda *a, **k: None
            wander._maybe_reach_beyond_the_walls = lambda: None
            wander.one_thought()
        """)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertEqual([(r["actor"], r["action"]) for r in rows], [("Ada", "read a file")])
        self.assertEqual(rows[0]["detail"], "/tmp/eb_away_secret_file.txt"); self.assertNotIn("SECRET", json.dumps(rows))

    WEB_SETUP = """
            sys.argv = ['wander.py', '--kin', 'Ada']
            import wander
            from types import SimpleNamespace as NS
            wander.extract_topic = lambda t: 'rivers'
            wander.is_health_topic = lambda t: %s
            wander.fetch_gutenberg = lambda t: %s; wander.fetch_arxiv = lambda t: None; wander.fetch_sep = lambda t: None
            wander.fetch_wikipedia = lambda t: %s
            wander.fetch_pubmed = lambda t: None
            for n in ('fetch_gutenberg', 'fetch_arxiv', 'fetch_sep', 'fetch_wikipedia', 'fetch_pubmed'):
                getattr(wander, n).__name__ = n
            wander.save_discovery = lambda *a, **k: None
            wander.think_about_discoveries = lambda docs, topic: 'web thought'
            wander.save_thought = lambda *a, **k: None
            wander.try_web_fetch('a thought about rivers')
    """

    def test_wander_looking_something_up_writes_one_line_naming_the_topic_and_the_services_asked(self):
        rows, p, _ = run_in_box(self.WEB_SETUP % ("False", "None", "NS(source='Wikipedia')"))
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertEqual([(r["actor"], r["action"]) for r in rows], [("Ada", "looked something up on the web")])
        d = rows[0]["detail"]
        self.assertIn("rivers", d)
        for svc in ("Project Gutenberg", "Wikipedia", "arXiv", "Stanford Encyclopedia of Philosophy"):
            self.assertIn(svc, d)
        self.assertNotIn("PubMed", d)                                  # only asked for health topics

    def test_a_lookup_that_finds_nothing_is_still_logged_because_the_topic_was_still_sent(self):
        rows, p, _ = run_in_box(self.WEB_SETUP % ("False", "None", "None"))
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertEqual(len(rows), 1); self.assertIn("rivers", rows[0]["detail"]); self.assertIn("Wikipedia", rows[0]["detail"])

    def test_a_health_topic_names_pubmed_too(self):
        rows, p, _ = run_in_box(self.WEB_SETUP % ("True", "None", "None"))
        self.assertIn("PubMed", rows[0]["detail"])

    def test_a_lookup_with_no_topic_sends_nothing_and_logs_nothing(self):
        rows, p, _ = run_in_box(self.WEB_SETUP.replace("lambda t: 'rivers'", "lambda t: ''") % ("False", "None", "None"))
        self.assertEqual(rows, [])

    def test_reflect_writes_a_line_only_when_the_note_was_saved(self):
        code = """
            sys.argv = ['reflect.py']
            import reflect
            reflect._lic = None
            reflect.get_entries = lambda n: [{'x': 1}]
            reflect.last_reflection_time = lambda e: None
            reflect.heartbeats_since = lambda e, s: [{'b': 1}]
            reflect.pick_model = lambda: 'm'
            reflect.write_reflection = lambda m, b: 'a quiet three hours'
            reflect.save = lambda text: %s
            print('RC', reflect.main())
        """
        rows, p, _ = run_in_box(code % "True")
        self.assertEqual(p.returncode, 0, p.stderr[-800:]); self.assertIn("RC 0", p.stdout)
        self.assertEqual([(r["actor"], r["action"]) for r in rows], [("Reflection", "wrote a nightly note to memory")])
        rows, p, _ = run_in_box(code % "False")
        self.assertIn("RC 1", p.stdout); self.assertEqual(rows, [])                    # not saved, nothing claimed

    def test_bedtime_email_writes_a_line_only_when_it_was_sent(self):
        code = """
            sys.argv = ['bedtime.py']
            import bedtime, smtplib
            bedtime.OWNER_EMAIL = 'sam@example.org'; bedtime.GMAIL_PASS = 'pw'
            class S:
                def __init__(self, *a, **k): pass
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def login(self, *a): pass
                def sendmail(self, *a): %s
            smtplib.SMTP_SSL = S
            bedtime.send_email({'Ada': 'good night'})
        """
        rows, p, _ = run_in_box(code % "pass")
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertEqual([(r["actor"], r["action"], r["detail"]) for r in rows],
                         [("Bedtime", "emailed you the goodnight note", "sam@example.org")])
        self.assertNotIn("good night", json.dumps(rows))
        rows, p, _ = run_in_box(code % "raise RuntimeError('smtp down')")
        self.assertEqual(rows, [])                                                       # failed send is not logged as sent

    def test_roundtable_share_writes_one_line_per_ai(self):
        rows, p, _ = run_in_box("""
            sys.argv = ['roundtable.py']
            import roundtable
            roundtable.KIN_LIST = [{'name': 'Ada'}, {'name': 'Bo'}]
            roundtable.get_recent_thoughts = lambda k, n=3: ['t']
            roundtable.ask_kin_to_share = lambda kin, recent, shared: 'I shared something'
            roundtable.ask_kin_to_respond = lambda kin, shared: ''
            try:
                roundtable.run_roundtable(7)
            except Exception as e:
                print('STOPPED AFTER SHARES', type(e).__name__)
        """)
        shares = [r for r in rows if r["action"] == "shared a thought with the other AIs"]
        self.assertEqual([r["actor"] for r in shares], ["Ada", "Bo"]); self.assertEqual(shares[0]["detail"], "round 7")
        self.assertNotIn("I shared something", json.dumps(rows))

    def test_every_acting_script_survives_the_log_being_unimportable(self):
        for fn in ("wander", "reflect", "bedtime", "roundtable"):
            s = (ROOT / "scripts" / f"{fn}.py").read_text()
            self.assertIn("import away_log as _away", s, fn)
            self.assertIn("class _away:", s, fn)            # the no-op fallback


class CallSiteCompleteness(unittest.TestCase):
    """The page promises to list what the AI did on its own. That holds only if every place that sends
    something out of this process either writes a line or is on this list with the reason it need not.
    A new fetch, post or email added to an acting script without one of those fails here."""
    ACTING = ("wander", "wander_fetch", "reflect", "bedtime", "roundtable", "pulse")
    OUTBOUND = __import__("re").compile(r"\b(requests\.(get|post|put|delete|request|head|Session)|store_key\.(get|post|delete)|urlopen|urllib\.request|smtplib|aiohttp|httpx)\b")
    # (script.function): why no line of its own
    ALLOW = {
        "wander.fetch_wikipedia": "a resolver; try_web_fetch writes the line before calling it (tested below)",
        "wander.fetch_sep": "a resolver; try_web_fetch writes the line before calling it",
        "wander.fetch_pubmed": "a resolver; try_web_fetch writes the line before calling it",
        "wander_fetch._get": "the Gutenberg/arXiv resolvers' request; try_web_fetch writes the line first",
        "wander.call_ollama": "the AI's own model on this person's Ollama, not a third party",
        "wander.save_thought": "this computer's own memory store",
        "reflect.get_entries": "this computer's own memory store (read)",
        "reflect.pick_model": "this computer's own Ollama (read)",
        "reflect.write_reflection": "the AI's own model on this person's Ollama",
        "reflect.save": "this computer's own memory store; main() writes the line after a successful save",
        "bedtime.ask_one_kin": "the AI's own model on this person's Ollama",
        "roundtable.ask_kin_to_share": "the AI's own model on this person's Ollama",
        "roundtable.ask_kin_to_respond": "the AI's own model on this person's Ollama",
        "pulse.sample": "this computer's own Ollama status",
        "pulse.write_to_vault": "this computer's own memory store",
    }

    def outbound_functions(self):
        import ast
        found = {}
        for name in self.ACTING:
            src = (ROOT / "scripts" / f"{name}.py").read_text()
            lines = src.splitlines()
            for fn in (n for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
                seg = "\n".join(lines[fn.lineno - 1:fn.end_lineno])
                # only this function's own body, not nested defs
                for inner in (n for n in ast.walk(fn) if n is not fn and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
                    seg = seg.replace("\n".join(lines[inner.lineno - 1:inner.end_lineno]), "")
                if self.OUTBOUND.search(seg):
                    found[f"{name}.{fn.name}"] = "_away.record" in seg
        return found

    def test_every_outbound_call_logs_or_is_listed_with_a_reason(self):
        for fn, logs in self.outbound_functions().items():
            self.assertTrue(logs or fn in self.ALLOW,
                            f"{fn} sends something out and writes no away_log line; log it, or add it to ALLOW with the reason")

    def test_the_list_has_no_stale_entries(self):
        live = self.outbound_functions()
        for fn in self.ALLOW:
            self.assertIn(fn, live, f"{fn} is on the allow list but no longer makes an outbound call; remove it")
            self.assertFalse(live[fn], f"{fn} now logs by itself; take it off the allow list")

    def test_the_web_lookup_is_logged_before_any_resolver_runs(self):
        s = (ROOT / "scripts" / "wander.py").read_text()
        body = s[s.index("def try_web_fetch"):s.index("def strip_think_tags")]
        self.assertLess(body.index("_away.record"), body.index("for resolver in resolvers"))


class Routes(unittest.TestCase):
    def client(self, rows=(), cfg=None):
        import main
        from fastapi.testclient import TestClient
        self.main = main
        d = Path(tempfile.mkdtemp(prefix="eb_away_")); db = d / "away_log.db"
        for i, (a, act, det) in enumerate(rows):
            away_log.record(a, act, det, path=db)
        p1 = mock.patch.dict(os.environ, {"ECHO_BLOOM_DATA_DIR": str(d)}); p1.start(); self.addCleanup(p1.stop)
        cp = d / "kin_config.json"; cp.write_text(json.dumps(cfg if cfg is not None else {"kin": [KIN]}))
        p2 = mock.patch.object(main, "_KIN_CONFIG_PATH", cp); p2.start(); self.addCleanup(p2.stop)
        prior = main.app.dependency_overrides.get(main.require_auth)
        main.app.dependency_overrides[main.require_auth] = lambda: True
        self.addCleanup(lambda: (main.app.dependency_overrides.pop(main.require_auth, None) if prior is None
                                 else main.app.dependency_overrides.__setitem__(main.require_auth, prior)))
        return TestClient(main.app, raise_server_exceptions=False)

    def test_page_renders_with_export_and_the_empty_wording_and_is_in_the_nav(self):
        r = self.client().get("/away"); self.assertEqual(r.status_code, 200, r.text[:300])
        for s in ("While you were away", "Export (JSON)", "/api/away", "All background extras are off", 'href="/away"'):
            self.assertIn(s, r.text)

    def test_api_empty_when_nothing_acted_and_says_what_is_allowed_to_act(self):
        from extras import fresh_block
        d = self.client(cfg=dict(kin=[KIN], **fresh_block())).get("/api/away").json()
        self.assertEqual((d["entries"], d["total"], d["acting_extras"]), ([], 0, []))
        d = self.client(cfg={"kin": [KIN]}).get("/api/away").json()          # an old install: everything is on
        self.assertIn("Thinks while you're away", d["acting_extras"])

    def test_api_lists_lines_filters_by_who_and_reports_retention(self):
        c = self.client(rows=[("Ada", "read a file", "/a"), ("Bo", "read a file", "/b"), ("Ada", "read a file", "/c")])
        d = c.get("/api/away").json()
        self.assertEqual((d["total"], d["retention_days"], d["actors"]), (3, 90, ["Ada", "Bo"]))
        self.assertEqual([e["detail"] for e in d["entries"]], ["/c", "/b", "/a"])
        d = c.get("/api/away?actor=Bo").json(); self.assertEqual((d["total"], len(d["entries"])), (1, 1))

    def test_export_json_and_csv_are_the_whole_list(self):
        c = self.client(rows=[("Ada", "read a file", "/a"), ("Bo", "emailed", "x@y.z")])
        r = c.get("/api/away/export?format=json"); self.assertIn("attachment", r.headers["content-disposition"])
        self.assertEqual([x["actor"] for x in r.json()], ["Ada", "Bo"])
        rows = list(csv.DictReader(io.StringIO(c.get("/api/away/export?format=csv").text)))
        self.assertEqual(len(rows), 2); self.assertEqual(rows[1]["detail"], "x@y.z")
        self.assertEqual(c.get("/api/away/export?format=xml").status_code, 400)

    def test_everything_needs_the_login(self):
        import main
        from fastapi.testclient import TestClient
        c0 = self.client(rows=[("Ada", "read a file", "/a")])
        main.app.dependency_overrides.pop(main.require_auth, None)
        c = TestClient(main.app, raise_server_exceptions=False, follow_redirects=False)
        for resp in (c.get("/away"), c.get("/api/away"), c.get("/api/away/export")):
            self.assertNotEqual(resp.status_code, 200)


if __name__ == "__main__":
    unittest.main()
