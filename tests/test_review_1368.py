"""Review fixes on top of 1.3.6.8: the second store (saved chats), removed AIs keep their record, whole-name matching.

Run only through pytest: tests/conftest.py gives every run an empty throwaway home.
"""
import json, os, sqlite3, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))


def make_db(p, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE thoughts (id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT, timestamp TEXT, prompt TEXT, thought TEXT)")
    c.executemany("INSERT INTO thoughts (mode, timestamp, prompt, thought) VALUES (?,?,?,?)", rows)
    c.commit(); c.close()


def count(p):
    c = sqlite3.connect(p); n = c.execute("SELECT COUNT(*) FROM thoughts").fetchone()[0]; c.close(); return n


ROWS = [("conversation", "2026-01-01T10:00:00", "hello", "hi there"),
        ("conversation", "2026-01-01T10:01:00", "my pin is 4471", "noted"),
        ("wander", "2026-01-01T11:00:00", "", "a thought of my own")]


class SecondStore(unittest.TestCase):
    def setUp(self):
        import main, cluster
        from fastapi.testclient import TestClient
        self.main = main
        self.assertTrue(str(Path.home()).startswith(tempfile.gettempdir()), "not in the throwaway home")
        self.data = Path(tempfile.mkdtemp(dir=Path.home()))
        self.outside = Path(tempfile.mkdtemp(dir=Path.home())) / "elsewhere" / "thoughts.db"
        self.mine = self.data / "kin" / "ada" / "thoughts.db"
        make_db(self.mine, ROWS); make_db(self.outside, ROWS)
        for p in (mock.patch.dict(os.environ, {"ECHO_BLOOM_DATA_DIR": str(self.data)}),
                  mock.patch.object(cluster, "KIN", [{"name": "Ada", "db": str(self.mine)}, {"name": "Far", "db": str(self.outside)}]),
                  mock.patch.object(main, "_vault_url", lambda: "http://127.0.0.1:9"),
                  mock.patch.dict(main.app.dependency_overrides, {main.require_auth: lambda: True, main.require_auth_only: lambda: True})):
            p.start(); self.addCleanup(p.stop)
        self.c = TestClient(main.app, raise_server_exceptions=False)

    def test_count_names_the_files_and_what_is_left_alone(self):
        r = self.c.get("/api/memory/chats/count").json()
        self.assertEqual(r["count"], 2); self.assertEqual(r["files"], [{"name": "Ada", "rows": 2}])
        self.assertEqual([x["name"] for x in r["left_alone"]], ["Far"])
        self.assertEqual(self.c.get("/api/memory/chats/count?scope=all").json()["count"], 3)
        self.assertEqual(self.c.get("/api/memory/chats/count?scope=x").status_code, 400)

    def test_a_file_outside_the_apps_folder_is_never_emptied(self):
        for scope, n in (("chats", 2), ("all", 1)):
            r = self.c.post("/api/memory/chats/forget", json={"confirm": True, "expect": n, "scope": scope, "erase": True})
            self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(count(self.mine), 0); self.assertEqual(count(self.outside), 3)

    def test_a_link_into_the_folder_is_left_alone_too(self):
        self.mine.unlink(); os.symlink(self.outside, self.mine)
        r = self.c.get("/api/memory/chats/count?scope=all").json()
        self.assertEqual(r["count"], 0); self.assertEqual(len(r["left_alone"]), 1)     # one file, named once
        self.assertEqual(self.c.post("/api/memory/chats/forget", json={"confirm": True, "expect": 0, "scope": "all"}).status_code, 200)
        self.assertEqual(count(self.outside), 3)

    # ── Sonnet's breaks of the first form (SONNET_BREAK_de7455f.md), each as a test ──
    def _kin(self, kin):
        import cluster
        p = mock.patch.object(cluster, "KIN", kin); p.start(); self.addCleanup(p.stop)

    def _all(self, expect, erase=False):
        return self.c.post("/api/memory/chats/forget", json={"confirm": True, "expect": expect, "scope": "all", "erase": erase})

    def test_two_spellings_of_one_file_count_once_and_nothing_is_half_done(self):
        cy = self.data / "kin" / "cy" / "thoughts.db"; make_db(cy, ROWS)
        (self.data / "kin" / "bo").mkdir()
        self._kin([{"name": "Ada", "db": str(self.mine)}, {"name": "Bo", "db": str(self.data / "kin" / "bo" / ".." / "ada" / "thoughts.db")},
                   {"name": "Cy", "db": str(cy)}])
        self.assertEqual(self.c.get("/api/memory/chats/count?scope=all").json()["count"], 6)
        self.assertEqual(self._all(6).status_code, 200)
        self.assertEqual((count(self.mine), count(cy)), (0, 0))

    def test_a_count_that_moved_in_any_file_leaves_every_file_whole(self):
        cy = self.data / "kin" / "cy" / "thoughts.db"; make_db(cy, ROWS); self._kin([{"name": "Ada"}, {"name": "Cy"}])
        plan = self.main._thoughts_plan("all"); self.assertEqual(plan["count"], 6)
        c = sqlite3.connect(cy); c.execute("INSERT INTO thoughts (mode, timestamp, prompt, thought) VALUES ('wander','t','','new')"); c.commit(); c.close()
        with self.assertRaises(self.main.HTTPException) as e:
            self.main._thoughts_forget("all", plan, True)
        self.assertEqual(e.exception.status_code, 409)
        self.assertEqual((count(self.mine), count(cy)), (3, 4))

    def test_a_name_with_dots_cannot_send_the_copy_anywhere_else(self):
        victim = self.data / "precious.db"; make_db(victim, ROWS + ROWS)
        self._kin([{"name": "../../precious", "db": str(self.mine)}, {"name": "../x", "db": str(self.data / "kin" / ".." / "precious.db")}])
        r = self._all(0); self.assertEqual(r.status_code, 200, r.text)                    # such a name owns nothing
        self.assertEqual((count(victim), count(self.mine)), (6, 3)); self.assertIsNone(r.json()["kept_copy"])
        self.assertFalse((self.data / "forgotten").exists())

    def test_a_linked_kin_folder_reaches_nothing(self):
        away = Path(tempfile.mkdtemp(dir=Path.home())); make_db(away / "zed" / "thoughts.db", ROWS)
        import shutil; shutil.rmtree(self.data / "kin"); os.symlink(away, self.data / "kin")
        self._kin([{"name": "Zed"}])
        r = self.c.get("/api/memory/chats/count?scope=all").json()
        self.assertEqual(r["count"], 0); self.assertEqual(self._all(0).status_code, 200)
        self.assertEqual(count(away / "zed" / "thoughts.db"), 3)

    def test_a_file_with_a_second_name_elsewhere_is_left_alone(self):
        twin = self.outside.parent / "twin.db"; os.link(self.mine, twin)
        r = self.c.get("/api/memory/chats/count?scope=all").json()
        self.assertEqual(r["count"], 0); self.assertIn("Ada", [x["name"] for x in r["left_alone"]])
        self._all(0); self.assertEqual(count(twin), 3)

    def test_other_databases_under_kin_are_not_touched(self):
        other = self.data / "kin" / "vault.db"; deep = self.data / "kin" / "ada" / "old" / "thoughts.db"
        make_db(other, ROWS); make_db(deep, ROWS)
        self._kin([{"name": "Ada", "db": str(self.mine)}, {"name": "V", "db": str(other)}, {"name": "D", "db": str(deep)}])
        self.assertEqual(self._all(3).status_code, 200)
        self.assertEqual((count(self.mine), count(other), count(deep)), (0, 3, 3))

    def test_a_removed_ai_and_a_space_folder_are_named_not_skipped(self):
        import cluster
        gone = self.data / "kin" / "gone" / "thoughts.db"; make_db(gone, ROWS)              # default place of a removed AI
        space = Path(tempfile.mkdtemp(dir=Path.home())); make_db(space / "thoughts.db", ROWS)
        cfg = Path(tempfile.mkdtemp(dir=Path.home())) / "kin_config.json"
        cfg.write_text(json.dumps({"removed_kin": [{"kin": {"name": "Old", "db": str(self.outside)}}]}))
        p = mock.patch.object(cluster, "CONFIG_PATH", cfg); p.start(); self.addCleanup(p.stop)
        self._kin([{"name": "Ada", "db": str(self.mine)}, {"name": "Roam", "space": str(space)}])
        r = self.c.get("/api/memory/chats/count?scope=all").json()
        self.assertEqual(sorted(f["name"] for f in r["files"]), ["Ada"]); self.assertEqual(r["count"], 3)
        self.assertEqual(sorted(x["name"] for x in r["left_alone"]), ["Old", "Roam", "gone"])
        cfg.write_text(json.dumps({"removed_kin": [{"kin": {"name": "Gone"}}]}))            # on the removed list: its own, so cleared
        self.assertEqual(sorted(f["name"] for f in self.c.get("/api/memory/chats/count?scope=all").json()["files"]), ["Ada", "Gone"])

    # ── Sonnet's second round (SONNET_BREAK_c521d6b.md) ──
    def test_names_in_any_alphabet_can_be_forgotten(self):
        for n in ("zoë", "o'brien", "josé"):
            make_db(self.data / "kin" / n / "thoughts.db", ROWS)
        make_db(self.data / "kin" / ".hidden" / "thoughts.db", ROWS)
        self._kin([{"name": "Zoë"}, {"name": "O'Brien"}, {"name": "José"}])
        r = self.c.get("/api/memory/chats/count?scope=all").json()
        self.assertEqual(r["count"], 9); self.assertEqual(sorted(x["name"] for x in r["left_alone"]), [".hidden", "ada"])
        self.assertEqual(self._all(9, True).status_code, 200)
        self.assertEqual(count(self.data / "kin" / "zoë" / "thoughts.db"), 0); self.assertEqual(count(self.data / "kin" / ".hidden" / "thoughts.db"), 3)

    def test_chats_written_under_the_home_default_are_found_when_the_data_folder_is_set(self):
        home = Path.home() / ".local/share/echo_bloom/kin/hal/thoughts.db"; make_db(home, ROWS)
        self.addCleanup(home.unlink)
        self._kin([{"name": "Hal"}])
        r = self.c.get("/api/memory/chats/count?scope=all").json()
        self.assertIn({"name": "Hal", "rows": 3}, r["files"])
        self.assertEqual(self._all(r["count"], True).status_code, 200); self.assertEqual(count(home), 0)

    def test_a_file_no_listed_ai_owns_is_named_and_never_emptied(self):
        home = Path.home() / ".local/share/echo_bloom/kin/eli/thoughts.db"; make_db(home, ROWS); self.addCleanup(home.unlink)
        stray = self.data / "kin" / "stray" / "thoughts.db"; make_db(stray, ROWS)
        r = self.c.get("/api/memory/chats/count?scope=all").json()
        self.assertEqual(r["count"], 3); self.assertEqual(sorted(x["name"] for x in r["left_alone"]), ["Far", "eli", "stray"])
        self.assertEqual(self._all(3, True).status_code, 200)
        self.assertEqual((count(home), count(stray), count(self.mine)), (3, 3, 0))

    def test_a_listed_ai_cannot_claim_another_names_folder(self):
        eli = self.data / "kin" / "eli" / "thoughts.db"; make_db(eli, ROWS)
        self._kin([{"name": "Ada", "db": str(eli)}, {"name": "Bo", "space": str(eli.parent)}])
        r = self.c.get("/api/memory/chats/count?scope=all").json()
        self.assertEqual(r["count"], 3); self.assertEqual([f["name"] for f in r["files"]], ["Ada"])
        self.assertIn("it is kept under another name", [x["why"] for x in r["left_alone"]])
        self.assertEqual(self._all(3, True).status_code, 200); self.assertEqual((count(eli), count(self.mine)), (3, 0))

    def test_erase_says_that_earlier_copies_remain(self):
        self.assertEqual(self._all(3).json()["earlier_copies"], 0)
        make_db(self.data / "kin" / "bo" / "thoughts.db", ROWS); self._kin([{"name": "Bo"}])
        self.assertEqual(self.c.get("/api/memory/chats/count?scope=all").json()["earlier_copies"], 1)
        r = self._all(3, True).json(); self.assertEqual(r["earlier_copies"], 1); self.assertIsNone(r["kept_copy"])

    def test_a_roundabout_spelling_does_not_hide_the_plain_one(self):
        link = Path(tempfile.mkdtemp(dir=Path.home())) / "ln"; os.symlink(self.data, link)
        self._kin([{"name": "Ada", "db": str(link / "kin" / "ada" / "thoughts.db")}])
        self.assertEqual(self._all(3, True).status_code, 200); self.assertEqual(count(self.mine), 0)

    def test_a_copy_is_never_written_over_an_earlier_one(self):
        a = self._all(3).json()["kept_copy"]
        make_db(self.data / "kin" / "bo" / "thoughts.db", ROWS); self._kin([{"name": "Bo"}])
        b = self._all(3).json()["kept_copy"]
        self.assertNotEqual(a, b); self.assertEqual(count(next(Path(a).iterdir())), 3)

    def test_forget_needs_confirm_and_the_shown_count(self):
        post = lambda b: self.c.post("/api/memory/chats/forget", json=b).status_code
        self.assertEqual(post({"expect": 2}), 400); self.assertEqual(post({"confirm": True}), 400)
        self.assertEqual(post({"confirm": True, "expect": True}), 400); self.assertEqual(post({"confirm": True, "expect": 2, "erase": "yes"}), 400)
        self.assertEqual(post({"confirm": True, "expect": 3}), 409); self.assertEqual(post({"confirm": True, "expect": 2, "scope": "everything"}), 400)
        self.assertEqual(count(self.mine), 3)

    def test_forget_keeps_a_dated_copy_unless_erase(self):
        r = self.c.post("/api/memory/chats/forget", json={"confirm": True, "expect": 2}).json()
        self.assertEqual(r["deleted"], 2); self.assertEqual(count(self.mine), 1)
        kept = Path(r["kept_copy"]); self.assertEqual(kept.parent, self.data / "forgotten")
        self.assertEqual(count(kept / "00-ada-thoughts.db"), 3)
        r = self.c.post("/api/memory/chats/forget", json={"confirm": True, "expect": 1, "scope": "all", "erase": True}).json()
        self.assertIsNone(r["kept_copy"]); self.assertEqual(count(self.mine), 0)
        self.assertNotIn(b"a thought of my own", self.mine.read_bytes())

    def test_no_copy_means_nothing_is_forgotten(self):
        (self.data / "forgotten").write_text("a file where the folder should go")
        r = self.c.post("/api/memory/chats/forget", json={"confirm": True, "expect": 2})
        self.assertNotEqual(r.status_code, 200); self.assertEqual(count(self.mine), 3)

    def test_forget_everything_in_the_store_does_not_touch_this_store(self):
        self.c.post("/api/memory/forget", json={"confirm": True, "expect": 0})
        self.c.post("/api/memory/forget", json={"confirm": True, "expect": 0, "layer": "chat"})
        self.assertEqual(count(self.mine), 3); self.assertEqual(count(self.outside), 3)

    def test_rows_for_export_carry_the_saved_chats(self):
        rows = self.main._thoughts_rows(False)
        mine = [r for r in rows if r["author"] == "Ada"]
        self.assertEqual(len(mine), 3); self.assertIn("my pin is 4471", mine[1]["content"]); self.assertEqual(mine[1]["layer"], "saved chat")
        self.assertEqual(len([r for r in self.main._thoughts_rows(True) if r["author"] == "Ada"]), 2)


class RemovedAIs(unittest.TestCase):
    def test_a_removed_ai_keeps_its_record_and_gets_it_back(self):
        import main
        ada = {"name": "Ada", "model": "m1", "core_memories": ["I like tea"]}
        existing = {"kin": [ada, {"name": "Bo", "model": "m2"}]}
        merged = {"kin": [{"name": "Bo", "model": "m2"}]}
        main._keep_removed_kin(existing, merged)
        self.assertEqual(merged["removed_kin"][0]["kin"], ada)
        self.assertEqual(main._kin_with_removed(merged)["Ada"]["core_memories"], ["I like tea"])
        again = {"kin": [{"name": "Bo"}, {"name": "Ada"}]}
        main._keep_removed_kin(merged, again); self.assertNotIn("removed_kin", again)


class WholeNames(unittest.TestCase):
    def test_al_does_not_match_alice(self):
        with mock.patch.object(sys, "argv", ["vault_server.py"]):      # it reads the command line when loaded
            import vault_server as v
        self.assertTrue(str(v.DB_PATH).startswith(tempfile.gettempdir()))
        sql, params = v._author_is("author"), v._author_params("Al")
        c = sqlite3.connect(":memory:"); c.execute("CREATE TABLE m (author TEXT)")
        c.executemany("INSERT INTO m VALUES (?)", [("Al",), ("Alice",), ("al",), ("Al, Bo",), ("Sal",)])
        got = sorted(r[0] for r in c.execute(f"SELECT author FROM m WHERE {sql}", params))
        self.assertNotIn("Alice", got); self.assertNotIn("Sal", got); self.assertIn("Al", got)
        c.executemany("INSERT INTO m VALUES (?)", [("Mary Jane",), ("Maryjane",), ("Eli + Mary Jane",), ("Eli+Maryjane",)])
        got = sorted(r[0] for r in c.execute(f"SELECT author FROM m WHERE {sql}", v._author_params("Mary Jane")))
        self.assertEqual(got, ["Eli + Mary Jane", "Mary Jane"])
