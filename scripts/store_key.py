#!/usr/bin/env python3
"""The key to the memory server. Every program that talks to it goes through here.

Why: the memory server listens on 127.0.0.1, which every account on a computer shares. The memory FILE is closed
to other accounts by folder permissions; the server, with no login, was not. On a family computer a second
account could read, add to and delete every memory with one request (proven 2026-12-30 with two real accounts).

How it works:
  - The memory server makes a key the first time it starts and keeps it in a file only this account can open:
    <data folder>/store.key. It then refuses every request that does not carry the key.
  - Programs on the same computer, run by the same account, read that file and send the key. Another account
    cannot read the file, so it cannot make a request the server accepts.
  - A program that is refused says so LOUDLY: an error in its log, and a note the app shows on its Memory page.
    It never reports "no memories" for a refusal.

A memory server on ANOTHER computer (vault_url in the settings): copy that computer's store.key file to this one
and say where it is with ECHO_STORE_KEY_FILE, or put it at <config folder>/store.key. There is no automatic way,
on purpose: a key that hands itself to whoever asks is not a key.

Windows: the file is made under the person's own profile folder, which Windows closes to other ordinary accounts
by default. That default is what protects it there. It has NOT been proven on a Windows machine with two
accounts; see the notes that ship with this change.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import time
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


def read_key() -> str:
    """The key, or "" when this program has none it can read."""
    for p in key_places():
        try:
            k = _good(p.read_text(encoding="ascii"))
        except (OSError, UnicodeError):
            continue
        if k:
            return k
    return ""


def make_key(folder: Path) -> str:
    """For the memory server: the key in `folder`, made if it is not there yet.

    The file is CREATED closed (mode 0600 given to the system call that creates it, and only if the name is free),
    never created open and closed afterwards: there is no moment at which another account could read it. A file
    that is already there but open to others, or is a link, is refused rather than trusted."""
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / NAME
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(p, flags, 0o600)
    except FileExistsError:
        if p.is_symlink():
            raise StoreRefused(f"{p} is a link. The key must be a plain file; remove the link and start again.")
        if hasattr(os, "getuid"):
            st = p.stat()
            if st.st_uid != os.getuid() or st.st_mode & 0o077:
                raise StoreRefused(f"{p} can be read by other accounts or belongs to another one. "
                                   f"Close it (chmod 600) or remove it so a new key is made, and start again.")
        k = _good(p.read_text(encoding="ascii"))
        if not k:
            raise StoreRefused(f"{p} does not hold a key. Remove it so a new one is made, and start again.")
        return k
    k = secrets.token_urlsafe(32)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(k + "\n")
    return k


def matches(sent: str | None, key: str) -> bool:
    return bool(sent) and bool(key) and hmac.compare_digest(sent.encode("utf-8", "replace"), key.encode())


def _is_store(url: str, store_url: str) -> bool:
    """The key goes only to the memory server's own address, never to another site that a setting points at."""
    try:
        a, b = urlparse(url), urlparse(store_url)
        return (a.scheme, a.hostname, a.port or 80) == (b.scheme, b.hostname, b.port or 80)
    except ValueError:
        return False


def headers(url: str | None = None, store_url: str | None = None) -> dict:
    """The header to send. With both addresses given, only when `url` IS the memory server."""
    if url is not None and store_url is not None and not _is_store(url, store_url):
        return {}
    k = read_key()
    return {HEADER: k} if k else {}


def note_refusal(url: str, who: str = "") -> None:
    """Say it loudly, and leave a note the app shows on its Memory page."""
    import sys
    who = who or os.path.basename(sys.argv[0] or "") or "a program"
    msg = (f"THE MEMORY SERVER REFUSED THIS PROGRAM ({who}): it did not accept our key at {url}. "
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


def clear_refusal() -> None:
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
    h = dict(kw.pop("headers", None) or {})
    h.update(headers())
    r = requests.request(method, url, headers=h, **kw)
    check(r.status_code, url, who)
    return r


def get(url: str, who: str = "", **kw):
    return _call("GET", url, who, kw)


def post(url: str, who: str = "", **kw):
    return _call("POST", url, who, kw)


def delete(url: str, who: str = "", **kw):
    return _call("DELETE", url, who, kw)
