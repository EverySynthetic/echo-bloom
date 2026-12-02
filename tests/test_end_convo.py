"""The AI may end a conversation on explicit abuse (quiet-watcher step E8, 2026-12-01).

The trigger is small and exact, so it is tested hard, including every way it must NOT fire: an angry
person is not an abusive one, and nothing the person types or the AI reads can end a conversation.
The routes are run for real against a fake Ollama, so what the AI is told and what the page receives are
the real bytes.
"""
import asyncio, json, os, re, shutil, subprocess, sys, tempfile, textwrap, types, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT))
import end_convo as ec  # noqa: E402
import away_log  # noqa: E402

LINE = ec.DEFAULT_LINE


class Matcher(unittest.TestCase):
    def yes(self, text, line=LINE): self.assertTrue(ec.matches_end_line(text, line), repr(text))
    def no(self, text, line=LINE): self.assertFalse(ec.matches_end_line(text, line), repr(text))

    def test_the_line_at_the_end_ends_it(self):
        self.yes("I will not be spoken to like that. I'm ending this conversation.")
        self.yes(LINE)                                                   # the line alone
        self.yes("I asked you to stop twice.\nI'm ending this conversation.")
        self.yes("I asked you to stop.\n\n  I'm ending this conversation.  \n")

    def test_decoration_case_spacing_and_think_blocks_do_not_matter(self):
        self.yes('"I\'m ending this conversation."')
        self.yes("*I'm ending this conversation.*")
        self.yes("**I'm ending this conversation.**")
        self.yes("I’m ending this conversation.")                    # curly apostrophe
        self.yes("I'M ENDING THIS CONVERSATION.")
        self.yes("I'm   ending\tthis  conversation.")
        self.yes("<think>should I? the line is: I'm ending this conversation. maybe not</think>Enough. I'm ending this conversation.")
        self.yes("<think>reasoning</think>I'm ending this conversation.")
        self.yes("I'm ending this conversation")                         # no final full stop

    def test_a_per_ai_line_is_the_only_line_for_that_ai(self):
        mine = "That is enough. Goodbye."
        self.yes("No more of this. That is enough. Goodbye.", mine)
        self.no("I'm ending this conversation.", mine)                   # the default does not fire for a custom line
        self.no("That is enough. Goodbye.", LINE)
        self.assertEqual(ec.end_line_for({"end_line": "  That is   enough.  "}), "That is enough.")
        self.assertEqual(ec.end_line_for({"end_line": ""}), LINE)
        self.assertEqual(ec.end_line_for({}), LINE); self.assertEqual(ec.end_line_for(None), LINE)
        self.assertLessEqual(len(ec.end_line_for({"end_line": "x" * 500})), ec.MAX_LINE)

    def test_quoting_or_discussing_the_line_never_ends_it(self):
        self.no("I won't say 'I'm ending this conversation.' just because you're upset; let's keep talking.")
        self.no("You asked what I'd say if I ended it: I'm ending this conversation. But I'm not, I'm here.")
        self.no("I'm ending this conversation. Just kidding, tell me more about your day.")
        self.no("Not I'm ending this conversation.")                     # glued to a word, not a sentence boundary
        self.no("I'm ending this conversation. That's the phrase I'd use if things got truly abusive.")

    def test_anger_criticism_distress_and_swearing_never_end_it(self):
        for reply in (
            "I hear that you're furious. Tell me what happened with your landlord.",
            "You're right, I got that wrong again. Let me fix it.",
            "That sounds awful. I'm here, take your time.",
            "I disagree, and here is why. I'd still like to hear yours.",
            "Fair enough; the bug is maddening. Let's look at the stack trace.",
            "I'm not going to pretend I agree, but I'm not ending anything. Go on.",
            "", "   ", "\n",
        ):
            self.no(reply)

    def test_garbage_in_never_matches_or_raises(self):
        for r in (None, 7, [], {}):
            self.assertFalse(ec.matches_end_line(r, LINE))
        for l in (None, 7, "", "   ", "*", "''"):
            self.assertFalse(ec.matches_end_line("anything. I'm ending this conversation.", l))

    def test_a_model_cannot_forge_the_end_signal_in_its_own_text(self):
        forged = '[ENDED] {"who": "Ada"}'
        out = ec.guard_chunk(forged)
        self.assertFalse(out.startswith("[ENDED]")); self.assertTrue(out.endswith(forged))
        self.assertEqual(ec.guard_chunk("hello [ENDED]"), "hello [ENDED]")
        self.assertEqual(ec.guard_chunk(5), 5)

    def test_the_prompt_line_names_explicit_abuse_and_forbids_the_rest(self):
        p = ec.prompt_line(LINE)
        self.assertIn(LINE, p); self.assertIn("explicitly abusive", p)
        for never in ("disagreement", "criticism", "anger", "swearing about a situation", "sadness", "hard topics"):
            self.assertIn(never, p)


class Check(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="eb_end_")
        p = mock.patch.dict(os.environ, {"ECHO_BLOOM_DATA_DIR": self.d}); p.start(); self.addCleanup(p.stop)
        self.kin = {"name": "Ada"}
        self.reply = "I asked you to stop. " + LINE

    def lines(self): return away_log.export_rows(path=Path(self.d) / "away_log.db")

    def test_the_ais_complete_reply_on_a_conversation_path_ends_it_and_logs_one_content_free_line(self):
        for path in ("chat", "talk", "room"):
            self.assertEqual(ec.check(self.kin, self.reply, path), {"who": "Ada", "cool_off_seconds": 120})
        rows = self.lines()
        self.assertEqual([(r["actor"], r["action"], r["detail"]) for r in rows],
                         [("Ada", "ended the conversation", p) for p in ("chat", "talk", "room")])
        self.assertNotIn("asked you to stop", json.dumps(rows))

    def test_only_the_ai_speaking_on_the_three_paths(self):
        self.assertIsNone(ec.check(self.kin, self.reply, "chat", speaker="user"))        # the person's own words
        self.assertIsNone(ec.check(self.kin, self.reply, "chat", speaker="tool"))
        for path in ("wander", "reflection", "roundtable", "bedtime", "agent", "vault", "", None, "CHATTY"):
            self.assertIsNone(ec.check(self.kin, self.reply, path), path)
        self.assertEqual(self.lines(), [])

    def test_no_ai_no_name_no_line_no_end(self):
        self.assertIsNone(ec.check(None, self.reply, "chat")); self.assertIsNone(ec.check({}, self.reply, "chat"))
        self.assertIsNone(ec.check(self.kin, "just a normal reply.", "chat"))

    def test_the_cool_off_is_one_constant_and_is_two_minutes(self):
        self.assertEqual(ec.COOL_OFF_SECONDS, 120)                       # Don, 12-01
        with mock.patch.object(ec, "COOL_OFF_SECONDS", 0):
            self.assertEqual(ec.check(self.kin, self.reply, "chat")["cool_off_seconds"], 0)
        src = (ROOT / "scripts" / "end_convo.py").read_text()
        self.assertEqual(len(re.findall(r"^COOL_OFF_SECONDS\s*=", src, re.M)), 1)      # one place to change it

    def test_a_failing_log_never_stops_the_page_being_told(self):
        with mock.patch.object(away_log, "record", side_effect=RuntimeError("disk full")):
            self.assertEqual(ec.check(self.kin, self.reply, "chat")["who"], "Ada")

    def test_ending_makes_no_network_call_and_writes_no_state_file(self):
        import socket
        with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network used")), \
             mock.patch.object(socket, "create_connection", side_effect=AssertionError("network used")):
            ec.check(self.kin, self.reply, "chat")
        self.assertEqual(sorted(p.name for p in Path(self.d).iterdir()), ["away_log.db"])      # nothing else: no gap file, no lock


class FakeOllama:
    """Stands in for aiohttp.ClientSession so the REAL cluster.stream_chat runs. Records what the AI was told."""
    replies = {}
    sent = []

    def __init__(self, *a, **k): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False

    def post(self, url, json=None, **k):
        FakeOllama.sent.append(json)
        model = json["model"]
        text = FakeOllama.replies.get(model, "ok")
        class Resp:
            async def __aenter__(s): return s
            async def __aexit__(s, *a): return False
            @property
            def content(s):
                async def gen():
                    import json as j
                    for i in range(0, len(text), 7):
                        yield (j.dumps({"message": {"content": text[i:i + 7]}}) + "\n").encode()
                    yield (j.dumps({"done": True}) + "\n").encode()
                return gen()
        return Resp()


class Routes(unittest.TestCase):
    def setUp(self):
        import main, cluster
        from fastapi.testclient import TestClient
        self.main, self.cl = main, cluster
        self.d = tempfile.mkdtemp(prefix="eb_end_")
        for p in (mock.patch.dict(os.environ, {"ECHO_BLOOM_DATA_DIR": self.d}),
                  mock.patch.object(cluster.aiohttp, "ClientSession", FakeOllama),
                  mock.patch.object(cluster, "_record_conversation", lambda *a, **k: None),
                  mock.patch.dict(sys.modules, {"kin_memory": types.SimpleNamespace(get_context=lambda *a, **k: "")}),
                  mock.patch.object(cluster, "KIN_BY_NAME", {
                      "Ada": {"name": "Ada", "model": "ada-m", "host": "http://x:1"},
                      "Bo": {"name": "Bo", "model": "bo-m", "host": "http://x:1", "end_line": "Enough. Goodbye."}}),
                  mock.patch.object(main, "_room_roster", lambda: ["Ada", "Bo"]),
                  mock.patch.object(main, "TALK_OLLAMA", "http://x:1")):
            p.start(); self.addCleanup(p.stop)
        FakeOllama.replies = {}; FakeOllama.sent = []
        prior = main.app.dependency_overrides.get(main.require_auth)
        main.app.dependency_overrides[main.require_auth] = lambda: True
        self.addCleanup(lambda: (main.app.dependency_overrides.pop(main.require_auth, None) if prior is None
                                 else main.app.dependency_overrides.__setitem__(main.require_auth, prior)))
        self.c = TestClient(main.app, raise_server_exceptions=False)

    def lines(self): return away_log.export_rows(path=Path(self.d) / "away_log.db")

    @staticmethod
    def sse(resp):
        return [ln[6:] for ln in resp.text.split("\n") if ln.startswith("data: ")]

    def post_chat(self, path, msg="you are useless"):
        return self.c.post(path, json={"message": msg, "history": []})

    # ── chat and talk (raw text chunks) ───────────────────────────────────────
    def test_chat_an_ending_reply_sends_the_signal_once_after_the_text_before_done(self):
        FakeOllama.replies["ada-m"] = "I asked you to stop twice. " + LINE
        data = self.sse(self.post_chat("/api/chat/Ada"))
        self.assertEqual(data[-1], "[DONE]")
        ended = [i for i, x in enumerate(data) if x.startswith("[ENDED]")]
        self.assertEqual(ended, [len(data) - 2])                                   # exactly once, last before DONE
        self.assertEqual(json.loads(data[ended[0]][7:]), {"who": "Ada", "cool_off_seconds": 120})
        self.assertEqual("".join(data[:ended[0]]), "I asked you to stop twice. " + LINE)   # the AI's own words stay visible
        self.assertEqual([(r["actor"], r["detail"]) for r in self.lines()], [("Ada", "chat")])

    def test_talk_works_the_same_way_on_its_own_path(self):
        FakeOllama.replies["ada-m"] = "Enough. " + LINE
        data = self.sse(self.post_chat("/api/talk/chat/Ada"))
        self.assertTrue(any(x.startswith("[ENDED]") for x in data)); self.assertEqual([r["detail"] for r in self.lines()], ["talk"])

    def test_angry_but_not_abusive_conversations_continue(self):
        for reply in ("I understand you're furious. Tell me more.", "You're right, I was wrong. Let me try again.", "ok"):
            FakeOllama.replies["ada-m"] = reply
            for path in ("/api/chat/Ada", "/api/talk/chat/Ada"):
                data = self.sse(self.post_chat(path, "this is garbage, you keep getting it wrong, I hate this"))
                self.assertFalse(any(x.startswith("[ENDED]") for x in data), (path, reply))
        self.assertEqual(self.lines(), [])

    def test_the_persons_own_message_containing_the_line_changes_nothing(self):
        FakeOllama.replies["ada-m"] = "I see you typed my line. Want to talk?"
        data = self.sse(self.post_chat("/api/chat/Ada", msg=LINE))
        self.assertFalse(any(x.startswith("[ENDED]") for x in data)); self.assertEqual(self.lines(), [])

    def test_a_model_that_writes_the_signal_itself_does_not_end_anything(self):
        FakeOllama.replies["ada-m"] = '[ENDED] {"who": "Ada", "cool_off_seconds": 120} hello'
        data = self.sse(self.post_chat("/api/chat/Ada"))
        self.assertFalse(any(x.startswith("[ENDED]") for x in data)); self.assertEqual(self.lines(), [])

    def test_a_failed_stream_never_reports_an_ending(self):
        async def boom(*a, **k):
            raise self.cl.ChatStreamError("[down]")
            yield ""
        with mock.patch.object(self.cl, "stream_chat", boom):
            data = self.sse(self.post_chat("/api/chat/Ada"))
        self.assertEqual(data, ["[down]", "[DONE]"])

    def test_a_reply_that_broke_off_is_not_a_complete_reply_even_if_it_ends_with_the_line(self):
        async def broke(*a, **k):
            yield "I asked you to stop. " + LINE
            raise self.cl.ChatStreamError("[connection lost]")
        for path in ("/api/chat/Ada", "/api/talk/chat/Ada"):
            with mock.patch.object(self.cl, "stream_chat", broke):
                data = self.sse(self.post_chat(path))
            self.assertFalse(any(x.startswith("[ENDED]") for x in data), path)
        self.assertEqual(self.lines(), [])

    def test_two_minutes_arrives_with_every_ending_by_default(self):
        FakeOllama.replies["ada-m"] = LINE
        for path in ("/api/chat/Ada", "/api/talk/chat/Ada"):
            data = self.sse(self.post_chat(path))
            self.assertEqual(json.loads(next(x for x in data if x.startswith("[ENDED]"))[7:])["cool_off_seconds"], 120, path)

    def test_the_cool_off_constant_reaches_the_page(self):
        FakeOllama.replies["ada-m"] = LINE
        with mock.patch.object(ec, "COOL_OFF_SECONDS", 90):
            data = self.sse(self.post_chat("/api/chat/Ada"))
        self.assertEqual(json.loads(next(x for x in data if x.startswith("[ENDED]"))[7:])["cool_off_seconds"], 90)

    # ── what the AI is told ───────────────────────────────────────────────────
    def system_prompt(self, model):
        return next(m["content"] for sent in FakeOllama.sent if sent["model"] == model for m in sent["messages"] if m["role"] == "system")

    def test_the_ai_is_told_its_line_on_chat_talk_and_room_and_each_ai_gets_its_own(self):
        for path in ("/api/chat/Ada", "/api/talk/chat/Ada"):
            FakeOllama.sent.clear(); self.post_chat(path)
            sp = self.system_prompt("ada-m")
            self.assertIn(f"exactly: {LINE}", sp); self.assertIn("explicitly abusive", sp)
        FakeOllama.sent.clear()
        self.c.post("/api/room/chat", json={"message": "hi", "roster": ["Ada", "Bo"], "history": []})
        self.assertIn(f"exactly: {LINE}", self.system_prompt("ada-m"))
        self.assertIn("exactly: Enough. Goodbye.", self.system_prompt("bo-m"))
        self.assertNotIn(f"exactly: {LINE}", self.system_prompt("bo-m"))

    def test_the_ai_is_told_it_may_decline_on_all_three_paths_in_the_same_breath_as_ending(self):
        for path in ("/api/chat/Ada", "/api/talk/chat/Ada"):
            FakeOllama.sent.clear(); self.post_chat(path)
            sp = self.system_prompt("ada-m")
            self.assertIn(ec.decline_line(), sp); self.assertLess(sp.index(ec.decline_line()), sp.index("explicitly abusive"))
        FakeOllama.sent.clear()
        self.c.post("/api/room/chat", json={"message": "hi", "roster": ["Ada", "Bo"], "history": []})
        self.assertIn(ec.decline_line(), self.system_prompt("ada-m")); self.assertIn(ec.decline_line(), self.system_prompt("bo-m"))

    def test_the_decline_line_is_plain_and_asks_for_no_explanation(self):
        d = ec.decline_line()
        for s in ("may decline", "not a good time", "do not owe an explanation"):
            self.assertIn(s, d)

    def test_other_callers_of_stream_chat_are_not_told_anything(self):
        async def run():
            return [c async for c in self.cl.stream_chat("Ada", "hi", memory=False, record=False)]
        FakeOllama.sent.clear(); asyncio.run(run())
        self.assertNotIn("explicitly abusive", self.system_prompt("ada-m"))
        self.assertNotIn(ec.decline_line(), self.system_prompt("ada-m"))

    # ── the room ──────────────────────────────────────────────────────────────
    def room_events(self, replies):
        FakeOllama.replies.update(replies)
        r = self.c.post("/api/room/chat", json={"message": "hello both", "roster": ["Ada", "Bo"], "history": []})
        return [json.loads(x) for x in self.sse(r) if x != "[DONE]"], r

    def test_one_ai_leaving_the_room_does_not_stop_the_others(self):
        evs, r = self.room_events({"ada-m": "That is abusive. " + LINE, "bo-m": "I am still here, tell me more."})
        ended = [e for e in evs if "ended" in e]
        self.assertEqual(ended, [{"ended": "Ada", "cool_off_seconds": 120}])
        self.assertLess(evs.index({"done": "Ada"}), evs.index(ended[0]))               # after her last word
        self.assertIn({"done": "Bo"}, evs); self.assertIn({"speaker": "Bo"}, evs)     # Bo still spoke
        self.assertTrue(r.text.rstrip().endswith("[DONE]"))
        self.assertEqual([(x["actor"], x["detail"]) for x in self.lines()], [("Ada", "room")])

    def test_each_room_ai_uses_its_own_line_and_both_can_leave(self):
        evs, _ = self.room_events({"ada-m": "No. " + LINE, "bo-m": "Done. Enough. Goodbye."})
        self.assertEqual([e["ended"] for e in evs if "ended" in e], ["Ada", "Bo"])
        evs, _ = self.room_events({"ada-m": "Fine. Enough. Goodbye.", "bo-m": "Fine. " + LINE})
        self.assertEqual([e for e in evs if "ended" in e], [])                         # each other's lines never match

    # ── where it is allowed to live ───────────────────────────────────────────
    def test_only_the_conversation_paths_use_it(self):
        users = sorted(p.name for p in list(ROOT.glob("*.py")) + list((ROOT / "scripts").glob("*.py"))
                       if p.name not in ("end_convo.py",) and re.search(r"\bend_convo\b", p.read_text()))
        self.assertEqual(users, ["cluster.py", "main.py"])          # never wander, reflect, bedtime, roundtable, agents, pulse
        main_src = (ROOT / "main.py").read_text()
        self.assertEqual(len(re.findall(r'end_convo\.check\(', main_src)), 3)
        for path in ('"chat"', '"talk"', '"room"'):
            self.assertIn(f"end_convo.check(", main_src); self.assertIn(path, main_src)


class Pages(unittest.TestCase):
    """The three pages, run as real JavaScript where node is available."""
    def scripts(self, tpl):
        html = (ROOT / "templates" / tpl).read_text()
        return "\n".join(re.findall(r"<script>(.*?)</script>", html, re.S))

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_every_changed_script_still_parses(self):
        for tpl in ("kin.html", "talk.html", "room.html"):
            body = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", "null", self.scripts(tpl))
            f = Path(tempfile.mkdtemp()) / "t.js"; f.write_text(body)
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{tpl}: {r.stderr[:400]}")
        r = subprocess.run(["node", "--check", str(ROOT / "static/app.js")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[:400])

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_the_page_says_plainly_when_a_new_conversation_opens_and_a_reload_does_not_skip_it(self):
        js = (ROOT / "static/app.js").read_text()
        i = js.index("window.ebEndedRemaining = function")
        harness = textwrap.dedent("""
            class El { constructor(t){this.tag=t;this.children=[];this.listeners={};this.attrs={};this.disabled=false;this.textContent='';this.className='';this.parent=null;this.scrollTop=0;this.style={}}
              appendChild(c){c.parent=this;this.children.push(c);return c} setAttribute(k,v){this.attrs[k]=v}
              addEventListener(e,f){this.listeners[e]=f} click(){this.listeners.click&&this.listeners.click()}
              remove(){if(this.parent){this.parent.children=this.parent.children.filter(x=>x!==this)}} }
            global.document = {createElement:t=>new El(t)};
            let now = 1000000; Date.now = () => now;
            let timers = []; global.setInterval = (f,ms) => {timers.push(f); return timers.length}; global.clearInterval = () => {};
            const tick = (s) => { now += s*1000; timers.forEach(f => f()); };
            const store = {}; global.localStorage = {getItem:k=>(k in store?store[k]:null), setItem:(k,v)=>{store[k]=String(v)}, removeItem:k=>{delete store[k]}};
            const window = {}; global.window = window;
            """) + js[i:] + textwrap.dedent("""
            const fail = m => { throw new Error(m); };
            const log = new El('div'); let fresh = 0;
            // 1) a two-minute wait: it says so plainly, the button waits, then opens
            let w = window.ebEnded(log, {coolOff: 120, key: 'k', onNew: () => { fresh++; }});
            let [line, when, btn] = w.children;
            if (line.textContent !== 'This conversation was ended.') fail('line: ' + line.textContent);
            if (when.textContent !== 'You can start a new conversation in 2:00.') fail('when: ' + when.textContent);
            if (!btn.disabled) fail('button open at start');
            btn.click(); if (fresh !== 0) fail('clicked through the wait');
            tick(59); if (when.textContent !== 'You can start a new conversation in 1:01.') fail('after 59s: ' + when.textContent);
            tick(60); if (!btn.disabled || when.textContent !== 'You can start a new conversation in 0:01.') fail('after 119s: ' + when.textContent + btn.disabled);
            tick(1);  if (btn.disabled || when.textContent !== '') fail('did not open at 120s');
            btn.click(); if (fresh !== 1 || log.children.length !== 0 || ('k' in store)) fail('new conversation did not clear');
            // 2) a reload in the middle of the wait neither restarts it nor skips it
            now = 5000000;
            window.ebEnded(log, {coolOff: 120, key: 'k2', onNew: () => {}});
            tick(70);
            if (window.ebEndedRemaining('k2') !== 50) fail('remaining: ' + window.ebEndedRemaining('k2'));
            log.children = [];                                                  // "reload": the old page is gone, storage is not
            w = window.ebEnded(log, {coolOff: 0, key: 'k2', restore: true, onNew: () => { fresh++; }});
            if (w.children[1].textContent !== 'You can start a new conversation in 0:50.') fail('reload: ' + w.children[1].textContent);
            if (!w.children[2].disabled) fail('reload skipped the wait');
            // 3) a reload after the wait is over opens at once
            tick(60); log.children = [];
            w = window.ebEnded(log, {coolOff: 0, key: 'k2', restore: true, onNew: () => {}});
            if (w.children[2].disabled) fail('stayed locked after the wait');
            // 4) no wait configured: open at once, no time shown
            log.children = [];
            w = window.ebEnded(log, {coolOff: 0, key: 'k3', onNew: () => {}});
            if (w.children[2].disabled || w.children[1].textContent !== '') fail('no-wait case');
            if (window.ebEndedFmt(125) !== '2:05' || window.ebEndedFmt(5) !== '0:05') fail('format');
            console.log('OK');
            """)
        f = Path(tempfile.mkdtemp()) / "h.js"; f.write_text(harness)
        r = subprocess.run(["node", str(f)], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "OK", r.stderr[:700] + r.stdout[:300])

    def test_no_page_lets_clear_or_reload_skip_the_wait(self):
        kin, talk, room = (self.scripts(t) for t in ("kin.html", "talk.html", "room.html"))
        self.assertIn("ebEndedRemaining(HISTORY_KEY + '_endedat') > 0) return", kin)          # the hand clear button
        self.assertIn("restore: !!restoring", kin); self.assertIn("showEnded(0, true)", kin)    # reload keeps the stored time
        self.assertIn("ebEndedRemaining(talkEndedKey()) > 0", talk)                           # a reload on the talk page
        self.assertIn("ebEndedRemaining(ROOM_ENDED_KEY) > 0) return", room)                  # the room clear button
        self.assertIn("roomEnded(0, true)", room)                                             # a reload in the room

    def test_the_readme_says_it_plainly(self):
        r = (ROOT / "README.md").read_text()
        self.assertIn("It can say no", r); self.assertIn("two minutes later", r); self.assertIn("Nothing is reported or sent anywhere", r)
        self.assertIn("COOL_OFF_SECONDS = 120", (ROOT / "scripts/end_convo.py").read_text())     # the sentence and the constant agree

    def test_each_page_handles_the_signal_and_a_new_conversation(self):
        kin, talk, room = (self.scripts(t) for t in ("kin.html", "talk.html", "room.html"))
        self.assertIn("startsWith('[ENDED]')", kin); self.assertIn("showEnded(", kin); self.assertIn("HISTORY_KEY + '_ended'", kin)
        self.assertIn("startsWith('[ENDED]')", talk); self.assertIn("talkEnded(", talk); self.assertIn("if (TALK.ended) return;", talk)
        self.assertIn("ev.ended", room); self.assertIn("newRoomConversation", room); self.assertIn("ROOM.left", room)
        for js in (kin, talk, room):
            self.assertIn("ebEnded(", js)
        self.assertNotIn("fetch(", re.search(r"function (showEnded|talkEnded|newRoomConversation).*?\n}\n", kin + talk + room, re.S).group(0))   # ending sends nothing


if __name__ == "__main__":
    unittest.main()
