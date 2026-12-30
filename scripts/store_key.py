#!/usr/bin/env python3
"""The key to the memory server. Every program that talks to it goes through here.

Why: the memory server listens on 127.0.0.1, which every account on a computer shares. The memory FILE is closed
to other accounts by folder permissions; the server, with no login, was not. On a family computer a second
account could read, add to and delete every memory with one request (proven 2026-12-30 with two real accounts).

How it works:
  - The memory server makes a key the first time it starts and keeps it in a file only this account can open:
    <data folder>/store.key. It then refuses every request that does not come from somebody who has it.
  - The key itself is NEVER sent. Before each request the program asks the server's "/" with a random word. The
    server answers with a word of its own, new every time it starts, and proof (an HMAC over both) that it has the
    key. Only then does the program send its own proof. So another account that sits on the port while the memory
    server is down gets no key, no proof that works later, and no memories to read.
  - A program that is refused says so LOUDLY: an error in its log, and a note the app shows on its Memory page.
    It never reports "no memories" for a refusal.

A memory server on ANOTHER computer (vault_url in the settings): copy that computer's store.key file to this one
and say where it is with ECHO_STORE_KEY_FILE, or put it at <config folder>/store.key. There is no automatic way,
on purpose: a key that hands itself to whoever asks is not a key. The memories themselves still cross your network
unencrypted, as before. A server there that is older than this change has no key and is used as it was.

Windows: the file is made under the person's own profile folder, which Windows closes to other ordinary accounts
by default. That default is what protects it there. It has NOT been proven on a Windows machine with two
accounts; see the notes that ship with this change.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

log = logging.getLogger("echo_bloom.store_key")

HEADER = "X-Echo-Store-Key"
NAME = "store.key"
REFUSED_NOTE = "store_refused.json"


class StoreRefused(Exception):
    """The memory server would not answer because this program did not have its key."""


def data_dir() -> Path:
    d = os.environ.get("ECHO_BLOOM_DATA_DIR", "").strip()
    return Path(d) if d else Path.home() / ".local/share/echo_bloom"


def _config_dir() -> Path:
    return Path.home() / ".config" / "kin_app"


def key_places() -> list[Path]:
    """Where a program looks for the key, first found wins."""
    out = []
    env = os.environ.get("ECHO_STORE_KEY_FILE", "").strip()
    if env:
        out.append(Path(env))
    out += [data_dir() / NAME, Path.home() / ".local/share/echo_bloom" / NAME, _config_dir() / NAME]
    seen, uniq = set(), []
    for p in out:
        if str(p) not in seen:
            seen.add(str(p)); uniq.append(p)
    return uniq


def _good(text: str) -> str:
    k = text.strip()
    return k if 32 <= len(k) <= 200 and all(c.isalnum() or c in "-_" for c in k) else ""


def read_keys() -> list[str]:
    """Every key this program can read. The server's own proof says which one is right."""
    out = []
    for p in key_places():
        try:
            k = _good(p.read_text(encoding="ascii"))
        except (OSError, UnicodeError):
            continue
        if k and k not in out:
            out.append(k)
    return out


def _new_file(folder: Path, k: str) -> bool:
    """Put a complete key in place in one step, or not at all: a crash half way never leaves an empty key behind.
    The file is CREATED closed (0600 given to the call that creates it); there is no moment at which it is open."""
    p, tmp = folder / NAME, folder / f".{NAME}.{os.getpid()}.{secrets.token_hex(4)}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(k + "\n"); f.flush(); os.fsync(f.fileno())
        try:
            if os.name == "nt":
                os.rename(tmp, p)              # on Windows this fails if the name is taken
            else:
                os.link(tmp, p)                # so does this, everywhere else
            return True
        except FileExistsError:
            return False
        except OSError:                        # a disk that knows no hard links (exFAT, some network drives)
            if p.exists() or p.is_symlink():
                return False
            os.rename(tmp, p)
            return True
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def make_key(folder: Path) -> str:
    """For the memory server: the key in `folder`, made if it is not there yet.

    A link, or a file that belongs to another account, is refused. Our own file that others could read (a restored
    backup), or that holds no key, is replaced: whoever may have read the old key has nothing."""
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / NAME
    for _ in range(5):
        if p.is_symlink():
            raise StoreRefused(f"{p} is a link. The key must be a plain file; remove the link and start again.")
        try:
            st = p.stat()
        except FileNotFoundError:
            k = secrets.token_urlsafe(32)
            if _new_file(folder, k):
                return k
            continue                           # another server made one at the same moment: use that
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            raise StoreRefused(f"{p} belongs to another account. Remove it and start again.")
        try:
            k = _good(p.read_text(encoding="ascii"))
        except UnicodeError:
            k = ""
        if k and not (hasattr(os, "getuid") and st.st_mode & 0o077):
            return k
        log.warning("%s %s; making a new one", p, "could be read by other accounts" if k else "held no key")
        p.unlink(missing_ok=True)
    raise StoreRefused(f"could not make {p}")


def _mac(key: str, *words: str) -> str:
    return hmac.new(key.encode(), "|".join(words).encode("utf-8", "replace"), hashlib.sha256).hexdigest()


def server_proof(key: str, start: str, word: str) -> str:
    return _mac(key, "server", start, word)


def client_proof(key: str, start: str) -> str:
    return _mac(key, "client", start)


def matches(sent: str | None, key: str, start: str) -> bool:
    return bool(sent) and hmac.compare_digest(sent.encode("utf-8", "replace"), client_proof(key, start).encode())


def exact(url: str) -> str:
    """The memory server listens on 127.0.0.1. "localhost" can also mean ::1, and another account could listen there and
    pass our words on to the real one. So a program on this computer always goes to the address itself."""
    u = urlparse(url)
    if (u.hostname or "").lower() not in ("localhost", "::1"):
        return url
    return u._replace(netloc="127.0.0.1" + (f":{u.port}" if u.port else "")).geturl()


def _base(url: str) -> str:
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}"


_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open       # never by way of a proxy


def headers(url: str, who: str = "") -> dict:
    """What to send with a request to the memory server at `url`. {} when nothing answers there (the request itself
    will say so) or when it is an older server that has no key. Raises StoreRefused when what answers can't prove it is ours."""
    base, word = _base(exact(url)), secrets.token_hex(16)
    try:
        with _open(f"{base}/?word={word}", timeout=3) as r:
            hello = json.loads(r.read(4096))
    except (OSError, ValueError):
        return {}
    hello = hello if isinstance(hello, dict) else {}
    start, proof, keys = str(hello.get("start") or ""), str(hello.get("proof") or ""), read_keys()
    for k in keys:
        if start and hmac.compare_digest(proof.encode("utf-8", "replace"), server_proof(k, start, word).encode()):
            _clear_refusal(who)
            return {HEADER: client_proof(k, start)}
    if not start and not (keys and _here(base)):
        return {}
    note_refusal(base, who)
    raise StoreRefused("What answers at the memory server's address does not have this program's key. See the log.")


def _here(base: str) -> bool:
    h = (urlparse(base).hostname or "").lower()
    return h in ("localhost", "::1") or h.startswith("127.")


def _who(who: str = "") -> str:
    import sys
    return who or os.path.basename(sys.argv[0] or "") or "a program"


def note_refusal(url: str, who: str = "") -> None:
    """Say it loudly, and leave a note the app shows on its Memory page."""
    who = _who(who)
    msg = (f"THE MEMORY SERVER AND THIS PROGRAM ({who}) DO NOT HAVE THE SAME KEY, at {url}. "
           f"Nothing was read or saved. Looked for the key in: {', '.join(str(p) for p in key_places())}. "
           f"If the app was just updated, restart it so every part runs the new version.")
    log.error(msg)
    print(msg, flush=True)
    try:
        d = data_dir(); d.mkdir(parents=True, exist_ok=True)
        tmp = d / (REFUSED_NOTE + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"when": time.strftime("%Y-%m-%d %H:%M:%S"), "who": who, "url": url}), encoding="utf-8")
        os.replace(tmp, d / REFUSED_NOTE)
    except OSError:
        pass


def last_refusal(max_age: float = 24 * 3600) -> dict | None:
    """For the app's Memory page: a refusal in the last day, if any program had one."""
    p = data_dir() / REFUSED_NOTE
    try:
        if time.time() - p.stat().st_mtime > max_age:
            return None
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _clear_refusal(who: str) -> None:
    """The program that was refused gets through again. One program's success never hides another's refusal."""
    n = last_refusal(max_age=float("inf"))
    if n and n.get("who") == _who(who):
        try:
            (data_dir() / REFUSED_NOTE).unlink()
        except OSError:
            pass


def check(status: int, url: str, who: str = "") -> None:
    """Call with every answer from the memory server. A refusal is never mistaken for an empty answer."""
    if status == 401:
        note_refusal(url, who)
        raise StoreRefused("The memory server refused this program: it does not have the key. See the log.")


# ── For programs that use `requests` ──────────────────────────────────────────────────────────────────────────
def _call(method: str, url: str, who: str, kw: dict):
    import requests
    url = exact(url)
    h = dict(kw.pop("headers", None) or {})
    h.update(headers(url, who))
    r = requests.request(method, url, headers=h, **kw)
    check(r.status_code, url, who)
    return r


def get(url: str, who: str = "", **kw):
    return _call("GET", url, who, kw)


def post(url: str, who: str = "", **kw):
    return _call("POST", url, who, kw)


def delete(url: str, who: str = "", **kw):
    return _call("DELETE", url, who, kw)
