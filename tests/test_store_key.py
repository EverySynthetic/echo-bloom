"""Only programs that have the key reach the memory. The server runs for real, in a throwaway home."""
import http.server
import json
import os
import re
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path[:0] = [str(ROOT), str(SCRIPTS)]
import store_key as K  # noqa: E402


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


def raw(p, method, path, body=None, headers=None):
    r = urllib.request.Request(f"http://127.0.0.1:{p}{path}", data=json.dumps(body).encode() if body is not None else None, method=method,
                               headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(r, timeout=10) as a:
            return a.status, a.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class Case(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="eb_key_"))
        self.data = self.home / ".local/share/echo_bloom"
        self.p = port()
        cfg = self.home / ".config/kin_app/kin_config.json"; cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({"kin": [{"name": "Ada", "model": "x", "host": "http://127.0.0.1:9"}], "nodes": [], "owner": {"name": "T"},
                                   "vault_url": f"http://localhost:{self.p}"}))
        self.env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "ECHO_BLOOM_EMBED_URL": "http://127.0.0.1:9/api/embeddings"}
        self.env.pop("ECHO_BLOOM_DATA_DIR", None); self.env.pop("ECHO_STORE_KEY_FILE", None)
        e = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}); e.start(); self.addCleanup(e.stop)
        self.proc = None

    def start(self, script=None):
        self.proc = subprocess.Popen([sys.executable, "-u", str(script or SCRIPTS / "vault_server.py"), "--port", str(self.p)], env=self.env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop)
        for _ in range(80):
            try:
                return raw(self.p, "GET", "/")
            except OSError:
                time.sleep(0.1)
        self.fail("the memory server did not start")

    def stop(self):
        if self.proc:
            self.proc.kill(); self.proc.wait(); self.proc = None

    def url(self, path=""):
        return f"http://127.0.0.1:{self.p}{path}"


class Server(Case):
    def test_without_the_key_nothing_can_be_read_added_or_deleted(self):
        _, hello = self.start()
        self.assertEqual(set(json.loads(hello)), {"status", "locked", "start", "at", "proof"})        # no count, no path
        self.assertEqual(K.post(self.url("/remember"), json={"content": "a secret", "author": "Ada", "layer": "chat"}, timeout=9).status_code, 200)
        import ast
        src = (SCRIPTS / "vault_server.py").read_text()
        routes = [(d.func.attr.upper(), d.args[0].value) for n in ast.parse(src).body if isinstance(n, ast.FunctionDef)
                  for d in n.decorator_list if isinstance(d, ast.Call) and getattr(d.func, "attr", "") in ("get", "post", "delete", "put", "patch")]
        self.assertGreater(len(routes), 12)
        for m, path in [*routes, ("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "//recall/all"), ("GET", "/recall/all/")]:
            if path == "/":
                continue
            for h in ({}, {K.HEADER: "x"}, {K.HEADER: K.read_keys()[0]}, {"Host": "127.0.0.1/?"}, {"Origin": "http://localhost:8090"}):
                st, body = raw(self.p, m, re.sub(r"\{[^}]*\}", "1", path), {} if m == "POST" else None, h)
                self.assertIn(st, (401, 403), (m, path, h)); self.assertNotIn(b"secret", body)
        self.assertEqual(K.get(self.url("/count"), timeout=9).json()["count"], 1)

    def test_the_key_file_is_closed_from_the_first_moment(self):
        self.start()
        self.assertEqual(stat.S_IMODE((self.data / "store.key").stat().st_mode), 0o600)

    def test_a_proof_from_before_a_restart_is_worth_nothing(self):
        self.start(); old = K.headers(self.url())
        self.assertEqual(raw(self.p, "GET", "/count", headers=old)[0], 200)
        self.stop(); self.start()
        self.assertEqual(raw(self.p, "GET", "/count", headers=old)[0], 401)
        self.assertEqual(K.get(self.url("/count"), timeout=9).status_code, 200)                  # programs just carry on

    def test_an_older_server_is_used_only_on_another_computer(self):
        """Here, whatever can't prove itself gets nothing, older version or not: an impostor would claim to be old."""
        class Old(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                b = b'{"status":"ok","memories":3,"db":"x"}' if self.path.startswith("/?") else b'{"count":3}'
                self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            def log_message(self, *a): pass
        s = http.server.HTTPServer(("127.0.0.1", self.p), Old); threading.Thread(target=s.serve_forever, daemon=True).start(); self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        with self.assertRaises(K.StoreRefused):
            K.get(self.url("/count"), timeout=9)
        with mock.patch.object(K, "_here", lambda b: False):
            self.assertEqual(K.get(self.url("/count"), timeout=9).json()["count"], 3)
            other = self.home / ".config/kin_app/store.key"; other.write_text("d" * 43)          # a key was given: then it must prove it
            with self.assertRaises(K.StoreRefused):
                K.get(self.url("/count"), timeout=9)

    def test_nothing_there_means_nothing_sent(self):
        with self.assertRaises(K.StoreDown):
            K.headers(self.url())
        self.start(); self.stop()
        with self.assertRaises(ConnectionError):
            K.post(self.url("/remember"), json={"content": "a secret"}, timeout=9)
        self.assertIsNone(K.last_refusal())                                                      # down is down, not refused

    def test_a_program_without_the_key_leaves_a_note(self):
        self.start(); self.assertEqual(raw(self.p, "POST", "/remember", {"content": "x"})[0], 401)
        self.assertEqual(K.last_refusal()["who"], K.KEYLESS)
        K.get(self.url("/count"), who="the app", timeout=9); self.assertEqual(K.last_refusal()["who"], K.KEYLESS)
        self.assertTrue(K.shown_refusal()["keyless"])
        K.note_refusal("x", "wander"); self.assertFalse(K.shown_refusal()["keyless"])

    def test_our_other_server_can_not_vouch_for_this_address(self):
        """Two servers over one data folder have one key. An impostor on the first address passes our words to the second."""
        self.start(); real = self.p; self.p = port()
        class Relay(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                b = urllib.request.urlopen(f"http://127.0.0.1:{real}{self.path}", timeout=5).read()
                if Relay.lie:
                    d = json.loads(b); d["at"] = "127.0.0.1:%d" % self.server.server_address[1]; b = json.dumps(d).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            def log_message(self, *a): pass
        s = http.server.HTTPServer(("127.0.0.1", self.p), Relay); threading.Thread(target=s.serve_forever, daemon=True).start(); self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        for Relay.lie in (False, True):
            with self.assertRaises(K.StoreRefused):
                K.headers(self.url())


class Impostor(Case):
    def test_somebody_else_on_the_port_gets_no_key_no_proof_and_no_memory(self):
        self.start(); key = K.read_keys()[0]; self.stop()
        heard = []
        class Fake(http.server.BaseHTTPRequestHandler):
            def any(self):
                heard.append((self.path, dict(self.headers), self.rfile.read(int(self.headers.get("Content-Length") or 0))))
                if Fake.say is None:
                    self.wfile.write(b"not http at all\r\n\r\n"); return
                b = Fake.say; self.send_response(Fake.code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            do_GET = do_POST = do_DELETE = any
            def log_message(self, *a): pass
        s = http.server.HTTPServer(("127.0.0.1", self.p), Fake); threading.Thread(target=s.serve_forever, daemon=True).start(); self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        for say in (b'{"status":"ok","locked":true,"start":"aa","proof":"bb"}', b'{"status":"ok","memories":3}', b"[]", b'{"start":{"a":1},"proof":null}', b"", b"<html>", b"\xff\xfe", None):
            for code in (200, 204, 302, 401, 404, 500):
                Fake.say, Fake.code = say, code
                for f in (self.data / "store.key", None):                                    # and before the first key was ever made
                    with mock.patch.object(K, "read_keys", (lambda here=True: [key]) if f else (lambda here=True: [])):
                        with self.assertRaises((K.StoreRefused, K.StoreDown), msg=(say, code)):
                            K.post(self.url("/remember"), json={"content": "a secret"}, timeout=9)
        said = repr(heard)
        self.assertNotIn(key, said); self.assertNotIn("secret", said); self.assertNotIn(K.HEADER.lower(), said.lower())

    def test_localhost_always_means_the_servers_own_address(self):
        for a, b in (("http://localhost:8765", "http://127.0.0.1:8765"), ("http://[::1]:8765/x?y=1", "http://127.0.0.1:8765/x?y=1"),
                     ("http://LOCALHOST", "http://127.0.0.1"), ("http://192.0.2.4:8765", "http://192.0.2.4:8765")):
            self.assertEqual(K.exact(a), b)

    def test_however_this_computer_is_written_it_is_this_computer(self):
        """Sonnet, 2026-12-30: written another way it counted as "another computer without a key", and the memory went out."""
        me = [socket.gethostname(), "0.0.0.0", "[::]", "localhost.", "[::ffff:127.0.0.1]", "2130706433", "0x7f.1", "127.1", "127.9.9.9", "no-such-name.invalid", ""]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect(("192.0.2.1", 9)); me.append(s.getsockname()[0])                     # its address on the network; no packet is sent
            except OSError:
                pass
        for h in me:
            self.assertTrue(K._here(K._base(K.exact(f"http://{h}:8765"))), h)
            with mock.patch.object(K, "_open", side_effect=urllib.error.HTTPError("x", 404, "x", {}, None)):
                with self.assertRaises(K.StoreRefused, msg=h):
                    K.headers(f"http://{h}:8765")
        for h in ("192.0.2.4", "[2001:db8::1]"):
            self.assertFalse(K._here(f"http://{h}:8765"), h)
        with mock.patch.object(K.socket.socket, "bind", side_effect=OSError(13, "no")):         # in doubt: here
            K._seen.clear(); self.assertTrue(K._here("http://192.0.2.4:8765"))
        K._seen.clear()

    def test_the_servers_other_names_still_work(self):
        self.start()
        for h in ("localhost", "localhost.", "0.0.0.0", "[::1]", "127.1"):
            self.assertEqual(K.get(f"http://{h}:{self.p}/count", timeout=9).status_code, 200, h)


class KeyFile(Case):
    def test_a_crash_or_a_restored_backup_never_locks_the_owner_out(self):
        for text, mode in (("", 0o600), ("short\n", 0o600), ("a" * 43 + "\n", 0o644), ("é" * 40, 0o600)):
            self.data.mkdir(parents=True, exist_ok=True); f = self.data / "store.key"
            f.unlink(missing_ok=True); f.write_text(text, encoding="utf-8"); f.chmod(mode)
            k = K.make_key(self.data)
            self.assertEqual(len(k), 43); self.assertNotEqual(k, "a" * 43)
            self.assertEqual((stat.S_IMODE(f.stat().st_mode), f.read_text().strip()), (0o600, k))
        self.assertEqual([x.name for x in self.data.iterdir()], ["store.key"])                   # nothing half made is left

    def test_a_link_is_refused(self):
        self.data.mkdir(parents=True); (self.home / "x").write_text("b" * 43); (self.data / "store.key").symlink_to(self.home / "x")
        with self.assertRaises(K.StoreRefused):
            K.make_key(self.data)

    def test_many_at_once_agree_on_one_key(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import store_key, pathlib; print(store_key.make_key(pathlib.Path(sys.argv[2])))"
        ps = [subprocess.Popen([sys.executable, "-c", code, str(SCRIPTS), str(self.data)], stdout=subprocess.PIPE, text=True) for _ in range(12)]
        self.assertEqual(len({p.communicate(timeout=30)[0] for p in ps}), 1)


CALLERS = r'''
import json, sys, types
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/scripts"]
import store_key as K
seen = []
real = K._call
def spy(m, url, who, kw):
    r = real(m, url, who, kw); seen.append((m, url.split("?")[0].split("/", 3)[-1], r.status_code)); return r
K._call = spy
import kin_memory as km, kin_presence as kp, kin_returns as kr
K.post(km._vault_url() + "/remember", json={"content": "the lighthouse by the sea", "author": "Ada", "layer": "reflection"}, timeout=9)
out = {"reflection": km.get_latest_reflection(), "text": bool(km._vault_text_search("Ada", "lighthouse", 3)), "presence": kp.record_thought_return("Ada", "a thought", mode="wander")}
km._vault_semantic_search("Ada", "lighthouse", 3); km._ranked_recall("Ada", "lighthouse")
for f in ("_vault_anchors",):
    getattr(kr, f)("Ada")
print("OUT=" + json.dumps({"out": out, "seen": seen}))
'''


class Callers(Case):
    def test_every_call_to_the_memory_goes_through_the_key(self):
        """Nothing in the code may talk to the memory server by itself: that call would find a closed door, quietly."""
        bad = []
        for f in [*ROOT.glob("*.py"), *SCRIPTS.glob("*.py")]:
            if f.name in ("store_key.py", "vault_server.py"):
                continue
            t = f.read_text(encoding="utf-8")
            for m in re.finditer(r"(requests|session|httpx|urllib\.request)\.(get|post|delete|put|patch|request|urlopen)\((.{0,260})", t, re.S):
                a = m.group(3)
                if re.search(r"vault_url\(\)|\{vault\}|VAULT_URL|:8765", a.split("timeout")[0]) and "store_key.headers(" not in a \
                        and not re.match(r'\s*f?"http://(\{ip\}|localhost):8765/"', a):              # setup asks only "is anything there?"; "/" is open
                    bad.append((f.name, a[:70]))
        self.assertEqual(bad, [])

    def test_programs_on_their_own_reach_it(self):
        self.start()
        r = subprocess.run([sys.executable, "-c", CALLERS, str(ROOT)], env=self.env, capture_output=True, text=True, timeout=90)
        self.assertIn("OUT=", r.stdout, r.stderr[-900:])
        got = json.loads(r.stdout.split("OUT=")[1])
        self.assertEqual(got["out"], {"reflection": "the lighthouse by the sea", "text": True, "presence": True})
        self.assertTrue(got["seen"]); self.assertLessEqual({s[2] for s in got["seen"]}, {200, 503}, got["seen"])      # 503: no embedding model in this test

    def test_a_refusal_is_loud_and_one_programs_success_does_not_hide_anothers(self):
        self.start(); (self.data / "store.key").write_text("c" * 43)
        with self.assertRaises(K.StoreRefused):
            K.get(self.url("/count"), who="wander", timeout=9)
        self.assertEqual(K.last_refusal()["who"], "wander")
        self.stop(); (self.data / "store.key").unlink(); self.start()
        K.get(self.url("/count"), who="the app", timeout=9); self.assertEqual(K.last_refusal()["who"], "wander")
        K.get(self.url("/count"), who="wander", timeout=9); self.assertIsNone(K.last_refusal())


if __name__ == "__main__":
    unittest.main()
