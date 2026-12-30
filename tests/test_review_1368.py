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
        self.assertEqual(r["count"], 0); self.assertEqual(len(r["left_alone"]), 2)
        self.assertEqual(self.c.post("/api/memory/chats/forget", json={"confirm": True, "expect": 0, "scope": "all"}).status_code, 200)
        self.assertEqual(count(self.outside), 3)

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
        self.assertEqual(count(kept / "Ada-thoughts.db"), 3)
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
