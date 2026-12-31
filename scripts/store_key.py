#!/usr/bin/env python3
"""The key to the memory server. Every program that talks to it goes through here.

Why: the memory server listens on 127.0.0.1, which every account on a computer shares. The memory FILE is closed
to other accounts by folder permissions; the server, with no login, was not. On a family computer a second
account could read, add to and delete every memory with one request (proven 2026-12-30 with two real accounts).

How it works:
  - The memory server makes a key the first time it starts and keeps it in a file only this account can open:
    <data folder>/store.key. It then refuses every request that does not come from somebody who has it.
  - The key itself is NEVER sent. Before each request the program asks the server's "/" with a random word. The
    server answers with a word of its own, new every time it starts, the address it was reached at, and proof (an HMAC over them) that it has
    the key. Without that proof nothing is sent at all. Only then does the program send its own proof. So another account that sits on the port while the memory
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

import errno
import hashlib
import hmac
import http.client
import ipaddress
import json
import logging
import os
import secrets
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

log = logging.getLogger("echo_bloom.store_key")

HEADER = "X-Echo-Store-Key"
NAME = "store.key"
REFUSED_NOTE = "store_refused.json"


class StoreRefused(Exception):
    """The memory server would not answer because this program did not have its key."""


class StoreDown(ConnectionError):
    """Nothing answers at the memory server's address. Raised before anything is sent."""


def data_dir() -> Path:
    d = os.environ.get("ECHO_BLOOM_DATA_DIR", "").strip()
    return Path(d) if d else Path.home() / ".local/share/echo_bloom"


def _config_dir() -> Path:
    return Path.home() / ".config" / "kin_app"


def key_places(here: bool = True) -> list[Path]:
    """Where a program looks for the key: this computer's own, or the copy the person made of another computer's."""
    out = []
    env = os.environ.get("ECHO_STORE_KEY_FILE", "").strip()
    if env:
        out.append(Path(env))
    out += [data_dir() / NAME, Path.home() / ".local/share/echo_bloom" / NAME] if here else [_config_dir() / NAME]
    seen, uniq = set(), []
    for p in out:
        if str(p) not in seen:
            seen.add(str(p)); uniq.append(p)
    return uniq


def _good(text: str) -> str:
    k = text.strip()
    return k if 32 <= len(k) <= 200 and all(c.isalnum() or c in "-_" for c in k) else ""


def read_keys(here: bool = True) -> list[str]:
    """Every key this program can read. The server's own proof says which one is right."""
    out = []
    for p in key_places(here):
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


def server_proof(key: str, start: str, at: str, word: str) -> str:
    return _mac(key, "server", start, at, word)


def client_proof(key: str, start: str) -> str:
    return _mac(key, "client", start)


def matches(sent: str | None, key: str, start: str) -> bool:
    return bool(sent) and hmac.compare_digest(sent.encode("utf-8", "replace"), client_proof(key, start).encode())


def _addresses(host: str) -> list:
    """Every address a host name or number stands for, as ipaddress objects; ::ffff:127.0.0.1 is 127.0.0.1."""
    out = []
    for *_, sa in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(sa[0].split("%")[0])
        out.append(getattr(ip, "ipv4_mapped", None) or ip)
    return out


def _is_ours(ip) -> bool:
    """Is this address on this computer? Asked of the computer, by taking it for a moment, never judged by its spelling."""
    if ip.is_loopback or ip.is_unspecified:
        return True
    try:
        with socket.socket(socket.AF_INET6 if ip.version == 6 else socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind((str(ip), 0))
        return True
    except OSError as e:
        # Only a plain "that address is not mine" makes it another computer. Any other trouble counts as here: stay closed.
        return e.errno not in (errno.EADDRNOTAVAIL, getattr(errno, "WSAEADDRNOTAVAIL", errno.EADDRNOTAVAIL))


_seen: dict = {}


def _where(host: str) -> tuple:
    """(is it this computer, the one address to use for it or ""). Remembered for half a minute."""
    host = (host or "").lower()
    if host in ("localhost", "127.0.0.1"):
        return True, "127.0.0.1"
    t, got = _seen.get(host, (0.0, None))
    if got and time.monotonic() - t < 30:
        return got
    try:
        ips = _addresses(host)
    except (OSError, ValueError, UnicodeError):
        return True, ""                        # a name that stands for nothing: closed, and the connection will say it is down
    ours = [ip for ip in ips if _is_ours(ip)]
    if not ours:
        got = (False, "")
    elif len(ips) == 1 and not (ours[0].is_loopback or ours[0].is_unspecified):
        got = (True, str(ours[0]))             # one address of this computer on the network: a server may listen there only
    else:
        got = (True, "127.0.0.1")
    _seen[host] = (time.monotonic(), got)
    return got


def exact(url: str) -> str:
    """The same address, with a number instead of any name for this computer. A name can stand for several addresses
    ("localhost" is also ::1), and another account could listen on the one our server does not use and pass our words on."""
    u = urlparse(url)
    here, ip = _where(u.hostname or "")
    if not here or not ip:
        return url
    return u._replace(netloc=(f"[{ip}]" if ":" in ip else ip) + (f":{u.port}" if u.port else "")).geturl()


def _base(url: str) -> str:
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}"


_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open       # never by way of a proxy


def headers(url: str, who: str = "") -> dict:
    """What to send with a request to the memory server at `url`.

    Nothing may be sent to it before this returns. It returns only when the server has PROVED it has our key. Anything
    else raises: StoreDown when nothing answers, StoreRefused when something does and can't prove it (a wrong proof, an
    error page, no JSON at all: the first form shrugged at those and the memory went out anyway; Sonnet, 2026-12-30).
    The one exception is a memory server on ANOTHER computer for which the person has given us no key: used as before."""
    base, word = _base(exact(url)), secrets.token_hex(16)
    here = _here(base)
    hello, down = {}, None
    try:
        with _open(f"{base}/?word={word}", timeout=3) as r:
            hello = json.loads(r.read(4096))
    except urllib.error.HTTPError:
        pass                                   # something answers, and not as our server would
    except OSError as e:
        down = e
    except (ValueError, http.client.HTTPException):
        pass
    keys = read_keys(here)                     # after its answer: on its very first start the server makes the key just before it answers
    hello = hello if isinstance(hello, dict) else {}
    start, proof, at = str(hello.get("start") or ""), str(hello.get("proof") or ""), str(hello.get("at") or "")
    if start and (not here or at == f"{urlparse(base).hostname}:{urlparse(base).port or 80}"):       # the server names the address it was reached at, so one of ours elsewhere vouches for itself only
        for k in keys:
            if hmac.compare_digest(proof.encode("utf-8", "replace"), server_proof(k, start, at, word).encode()):
                _clear_refusal(who)
                return {HEADER: client_proof(k, start)}
    if not here and not keys and not start:
        return {}
    if down is not None:
        raise StoreDown(f"nothing answers at {base}: {down}")
    note_refusal(base, who)
    raise StoreRefused("What answers at the memory server's address can't prove it has this program's key. Nothing was sent. See the log.")


def _here(base: str) -> bool:
    return _where(urlparse(base).hostname or "")[0]


def _who(who: str = "") -> str:
    import sys
    return who or os.path.basename(sys.argv[0] or "") or "a program"


def note_refusal(url: str, who: str = "") -> None:
    """Say it loudly, and leave a note the app shows on its Memory page."""
    who = _who(who)
    msg = (f"THE MEMORY SERVER AND THIS PROGRAM ({who}) DO NOT HAVE THE SAME KEY, at {url}. "
           f"Nothing was read or saved. Looked for the key in: {', '.join(str(p) for p in key_places(_here(_base(url))))}. "
           f"If the app was just updated, restart it so every part runs the new version.")
    log.error(msg)
    print(msg, flush=True)
    _write_note(who, url)


_LAST_KEYLESS = [0.0]


def note_keyless(what: str) -> None:
    """For the memory server: somebody asked without a proof. Most likely a part of the app still running an older
    version, whose memory is now not saved anywhere it can say so. At most once a minute."""
    if time.time() - _LAST_KEYLESS[0] < 60:
        return
    _LAST_KEYLESS[0] = time.time()
    log.error("refused a request without the key: %s", what)
    n = last_refusal()
    if not n or n.get("who") == KEYLESS:
        _write_note(KEYLESS, what)


KEYLESS = "A program that does not have the key"


def _write_note(who: str, url: str) -> None:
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


def shown_refusal() -> dict | None:
    n = last_refusal()
    return dict(n, keyless=n.get("who") == KEYLESS) if isinstance(n, dict) else None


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
