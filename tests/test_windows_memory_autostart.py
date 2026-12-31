"""On Windows nothing but a button started the memory server, so after a sign-in the AIs had no memory (2026-12-30).

The start itself is run for real, in a throwaway home on a free port. Whether this is Windows is the only thing pretended.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from test_store_key import ROOT, SCRIPTS, Case, K, port, raw

sys.path.insert(0, str(ROOT))
import main  # noqa: E402


class Autostart(unittest.TestCase):
    def begin(self, windows, url="http://127.0.0.1:8765", result=None):
        called = []

        async def fake():
            called.append(1)
            if isinstance(result, Exception):
                raise result
            return result or {"started": True}

        async def go():
            main.app.state.vault_autostart = None
            await main.check_setup()
            t = main.app.state.vault_autostart
            if t:
                await t
        with mock.patch.object(main, "_ON_WINDOWS", windows), mock.patch.object(main, "_start_vault", fake), \
                mock.patch.object(main, "_vault_url", lambda: url):
            asyncio.run(go())
        return called

    def test_windows_starts_it_with_the_app(self):
        self.assertEqual(self.begin(True), [1])

    def test_linux_and_mac_leave_it_to_the_system(self):
        self.assertEqual(self.begin(False), [])

    def test_a_memory_on_another_computer_is_left_alone(self):
        self.assertEqual(self.begin(True, "http://192.0.2.7:8765"), [])

    def test_a_failed_start_does_not_stop_the_app(self):
        self.assertEqual(self.begin(True, result=OSError("no")), [1])
        self.assertEqual(self.begin(True, result={"started": False, "error": "no"}), [1])


class RealStart(Case):
    def test_it_starts_on_the_configured_port_and_only_once(self):
        kids, real = [], subprocess.Popen

        def popen(*a, **kw):
            kw["env"] = self.env
            kids.append(real(*a, **kw)); return kids[-1]
        self.addCleanup(lambda: [(k.kill(), k.wait()) for k in kids])
        logs = self.home / "logs"
        with mock.patch.object(main, "_vault_url", lambda: self.url()), mock.patch.object(main, "_LOGS_DIR", logs), \
                mock.patch.object(main, "_script", lambda n: SCRIPTS / n), mock.patch.object(main.subprocess, "Popen", popen):
            first = asyncio.run(main._start_vault())
            again = asyncio.run(main._start_vault())
        self.assertTrue(first.get("started"), first)
        self.assertTrue(again.get("already_running"), again)
        self.assertEqual(len(kids), 1)
        self.assertEqual(raw(self.p, "GET", "/recall/all")[0], 401)      # up, and still locked to strangers


class FirstStart(Case):
    def test_a_key_made_while_the_server_answers_is_not_a_false_alarm(self):
        """The very first start: the program looked for the key before the server had made it, and cried refusal."""
        self.start()
        real = K._open

        def slow(*a, **kw):                              # the key appears only once the server has been asked
            hidden.rename(key); return real(*a, **kw)
        key = self.data / K.NAME; hidden = key.with_suffix(".later"); key.rename(hidden)
        with mock.patch.object(K, "_open", slow):
            self.assertIn(K.HEADER, K.headers(self.url(), "t"))
        self.assertIsNone(K.last_refusal())


if __name__ == "__main__":
    unittest.main()
