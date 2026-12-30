"""The Memory page's "Forget saved chats", in a real browser. No port is opened: every request goes to the app in this process."""
import json
import tempfile
import unittest
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

import test_review_1368 as R

TURNS = json.dumps([{"role": "user", "content": "my pin is 4471"}, {"role": "assistant", "content": "noted"}])
HOST = "http://127.0.0.1:8090"


@unittest.skipUnless(sync_playwright, "playwright is not here")
class Page(unittest.TestCase):
    def setUp(self):
        R.SecondStore.setUp(self)
        import cluster
        p = R.mock.patch.object(cluster, "KIN_BY_NAME", {k["name"]: k for k in cluster.KIN}); p.start(); self.addCleanup(p.stop)
        pw = sync_playwright().start(); self.addCleanup(pw.stop)
        try:
            b = pw.chromium.launch()
        except Exception as e:
            self.skipTest(f"no browser: {e}")
        self.addCleanup(b.close)
        self.ctx = b.new_context()
        self.ctx.route("**/*", self.answer)
        self.errors = []

    def answer(self, route):
        q = route.request
        if not q.url.startswith(HOST):
            return route.abort()
        r = self.c.request(q.method, q.url[len(HOST):], content=q.post_data, headers={"content-type": q.headers.get("content-type", "")})
        route.fulfill(status=r.status_code, body=r.content, headers={"content-type": r.headers.get("content-type", "")})

    def open(self, path):
        p = self.ctx.new_page()
        p.on("pageerror", lambda e: self.errors.append(str(e)))
        p.on("dialog", lambda d: d.accept())
        p.goto(HOST + path)
        return p

    def seed(self, page, **more):
        page.evaluate("v => { for (const k in v) localStorage.setItem(k, v[k]); }",
                      {"kin_chat_Ada": TURNS, "eb_home_Ada": TURNS, "eb_room_history": TURNS, "eb_theme": "dark", **more})

    def keys(self, page):
        return set(page.evaluate("Object.keys(localStorage)"))

    def test_it_says_what_is_there_then_forgets_it_and_the_open_chats(self):
        mem = self.open("/memory"); self.seed(mem)
        chat = self.open("/kin/Ada")
        chat.wait_for_selector("text=my pin is 4471")
        mem.click("#forget-chats-btn")
        mem.wait_for_selector("#chats-panel", state="visible")
        self.assertIn("2 saved chats on this computer (Ada: 2)", mem.inner_text("#chats-what"))
        self.assertIn("A dated copy is kept first", mem.inner_text("#chats-copy"))
        self.assertIn("Far", mem.inner_text("#chats-left"))
        self.assertEqual(R.count(self.mine), 3)                              # looking removes nothing
        mem.click("#chats-go")
        mem.wait_for_function("document.getElementById('manage-status').textContent.startsWith('Forgot 2')")
        self.assertEqual((R.count(self.mine), R.count(self.outside)), (1, 3))
        self.assertEqual(len(list((self.data / "forgotten").glob("*/*.db"))), 1)
        self.assertFalse({"kin_chat_Ada", "eb_home_Ada", "eb_room_history"} & self.keys(mem))
        self.assertIn("eb_theme", self.keys(mem))
        chat.wait_for_function("document.body && !document.body.innerText.includes('4471')", timeout=8000)      # the other tab lets go too
        self.assertEqual(self.errors, [])

    def test_erase_and_thoughts_and_cancel(self):
        mem = self.open("/memory")
        mem.click("#forget-chats-btn"); mem.wait_for_selector("#chats-panel", state="visible")
        mem.click("text=Cancel"); self.assertFalse(mem.is_visible("#chats-panel"))
        mem.click("#forget-chats-btn"); mem.check("#chats-own")
        mem.wait_for_function("document.getElementById('chats-go').textContent.includes('3 saved chats and thoughts')")
        mem.check("#chats-erase")
        self.assertIn("cannot be undone", mem.inner_text("#chats-copy"))
        mem.click("#chats-go")
        mem.wait_for_function("document.getElementById('manage-status').textContent.startsWith('Forgot 3')")
        self.assertEqual((R.count(self.mine), R.count(self.outside)), (0, 3))
        self.assertFalse((self.data / "forgotten").exists())
        self.assertEqual(self.errors, [])

    def test_a_number_that_moved_forgets_nothing(self):
        mem = self.open("/memory"); self.seed(mem)
        mem.click("#forget-chats-btn"); mem.wait_for_selector("#chats-panel", state="visible")
        import sqlite3
        c = sqlite3.connect(self.mine); c.execute("INSERT INTO thoughts (mode, prompt, thought) VALUES ('conversation','a','b')"); c.commit(); c.close()
        mem.click("#chats-go")
        mem.wait_for_function("document.getElementById('manage-status').textContent.includes('changed since you looked')")
        self.assertEqual(R.count(self.mine), 4); self.assertIn("kin_chat_Ada", self.keys(mem))
        self.assertIn("3 saved chats", mem.inner_text("#chats-what"))        # and it shows the new number

    def test_the_page_says_who_was_turned_away_in_words_that_help(self):
        import store_key
        for keyless, says, never in ((True, "another account on this computer is trying", "could not reach the memory"), (False, '"wander" could not reach the memory', "another account")):
            st = {"online": True, "refused": {"who": store_key.KEYLESS if keyless else "wander", "when": "2026-01-02 03:04:05", "keyless": keyless}}
            self.ctx.route("**/api/vault/status", lambda r, _q, st=st: r.fulfill(status=200, body=json.dumps(st), headers={"content-type": "application/json"}))
            mem = self.open("/memory"); mem.wait_for_function("document.getElementById('store-note').textContent.length > 0")
            t = mem.inner_text("#store-note"); self.assertIn(says, t); self.assertNotIn(never, t); self.assertIn("2026-01-02", t)

    def test_forgetting_does_not_undo_an_ending(self):
        mem = self.open("/memory"); self.seed(mem, kin_chat_Ada_ended="1", eb_home_ended_Ada="1")
        mem.click("#forget-chats-btn"); mem.wait_for_selector("#chats-panel", state="visible")
        mem.click("#chats-go")
        mem.wait_for_function("document.getElementById('manage-status').textContent.startsWith('Forgot')")
        self.assertTrue({"kin_chat_Ada_ended", "eb_home_ended_Ada"} <= self.keys(mem))
        chat = self.open("/kin/Ada")
        self.assertTrue(chat.evaluate("[...document.querySelectorAll('textarea')].some(t => t.disabled)"))
        self.assertNotIn("4471", chat.inner_text("body"))


if __name__ == "__main__":
    unittest.main()
