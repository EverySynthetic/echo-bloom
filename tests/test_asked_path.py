"""What decides whether a page needs a license, or a login, is the address asked for, never the Host header."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
HOSTS = ("127.0.0.1:8090", "127.0.0.1:1/license?", "x/license#", "127.0.0.1:1/login?", "x/api/")


class AskedPath(unittest.TestCase):
    def setUp(self):
        import main
        from fastapi.testclient import TestClient
        self.main, self.c = main, TestClient(main.app, raise_server_exceptions=False, follow_redirects=False)
        o = mock.patch.dict(main.app.dependency_overrides, {}, clear=True); o.start(); self.addCleanup(o.stop)     # the real checks
        p = mock.patch.object(main.lic, "get_status", lambda *a, **k: {"state": sorted(main.lic.SERVICE_BLOCK_STATES)[0], "reason": "x"})
        p.start(); self.addCleanup(p.stop)

    def test_the_license_check_can_not_be_talked_past(self):
        with mock.patch.object(self.main.auth, "validate_session", lambda t: True):
            for h in HOSTS:
                self.assertEqual(self.c.get("/api/cluster", headers={"host": h}).status_code, 402, h)
                r = self.c.get("/room", headers={"host": h}); self.assertEqual((r.status_code, r.headers.get("location")), (303, "/license"), h)

    def test_the_login_can_not_be_talked_past(self):
        for h in HOSTS:
            self.assertEqual(self.c.get("/api/cluster", headers={"host": h}).status_code, 401, h)
            self.assertEqual(self.c.get("/api/memory/export", headers={"host": h}).status_code, 401, h)
            self.assertEqual(self.c.post("/api/memory/chats/forget", json={}, headers={"host": h}).status_code, 401, h)
            r = self.c.get("/memory", headers={"host": h}); self.assertEqual((r.status_code, r.headers.get("location")), (303, "/login"), h)


if __name__ == "__main__":
    unittest.main()
