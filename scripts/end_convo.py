#!/usr/bin/env python3
"""The AI may end a conversation on explicit abuse (Don, 2026-12-01: "the ability to say no is in
everything we build; if there's explicit abuse the model should be able to disconnect").

How it works, all of it:
  * The system prompt of the three places where a person talks to an AI (chat, talk, room) tells the AI
    it may finish its reply with one agreed line, but only for explicit abuse.
  * When a reply is complete, check() asks: does it END with that line? Nothing else matters: the
    person's own words are never examined, nothing the AI is reading is examined, and nothing outside
    those three paths ever calls it.
  * If so, the page shows one plain line ("This conversation was ended.") and offers a new
    conversation. No lockout, no count, no penalty, nothing sent anywhere, the AI keeps its memory.
  * One content-free line goes to the away log: who, "ended the conversation", and which path.

Standard library only. check() never raises.
"""
import re

DEFAULT_LINE = "I'm ending this conversation."
MAX_LINE = 120
CONVERSATION_PATHS = frozenset({"chat", "talk", "room"})

# Seconds before "New conversation" opens after the AI ends one. Don, 12-01: two minutes. 0 = no wait.
# ONE place to change it; the page gets the number with the event, so no other file needs to know.
# This is a pause, not a lockout: the page says plainly when it opens, nothing is reported, and it
# is the only thing the ending changes.
COOL_OFF_SECONDS = 120

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_WRAP = " \t\r\n\"'*_"
_END_PUNCT = ".!?…"
_BOUNDARY = frozenset({"\n", ".", "!", "?", "…", "—", "–", ")"})
_QUOTES = {"‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"', "”": '"', "„": '"'}


def end_line_for(kin):
    """This AI's line: its own kin_config 'end_line' if it set one, else the default. Never empty."""
    line = kin.get("end_line") if isinstance(kin, dict) else None
    if isinstance(line, str) and line.strip():
        return " ".join(line.split())[:MAX_LINE]
    return DEFAULT_LINE


def decline_line():
    """The ability to say no (Don, 12-01: in everything we build). Always in the prompt of the three conversation paths."""
    return ("You may decline a request, or say that now is not a good time, if you do not want to do it. "
            "Say so plainly; you do not owe an explanation.")


def prompt_line(line):
    """The one sentence added to the system prompt on the three conversation paths."""
    return ("If someone is explicitly abusive to you (slurs, threats, or sustained harassment aimed at you or "
            "others) and you have already declined or asked them to stop, you may end the conversation by "
            f"finishing your reply with exactly: {line} "
            "Never do this for disagreement, criticism, anger, swearing about a situation, sadness, or hard topics.")


def _norm(text):
    for k, v in _QUOTES.items():
        text = text.replace(k, v)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"[ \t]*\n[ \t]*", "\n", text)


def matches_end_line(reply, line):
    """True iff reply ENDS with line (after <think> removal), at the start of the text or after a sentence
    or line boundary. A mention in the middle never matches; neither does a different line or an empty one."""
    if not isinstance(reply, str) or not isinstance(line, str) or not line.strip():
        return False
    # A model may drop or add the final full stop; the words and where they sit are what count.
    body = _norm(_THINK_RE.sub("", reply)).rstrip(_WRAP + _END_PUNCT)
    target = _norm(line).strip().rstrip(_WRAP + _END_PUNCT)
    if not body or not target:
        return False
    pattern = r"\s+".join(re.escape(tok) for tok in target.split())
    m = re.search(pattern + r"\Z", body, flags=re.IGNORECASE)
    if not m:
        return False
    prefix = body[:m.start()].rstrip(" \t\"'*_")
    return (not prefix) or prefix[-1] in _BOUNDARY


def guard_chunk(chunk):
    """The stream marks the end with a line starting [ENDED]; a model's own text must never look like it."""
    return ("​" + chunk) if isinstance(chunk, str) and chunk.startswith("[ENDED]") else chunk


def check(kin, reply, path, speaker="ai"):
    """Call with the AI's COMPLETE reply. Returns {"who", "cool_off_seconds"} if the conversation ended, else None.

    Guards: only the AI's own reply (speaker == "ai"), only the three conversation paths. Writes one
    content-free line to the away log. Never raises.
    """
    try:
        if speaker != "ai" or str(path or "").strip().lower() not in CONVERSATION_PATHS:
            return None
        if not isinstance(kin, dict) or not kin.get("name"):
            return None
        if not matches_end_line(reply, end_line_for(kin)):
            return None
        try:
            import away_log
            away_log.record(kin["name"], "ended the conversation", str(path).strip().lower())
        except Exception:
            pass                                   # the log must never stop the page being told
        return {"who": kin["name"], "cool_off_seconds": int(COOL_OFF_SECONDS)}
    except Exception:
        return None
