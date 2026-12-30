"""1.3.6.8: your memories open without a licence; a failed voice download adds nothing and says so; the README's Windows
install starts with every extra off."""
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class Locked(unittest.TestCase):
    """Signed in, licence not valid."""

    def client(self, signed_in=True, state="expired"):
        for p in (mock.patch.object(main.auth, "validate_session", lambda t: signed_in),
                  mock.patch.object(main.lic, "get_status", lambda: {"state": state, "reason": "x"})):
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(main.app.dependency_overrides, clear=True)      # other tests stand in for the login
        p.start()
        self.addCleanup(p.stop)
        return TestClient(main.app, follow_redirects=False)

    MINE = (("GET", "/memory"), ("GET", "/api/memory/export"), ("DELETE", "/api/memory/1"), ("POST", "/api/memory/forget"),
            ("GET", "/api/vault"), ("GET", "/api/vault/meta"), ("GET", "/api/vault/count"), ("GET", "/api/vault/status"))

    def test_your_memories_open_and_the_rest_stays_locked(self):
        for state in main.lic.SERVICE_BLOCK_STATES:
            c = self.client(state=state)
            with mock.patch.object(main, "_vault_url", lambda: "http://127.0.0.1:9"):
                for m, p in self.MINE:
                    r = c.request(m, p, json={} if m == "POST" else None)
                    self.assertNotIn(r.status_code, (402, 401, 303), (state, m, p))
            self.assertEqual(c.get("/api/speech/voices").status_code, 402)
            self.assertEqual(c.get("/", ).headers.get("location"), "/license")
            page = c.get("/license")
            self.assertIn('href="/memory"', page.text, state)

    def test_not_signed_in_still_sees_nothing(self):
        c = self.client(signed_in=False)
        for m, p in self.MINE:
            self.assertIn(c.request(m, p, json={} if m == "POST" else None).status_code, (401, 303), p)


class Voice(unittest.TestCase):
    def fetch(self, files, home):
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
                b = files.get(self.path)
                self.send_response(404 if b is None else 200)
                size = len(b or b"") + (10 if b == b"cut" else 0)
                self.send_header("Content-Length", str(size)); self.end_headers(); self.wfile.write(b or b"")
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.shutdown)
        u = f"http://127.0.0.1:{s.server_port}"
        shop = [{"id": "v", "label": "v", "size": "1", "files": [u + "/v.onnx", u + "/v.onnx.json"]}]
        with mock.patch.object(main, "PIPER_VOICE_CATALOGUE", shop), mock.patch.object(main.Path, "home", lambda: Path(home)), \
                mock.patch.object(main.auth, "validate_session", lambda t: True), \
                mock.patch.object(main.lic, "get_status", lambda: {"state": "licensed"}):
            return TestClient(main.app).post("/api/speech/download-voice", json={"voice_id": "v"}).text

    def test_complete_is_only_said_when_the_voice_is_whole(self):
        for files, good in (({"/v.onnx": b"model", "/v.onnx.json": b"{}"}, True), ({"/v.onnx": b"model"}, False),
                            ({}, False), ({"/v.onnx": b"cut", "/v.onnx.json": b"{}"}, False)):
            with tempfile.TemporaryDirectory() as home:
                said = self.fetch(files, home)
                self.assertEqual('"complete"' in said, good, said)
                self.assertEqual('"error"' in said, not good, said)
                left = sorted(p.name for p in (Path(home) / "piper").iterdir())
                self.assertEqual(left, ["v.onnx", "v.onnx.json"] if good else [])


@unittest.skipUnless(shutil.which("pwsh"), "PowerShell not here")
class WindowsReadmeInstall(unittest.TestCase):
    def config(self, extras_works=True):
        src = (ROOT / "install.ps1").read_text(encoding="utf-8-sig")
        a = src.index('$configFile = "$CONFIG_DIR\\kin_config.json"')
        part = src[a:src.index("\n}\n", src.index("leaving it alone", a)) + 3]
        run = re.search(r"^function Invoke-EbNative \{.*?^\}", src, re.M | re.S)[0]
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        os.symlink(ROOT, d + "/app")
        part = part.replace("$CONFIG_DIR\\", "$CONFIG_DIR/").replace("$APP_DIR\\scripts\\", "$APP_DIR/scripts/" if extras_works else "$APP_DIR/nothere/")
        ps = (f"$ErrorActionPreference='Stop'; $script:EbRun=$null; $CONFIG_DIR='{d}'; $APP_DIR='{d}/app'; $Python='{sys.executable}'\n"
              "function Write-Step($t,$c){ Write-Output $t }\n" + run + "\n" + part)
        r = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True, timeout=120)
        f = Path(d) / "kin_config.json"
        return r, json.loads(f.read_text()) if f.exists() else None

    def test_every_extra_starts_off(self):
        import extras
        r, cfg = self.config()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(any(extras.is_on(cfg, k) for k in extras.EXTRA_KEYS), cfg)
        self.assertEqual(cfg["vault_url"], "http://localhost:8765")

    def test_it_stops_rather_than_start_with_them_on(self):
        r, cfg = self.config(extras_works=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIsNone(cfg)


if __name__ == "__main__":
    unittest.main()
