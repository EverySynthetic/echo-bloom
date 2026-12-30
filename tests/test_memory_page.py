"""What it remembers (quiet-watcher step E2, 2026-12-01): see it, search it, export it, forget it.

The vault server runs for real in a subprocess with a throwaway database; the app's routes are exercised
against it, so "export is identical to the store" and "forget removes exactly what was named" are checked
on real rows, not on mocks.
"""
import csv, io, json, os, socket, sqlite3, subprocess, sys, tempfile, threading, time, unittest
import urllib.request, urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
VAULT = ROOT / "scripts" / "vault_server.py"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


sys.path.insert(0, str(ROOT / "scripts"))
import store_key  # noqa: E402


def call(port, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method,
                                 headers={"Content-Type": "application/json", **store_key.headers(f"http://127.0.0.1:{port}", "the test")})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


class VaultCase(unittest.TestCase):
    """A real vault server with three layers: heartbeat x3, reflection x2, chat x4 (nine rows)."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="eb_mem_")
        cls.db = Path(cls.tmp) / "v.db"
        cls.port = _free_port()
        cls.key = mock.patch.dict(os.environ, {"ECHO_STORE_KEY_FILE": str(Path(cls.tmp) / "store.key")}); cls.key.start()
        env = dict(os.environ, ECHO_BLOOM_EMBED_URL="http://127.0.0.1:9/api/embeddings")      # never reach a real Ollama: the tests count vectors
        cls.proc = subprocess.Popen([sys.executable, "-u", str(VAULT), "--port", str(cls.port), "--db", str(cls.db)],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        for _ in range(80):
            try:
                call(cls.port, "GET", "/"); break
            except Exception:
                time.sleep(0.25)
        else:
            cls.proc.kill(); raise RuntimeError("vault did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill(); cls.proc.wait(); cls.key.stop()

    def reseed(self):
        con = sqlite3.connect(self.db)
        con.execute("DELETE FROM memory_vectors"); con.execute("DELETE FROM memories"); con.commit(); con.close()
        for layer, n in (("heartbeat", 3), ("reflection", 2), ("chat", 4)):
            for i in range(n):
                st, _ = call(self.port, "POST", "/remember",
                             {"content": f"{layer} number {i} uniqueword{layer}{i}", "layer": layer, "author": "Ada"})
                self.assertEqual(st, 200)
        # give every row a vector, as a running install would have
        con = sqlite3.connect(self.db)
        for (mid,) in con.execute("SELECT id FROM memories").fetchall():
            con.execute("INSERT OR REPLACE INTO memory_vectors(memory_id, model, vector) VALUES (?,?,?)", (mid, "m", b"\x00\x01"))
        con.commit(); con.close()

    def vectors(self):
        con = sqlite3.connect(self.db); n = con.execute("SELECT COUNT(*) FROM memory_vectors").fetchone()[0]; con.close(); return n

    def setUp(self):
        self.reseed()


class Backend(VaultCase):
    def test_exclude_layer_really_excludes_in_recall_and_count(self):
        _, rows = call(self.port, "GET", "/recall?exclude_layer=heartbeat&limit=200")
        self.assertEqual(len(rows), 6); self.assertNotIn("heartbeat", {r["layer"] for r in rows})
        self.assertEqual(call(self.port, "GET", "/count?exclude_layer=heartbeat")[1]["count"], 6)
        self.assertEqual(call(self.port, "GET", "/count")[1]["count"], 9)

    def test_export_is_every_row_identical_to_the_store(self):
        _, exported = call(self.port, "GET", "/export")
        _, store = call(self.port, "GET", "/recall/all?limit=200")
        self.assertEqual(len(exported), 9)
        self.assertEqual(sorted(exported, key=lambda r: r["id"]), sorted(store, key=lambda r: r["id"]))
        self.assertEqual([r["id"] for r in exported], sorted(r["id"] for r in exported))     # oldest first
        _, one = call(self.port, "GET", "/export?layer=reflection")
        self.assertEqual({r["layer"] for r in one}, {"reflection"}); self.assertEqual(len(one), 2)

    def test_forget_a_layer_removes_exactly_that_layer_and_its_vectors_and_search(self):
        st, out = call(self.port, "POST", "/forget", {"layer": "heartbeat", "expect": 3})
        self.assertEqual((st, out), (200, {"deleted": 3}))
        _, left = call(self.port, "GET", "/export")
        self.assertEqual(sorted({r["layer"] for r in left}), ["chat", "reflection"]); self.assertEqual(len(left), 6)
        self.assertEqual(self.vectors(), 6)
        _, hits = call(self.port, "GET", "/search?query=uniquewordheartbeat0")
        self.assertEqual(len(hits if isinstance(hits, list) else hits.get("results", [])), 0)

    def test_forget_refuses_when_the_count_has_changed_and_deletes_nothing(self):
        st, _ = call(self.port, "POST", "/forget", {"layer": "chat", "expect": 3})
        self.assertEqual(st, 409)
        st, _ = call(self.port, "POST", "/forget", {"all": True, "expect": 8})
        self.assertEqual(st, 409)
        self.assertEqual(call(self.port, "GET", "/count")[1]["count"], 9); self.assertEqual(self.vectors(), 9)

    def test_forget_needs_exactly_one_of_layer_or_all(self):
        for body in ({"expect": 9}, {"layer": "chat", "all": True, "expect": 9}, {"layer": "", "expect": 0}):
            self.assertEqual(call(self.port, "POST", "/forget", body)[0], 400, body)
        self.assertEqual(call(self.port, "GET", "/count")[1]["count"], 9)

    def test_forget_all_empties_the_store_vectors_and_search(self):
        self.assertEqual(call(self.port, "POST", "/forget", {"all": True, "expect": 9})[1], {"deleted": 9})
        self.assertEqual(call(self.port, "GET", "/count")[1]["count"], 0); self.assertEqual(self.vectors(), 0)


class LateEmbedding(unittest.TestCase):
    """The embedding runs after /remember has answered. If the person forgets the memory while it runs, no vector may be written."""
    def test_a_vector_that_arrives_after_the_memory_was_forgotten_is_not_stored(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        class Slow(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0))); time.sleep(1.5)
                body = json.dumps({"embedding": [0.1, 0.2, 0.3]}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            def log_message(self, *a): pass
        srv = HTTPServer(("127.0.0.1", 0), Slow); threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        tmp = tempfile.mkdtemp(prefix="eb_late_"); db = Path(tmp) / "v.db"; port = _free_port()
        k = mock.patch.dict(os.environ, {"ECHO_STORE_KEY_FILE": str(Path(tmp) / "store.key")}); k.start(); self.addCleanup(k.stop)
        env = dict(os.environ, ECHO_BLOOM_EMBED_URL=f"http://127.0.0.1:{srv.server_address[1]}/api/embeddings")
        proc = subprocess.Popen([sys.executable, "-u", str(VAULT), "--port", str(port), "--db", str(db)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        for _ in range(80):
            try: call(port, "GET", "/"); break
            except Exception: time.sleep(0.25)
        else: self.fail("vault did not start")
        st, kept = call(port, "POST", "/remember", {"content": "a memory to keep", "layer": "chat", "author": "Ada"})
        st, gone = call(port, "POST", "/remember", {"content": "a memory to forget", "layer": "temp", "author": "Ada"})
        self.assertEqual(call(port, "POST", "/forget", {"layer": "temp", "expect": 1})[0], 200)       # forgotten while its embedding is still in flight
        time.sleep(4.0)                                                                                 # both embeddings have now arrived
        con = sqlite3.connect(db)
        ids = {r[0] for r in con.execute("SELECT memory_id FROM memory_vectors")}; con.close()
        self.assertIn(kept["id"], ids)                                                                  # the kept memory got its vector (the fake works)
        self.assertNotIn(gone["id"], ids)                                                               # the forgotten one did not


class AppRoutes(VaultCase):
    def client(self):
        import main
        from fastapi.testclient import TestClient
        self.main = main
        o = mock.patch.dict(main.app.dependency_overrides, {main.require_auth: lambda: True, main.require_auth_only: lambda: True})
        o.start(); self.addCleanup(o.stop)
        p = mock.patch.object(main, "_vault_url", lambda: f"http://127.0.0.1:{self.port}"); p.start(); self.addCleanup(p.stop)
        return TestClient(main.app, raise_server_exceptions=False)

    def test_export_json_is_the_whole_store_including_the_hidden_machine_layer(self):
        r = self.client().get("/api/memory/export?format=json")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["content-disposition"]); self.assertIn(".json", r.headers["content-disposition"])
        rows = r.json(); self.assertEqual(len(rows), 9); self.assertIn("heartbeat", {x["layer"] for x in rows})
        self.assertEqual(rows, call(self.port, "GET", "/export")[1])

    def test_export_csv_has_a_header_and_every_row_and_a_layer_filter(self):
        c = self.client()
        r = c.get("/api/memory/export?format=csv"); self.assertEqual(r.status_code, 200)
        rows = list(csv.DictReader(io.StringIO(r.text)))
        self.assertEqual(len(rows), 9); self.assertIn("content", rows[0]); self.assertIn("created_at", rows[0])
        r = c.get("/api/memory/export?format=csv&layer=chat")
        self.assertEqual(len(list(csv.DictReader(io.StringIO(r.text)))), 4); self.assertIn("-chat-", r.headers["content-disposition"])
        self.assertEqual(c.get("/api/memory/export?format=xml").status_code, 400)

    def test_forget_one(self):
        c = self.client()
        mid = call(self.port, "GET", "/export?layer=chat")[1][0]["id"]
        self.assertEqual(c.delete(f"/api/memory/{mid}").status_code, 200)
        self.assertEqual(call(self.port, "GET", "/count")[1]["count"], 8)
        self.assertEqual(c.delete(f"/api/memory/{mid}").status_code, 404)
        self.assertEqual(c.delete("/api/memory/notanumber").status_code, 422)

    def test_forget_layer_and_all_need_confirm_and_the_shown_count(self):
        c = self.client()
        for body in ({"layer": "chat", "expect": 4}, {"layer": "chat", "expect": 4, "confirm": False},
                     {"layer": "chat", "confirm": True}, {"layer": "chat", "expect": "4", "confirm": True},
                     {"layer": "chat", "expect": True, "confirm": True}, {"layer": "chat", "expect": -1, "confirm": True},
                     {"all": True, "layer": "chat", "expect": 4, "confirm": True}, {"expect": 9, "confirm": True},
                     {"all": False, "expect": 9, "confirm": True}):
            self.assertEqual(c.post("/api/memory/forget", json=body).status_code, 400, body)
        self.assertEqual(call(self.port, "GET", "/count")[1]["count"], 9)
        r = c.post("/api/memory/forget", json={"layer": "chat", "expect": 4, "confirm": True})
        self.assertEqual((r.status_code, r.json()), (200, {"deleted": 4}))
        r = c.post("/api/memory/forget", json={"all": True, "expect": 99, "confirm": True})
        self.assertEqual(r.status_code, 409); self.assertEqual(call(self.port, "GET", "/count")[1]["count"], 5)
        r = c.post("/api/memory/forget", json={"all": True, "expect": 5, "confirm": True})
        self.assertEqual(r.json(), {"deleted": 5})

    def test_routes_need_the_login(self):
        import main
        from fastapi.testclient import TestClient
        prior = {d: main.app.dependency_overrides.pop(d) for d in (main.require_auth, main.require_auth_only)
                 if d in main.app.dependency_overrides}
        pv = mock.patch.object(main, "_vault_url", lambda: f"http://127.0.0.1:{self.port}"); pv.start(); self.addCleanup(pv.stop)   # a live store, so only the login can stop these
        try:
            c = TestClient(main.app, raise_server_exceptions=False, follow_redirects=False)
            for resp in (c.get("/api/vault"), c.get("/vault"), c.get("/api/memory/export"), c.delete("/api/memory/1"), c.get("/memory"),
                         c.post("/api/memory/forget", json={"all": True, "expect": 9, "confirm": True})):
                self.assertNotEqual(resp.status_code, 200)
            self.assertEqual(call(self.port, "GET", "/count")[1]["count"], 9)
        finally:
            main.app.dependency_overrides.update(prior)

    def test_a_store_that_is_down_changes_nothing_and_says_so(self):
        c = self.client()
        with mock.patch.object(self.main, "_vault_url", lambda: "http://127.0.0.1:9"):
            for r in (c.get("/api/memory/export"), c.delete("/api/memory/1"),
                      c.post("/api/memory/forget", json={"all": True, "expect": 9, "confirm": True})):
                self.assertEqual(r.status_code, 502); self.assertIn("nothing was changed", r.text)

    def test_the_page_is_called_what_it_remembers_and_vault_still_answers(self):
        c = self.client()
        a, b = c.get("/memory"), c.get("/vault")
        self.assertEqual((a.status_code, b.status_code), (200, 200)); self.assertEqual(a.text, b.text)
        for s in ("What it remembers", "Export (JSON)", "Export (CSV)", "Forget everything", "forget everything",
                  "really forget this?", 'id="hide-heartbeat" checked', 'href="/memory"'):
            self.assertIn(s, a.text)
        self.assertNotIn("THE VAULT", a.text)

    def test_the_page_never_forgets_on_one_click(self):
        html = self.client().get("/memory").text
        self.assertIn("dataset.armed", html)                       # per-memory and per-layer need a second click
        self.assertIn("forgetAllArm", html)                        # forget-everything stays disabled until the words are typed
        self.assertIn('id="forget-all-btn" disabled', html)


if __name__ == "__main__":
    unittest.main()
