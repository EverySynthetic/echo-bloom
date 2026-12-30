"""Every page, opened in a real browser: nothing it calls is missing, and a message typed into a chat is sent.

From 2026-12-01 to 1.3.6.7 the function that locks the box on an AI's page was gone. Typing a message there emptied the
box and sent nothing. Every test read the code or asked the server; none opened the page.
"""
import re
import unittest

import test_forget_chats_page as T

PAGES = ("/", "/dashboard", "/kin/Ada", "/kin/Ada/formation", "/room", "/talk", "/advanced", "/about", "/license", "/settings", "/away", "/memory",
         "/cores", "/selfcheck", "/onboard", "/login", "/welcome", "/install")
CALLS = r"(?<![\w.$'\"`-])([A-Za-z_$][\w$]*)\("
WORDS = set("if for while switch catch function return typeof await async new in of else do void delete super case throw yield".split())


class Pages(T.Page):
    def answer(self, route):
        q = route.request
        if q.method == "POST" and re.search(r"/api/(chat|room)", q.url):
            self.sent.append(q.post_data or "")
            return route.fulfill(status=200, headers={"content-type": "text/event-stream"}, body="data: hello back\n\ndata: [DONE]\n\n")
        return super().answer(route)

    def setUp(self):
        super().setUp()
        self.sent = []

    def test_nothing_a_page_calls_is_missing(self):
        seen = 0
        for path in PAGES:
            if self.c.get(path).status_code != 200:
                continue
            p = self.open(path); p.wait_for_timeout(300); seen += 1
            text = p.evaluate("""() => [...document.scripts].filter(s => !s.src).map(s => s.textContent)
                .concat([...document.querySelectorAll('*')].flatMap(e => [...e.attributes].filter(a => a.name.startsWith('on')).map(a => a.value))).join('\\n;')""")
            text = re.sub(r"/\*.*?\*/|(?<![:'\"])//[^\n]*", "", text, flags=re.S)
            names = {n for n in re.findall(CALLS, text)} - WORDS
            missing = p.evaluate("names => names.filter(n => { try { return (0, eval)('typeof ' + n) === 'undefined'; } catch (e) { return false; } })", sorted(names))
            local = {n for n in missing if re.search(r"(?:function\s+|const\s+|let\s+|var\s+|[(,]\s*)" + re.escape(n) + r"\b\s*(?:[=,)(]|=>)", text)}
            with self.subTest(page=path):
                self.assertEqual(sorted(set(missing) - local - {"url", "var", "calc", "rgba", "minmax", "repeat", "scaleY", "_"}), [])
                self.assertEqual([e for e in self.errors if "is not defined" in e], [])
        self.assertGreaterEqual(seen, 5)

    def test_a_message_typed_on_an_ais_page_is_sent_and_answered(self):
        p = self.open("/kin/Ada")
        for n in (1, 2):                                                     # and the box works again afterwards
            p.fill("#chat-input", f"hello {n}"); p.press("#chat-input", "Enter")
            p.wait_for_function("n => document.getElementById('chat-log').innerText.split('hello back').length > n", arg=n, timeout=5000)
            p.wait_for_function("!document.getElementById('chat-input').disabled", timeout=5000)
        self.assertEqual(len(self.sent), 2); self.assertIn("hello 2", self.sent[1]); self.assertEqual(self.errors, [])

    def test_a_message_typed_on_the_first_page_is_sent(self):
        import cluster
        one = [k for k in cluster.KIN if k["name"] == "Ada"]
        import main
        with T.R.mock.patch.object(cluster, "KIN", one), T.R.mock.patch.object(main, "_home_is_quiet", lambda: True):
            p = self.open("/")
            self.assertTrue(p.query_selector("#home"), "with one AI the first page is the simple chat")
            p.fill("#msg", "hello"); p.click("#send"); p.wait_for_function("document.body.innerText.includes('hello back')", timeout=5000)
        self.assertEqual(len(self.sent), 1); self.assertEqual(self.errors, [])

    def test_a_message_typed_in_the_room_is_sent(self):
        p = self.open("/room")
        p.fill("#room-input", "hello all"); p.press("#room-input", "Enter"); p.wait_for_timeout(800)
        self.assertEqual(len(self.sent), 1); self.assertIn("hello all", self.sent[0]); self.assertEqual(self.errors, [])


for _n in [n for n in dir(T.Page) if n.startswith("test_")]:
    setattr(Pages, _n, None)
