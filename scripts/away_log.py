#!/usr/bin/env python3
"""While you were away: a plain list of what the AI did on its own.

Every place where Echo Bloom acts without being asked writes ONE line here: a file it read, a page it
fetched, a reflection it wrote, the nightly email it sent, a thought it shared with the other AIs.
The line says who, what and (for a file or a page) which one. It never holds what was read or written.
A person who only watches can open /away and see everything it did, without having to ask it.

Rules this file keeps:
  * record() NEVER raises and never blocks the caller: a broken log must not stop the AI or the app.
  * Nothing is written unless something acted, so with every Extra off the list stays empty.
  * Old lines go after RETENTION_DAYS. Nothing else is ever deleted.
  * Standard library only: wander, reflect, bedtime and the roundtable all import it.
"""
import os
import sqlite3
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

RETENTION_DAYS = 90
MAX_ROWS = 50_000          # safety net: a runaway loop cannot fill the disk
DETAIL_MAX = 300
_lock = threading.Lock()


def data_dir():
    d = os.environ.get("ECHO_BLOOM_DATA_DIR", "").strip()
    return Path(d) if d else Path.home() / ".local/share/echo_bloom"


def db_path():
    return data_dir() / "away_log.db"


def _connect(path=None):
    p = Path(path) if path else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p), timeout=5)
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE IF NOT EXISTS away (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '')""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_away_ts ON away(ts)")
    return con


def _now():
    return datetime.now()


def record(actor, action, detail="", path=None, now=None):
    """Write one line. Returns True if it was written. Never raises."""
    try:
        actor = str(actor or "").strip()[:80]
        action = str(action or "").strip()[:120]
        if not actor or not action:
            return False
        detail = " ".join(str(detail or "").split())[:DETAIL_MAX]
        ts = (now or _now()).strftime("%Y-%m-%d %H:%M:%S")
        with _lock:
            con = _connect(path)
            try:
                con.execute("INSERT INTO away(ts, actor, action, detail) VALUES (?,?,?,?)", (ts, actor, action, detail))
                _prune(con, now or _now())
                con.commit()
            finally:
                con.close()
        return True
    except Exception as e:
        try:
            print(f"[away_log] could not write: {e}", file=sys.stderr)
        except Exception:
            pass
        return False


def _prune(con, now):
    cutoff = (now - timedelta(days=RETENTION_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    con.execute("DELETE FROM away WHERE ts < ?", (cutoff,))
    con.execute("DELETE FROM away WHERE id <= (SELECT MAX(id) FROM away) - ?", (MAX_ROWS,))


def prune(path=None, now=None):
    """Drop lines older than the retention. Returns how many went."""
    con = _connect(path)
    try:
        before = con.execute("SELECT COUNT(*) FROM away").fetchone()[0]
        _prune(con, now or _now())
        con.commit()
        return before - con.execute("SELECT COUNT(*) FROM away").fetchone()[0]
    finally:
        con.close()


def recent(limit=50, offset=0, actor="", path=None):
    """Newest first. Missing database means an empty list, not an error."""
    p = Path(path) if path else db_path()
    if not p.exists():
        return []
    con = _connect(p)
    try:
        where, params = ("WHERE actor = ?", [actor]) if actor else ("", [])
        rows = con.execute(f"SELECT id, ts, actor, action, detail FROM away {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                           params + [max(1, min(int(limit), 500)), max(0, int(offset))]).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def count(actor="", path=None):
    p = Path(path) if path else db_path()
    if not p.exists():
        return 0
    con = _connect(p)
    try:
        if actor:
            return con.execute("SELECT COUNT(*) FROM away WHERE actor = ?", (actor,)).fetchone()[0]
        return con.execute("SELECT COUNT(*) FROM away").fetchone()[0]
    finally:
        con.close()


def actors(path=None):
    p = Path(path) if path else db_path()
    if not p.exists():
        return []
    con = _connect(p)
    try:
        return [r[0] for r in con.execute("SELECT DISTINCT actor FROM away ORDER BY actor")]
    finally:
        con.close()


def export_rows(path=None):
    """Everything, oldest first."""
    p = Path(path) if path else db_path()
    if not p.exists():
        return []
    con = _connect(p)
    try:
        return [dict(r) for r in con.execute("SELECT id, ts, actor, action, detail FROM away ORDER BY id ASC")]
    finally:
        con.close()
