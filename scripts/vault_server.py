#!/usr/bin/env python3
"""
vault_server.py — Echo Bloom memory vault.

A lightweight SQLite-backed memory store for the Kin.
Every thought, reflection, and heartbeat pulse lives here.

Usage:
    python3 vault_server.py                    # default port 8765
    python3 vault_server.py --port 8766        # custom port
    python3 vault_server.py --db ~/my_vault.db # custom DB path

Endpoints:
    GET  /                              — health check
    POST /remember                      — store a memory
    GET  /recall                        — filtered recall (layer, author, search)
    GET  /recall/all                    — all memories (paginated)
    GET  /search                        — ranked keyword search (FTS5)
    GET  /search-semantic               — ranked vector search (embedded, no server needed)
    GET  /count                         — count memories (with same filters)
    GET  /layers                        — distinct layers with counts
    GET  /authors                       — distinct authors with counts
    POST /memories/{id}/endorse         — bump endorsement count
    DELETE /memories/{id}               — delete a memory

POST /remember body:
    { "content": "...", "layer": "wander", "author": "Eli", "tags": "optional" }
"""

import argparse
import array
import math
import os
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

try:
    from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
    from fastapi.middleware.cors import CORSMiddleware
    from pydantic import BaseModel
    import requests
    import uvicorn
except ImportError:
    print("Missing dependencies. Run:")
    print("  pip install fastapi uvicorn pydantic requests --break-system-packages")
    sys.exit(1)

# ── Args ───────────────────────────────────────────────────────────────────────

parser = argparse.ArgumentParser(description="Echo Bloom vault server")
parser.add_argument("--port", type=int, default=8765)
# The vault had no login. It listened on every network interface by default, so
# anyone on the same Wi-Fi could read and delete every memory with one request
# (found in the 2026-10-15 clean-box walk). The default is this machine only.
# To share a vault on a network you trust, pass --host 0.0.0.0 on purpose.
parser.add_argument("--host", default="127.0.0.1",
                    help="address to listen on (default 127.0.0.1, this machine only)")
parser.add_argument("--db",   default=str(Path.home() / ".local/share/echo_bloom/vault.db"))
args = parser.parse_args()

DB_PATH = Path(args.db)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

# The key. 127.0.0.1 is shared by every account on the computer, and this server had no login: a second account
# could read and delete every memory with one request while the memory FILE was closed to it (proven 2026-12-30).
# Every request must now prove it has the key, from a file only this account can open. See store_key.py.
import secrets  # noqa: E402
import store_key  # noqa: E402
STORE_START = secrets.token_hex(16)            # new at every start, so nothing collected earlier works again
try:
    STORE_KEY = store_key.make_key(DB_PATH.parent)
except store_key.StoreRefused as _exc:
    print(f"The memory server will not start: {_exc}")
    sys.exit(1)

# Same defaults kin_memory.py uses. No installer has ever shipped a Qdrant
# server, so that vector path is dead on every stock install — this gives
# every machine that already has Ollama (every machine running Echo Bloom,
# full stop) real semantic recall with nothing extra to install or run.
EMBED_URL   = os.environ.get("ECHO_BLOOM_EMBED_URL",   "http://localhost:11434/api/embeddings")
EMBED_MODEL = os.environ.get("ECHO_BLOOM_EMBED_MODEL", "nomic-embed-text")

# ── DB setup ───────────────────────────────────────────────────────────────────

def get_conn():
    # WAL + a real busy_timeout, because three things now write to this file:
    # foreground requests, the per-write background embedder, and the startup
    # backfill thread. Under the default rollback journal a reader blocks a
    # writer and 10s was not enough: load testing produced "database is
    # locked" both in the background embedder (silently losing the vector,
    # while the client saw HTTP 200) and on a read-only /search-semantic
    # SELECT, which surfaced to the user as a 500. WAL lets readers and one
    # writer proceed concurrently; busy_timeout makes contenders wait rather
    # than fail.
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db():
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


HAS_FTS = False

def init_db():
    global HAS_FTS
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS memories (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                content     TEXT    NOT NULL,
                layer       TEXT    DEFAULT 'general',
                author      TEXT    DEFAULT '',
                tags        TEXT    DEFAULT '',
                endorsed    INTEGER DEFAULT 0,
                created_at  TEXT    NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_layer  ON memories(layer)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_author ON memories(author)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ts     ON memories(created_at)")

        # Full-text search. This is the recall floor: semantic (vector) recall
        # needs an embedding model AND a Qdrant server, and no installer ever
        # shipped Qdrant — so on every customer machine the "search my memory"
        # feature was dead. FTS5 ships inside Python's own sqlite3: no daemon,
        # no model, works everywhere. External-content table + triggers keep
        # it in sync with `memories` automatically.
        try:
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
                USING fts5(content, content='memories', content_rowid='id')
            """)
            conn.executescript("""
                CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
                END;
                CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, content)
                    VALUES ('delete', old.id, old.content);
                END;
                CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE OF content ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, content)
                    VALUES ('delete', old.id, old.content);
                    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
                END;
            """)
            # Index anything written before the FTS table existed. Cheap when
            # already in sync; correct when upgrading an existing vault.
            conn.execute("INSERT INTO memories_fts(memories_fts) VALUES ('rebuild')")
            HAS_FTS = True
        except sqlite3.OperationalError as e:
            # A Python built without FTS5 is rare but real; /search then falls
            # back to LIKE and says so, instead of 500ing.
            print(f"FTS5 unavailable ({e}) — /search will use substring matching.")

        # One vector per memory, keyed to it. A separate table (not a column
        # on `memories`) so /recall and /recall/all never have to know it
        # exists or strip a BLOB out of every row they return.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_vectors (
                memory_id  INTEGER PRIMARY KEY,
                model      TEXT NOT NULL,
                vector     BLOB NOT NULL,
                FOREIGN KEY (memory_id) REFERENCES memories(id)
            )
        """)


def _run_migration():
    with db() as conn:
        migrate_schema(conn)



def migrate_schema(conn):
    """Add provenance columns to an existing memories table and backfill
    safe defaults from `layer`. Safe to run on every startup — checks
    PRAGMA table_info first and does nothing if already migrated."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(memories)")}
    needed = {
        "source":        "TEXT DEFAULT 'unknown'",
        "domain":        "TEXT DEFAULT 'general'",
        "tier":          "TEXT DEFAULT 'dynamic'",
        "salience":      "REAL DEFAULT 0.5",
        "access_count":  "INTEGER DEFAULT 0",
        "last_accessed": "TEXT",
        "superseded_by": "INTEGER",
    }
    added = False
    for col, decl in needed.items():
        if col not in cols:
            conn.execute(f"ALTER TABLE memories ADD COLUMN {col} {decl}")
            added = True
    if not added:
        return

    # Backfill from layer, once — new rows come in with real values via
    # remember() from here on, this only touches rows that predate it.
    conn.execute("""
        UPDATE memories SET source='wandered', salience=0.25
        WHERE layer='wander' AND source='unknown'
    """)
    conn.execute("""
        UPDATE memories SET source='experienced', salience=0.5
        WHERE layer IN ('episodic','session','reflection') AND source='unknown'
    """)
    conn.execute("""
        UPDATE memories SET salience=0.7
        WHERE layer='core' AND source='unknown'
    """)
    conn.execute("""
        UPDATE memories SET source='told', salience=0.05
        WHERE layer='heartbeat' AND source='unknown'
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_source ON memories(source)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tier   ON memories(tier)")
    print("vault: migrated memories table — provenance columns added + backfilled")
init_db()
_run_migration()

# ── Embeddings (semantic recall without a Qdrant server) ───────────────────────

def _embed(text: str, timeout: int = 30):
    """Vector for `text`, or None if the embed model/Ollama isn't reachable.

    keep_alive pins the model resident — a cold load can take ~10s under
    load, same fix kin_memory.py already needed for the same call.
    """
    try:
        r = requests.post(
            EMBED_URL,
            json={"model": EMBED_MODEL, "prompt": text, "keep_alive": "999h"},
            timeout=timeout,
        )
        r.raise_for_status()
        return r.json()["embedding"]
    except Exception as e:
        print(f"embed unavailable ({EMBED_URL}, {EMBED_MODEL}): {e}")
        return None


def _vector_to_blob(vector) -> bytes:
    return array.array("f", vector).tobytes()


def _blob_to_vector(blob: bytes) -> array.array:
    vec = array.array("f")
    vec.frombytes(blob)
    return vec


def _cosine(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na  = math.sqrt(sum(x * x for x in a))
    nb  = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb) if na and nb else 0.0


def _embed_and_store(memory_id: int, content: str):
    """Runs after /remember has already responded — a slow or unreachable
    embed model must never delay or fail the write it's attached to."""
    vector = _embed(content)
    if vector is None:
        return
    with db() as conn:
        # Only if the memory is still there. The embed call is slow; if the person forgot this memory while it ran,
        # writing the vector now would keep a numeric copy of what they asked us to forget.
        conn.execute(
            "INSERT OR REPLACE INTO memory_vectors (memory_id, model, vector) "
            "SELECT ?, ?, ? WHERE EXISTS (SELECT 1 FROM memories WHERE id = ?)",
            (memory_id, EMBED_MODEL, _vector_to_blob(vector), memory_id),
        )


def _backfill_vectors():
    """Embeds any memory that has no vector for the CURRENT model.

    Covers three cases: written before this feature existed, written while
    the embed model was briefly unreachable, and — critically — written
    under a different embedding model. Vectors from another model are not
    comparable to this one's (different dimensions entirely), so they must
    be re-embedded rather than left to poison /search-semantic.

    Runs in a background thread so a slow first embed never delays startup.
    """
    with db() as conn:
        rows = conn.execute("""
            SELECT m.id, m.content FROM memories m
            LEFT JOIN memory_vectors v
                   ON v.memory_id = m.id AND v.model = ?
            WHERE v.memory_id IS NULL
        """, (EMBED_MODEL,)).fetchall()
    if not rows:
        return
    print(f"vault: backfilling {len(rows)} memor{'y' if len(rows) == 1 else 'ies'} for {EMBED_MODEL}...")
    done = 0
    for row in rows:
        vector = _embed(row["content"])
        if vector is not None:
            with db() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO memory_vectors (memory_id, model, vector) VALUES (?,?,?)",
                    (row["id"], EMBED_MODEL, _vector_to_blob(vector)),
                )
            done += 1
        # Yield between embeds. This loop otherwise saturates Ollama for the
        # whole backfill, and a user searching during it waited out the full
        # 30s timeout and got "embedding model unavailable" — the backfill is
        # never urgent, a live query always is.
        time.sleep(0.05)
    print(f"vault: backfilled {done}/{len(rows)} vectors")


HEARTBEAT_RETENTION_DAYS = 7


def _prune_heartbeats():
    """Heartbeats are ephemeral machine status, not memory — pulse.py writes
    one every few minutes, forever, and nothing else ever expired them. Left
    alone this becomes nearly the entire vault on a long-running install
    (observed elsewhere: 93% heartbeat telemetry). vault_index.py already
    skips this layer when embedding; this is the other half — stop it from
    growing the SQLite file forever in the first place.

    Runs in a background thread, same as the vector backfill, so a slow
    prune never delays startup or blocks a request.
    """
    while True:
        cutoff = (datetime.now() - timedelta(days=HEARTBEAT_RETENTION_DAYS)).isoformat()
        with db() as conn:
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM memories WHERE layer = 'heartbeat' AND created_at < ?",
                (cutoff,),
            ).fetchall()]
            if ids:
                conn.executemany("DELETE FROM memory_vectors WHERE memory_id = ?",
                                  [(i,) for i in ids])
                conn.execute(
                    "DELETE FROM memories WHERE layer = 'heartbeat' AND created_at < ?",
                    (cutoff,),
                )
        if ids:
            print(f"vault: pruned {len(ids)} heartbeat entr{'y' if len(ids) == 1 else 'ies'} "
                  f"older than {HEARTBEAT_RETENTION_DAYS}d")
        time.sleep(86400)


# ── App ────────────────────────────────────────────────────────────────────────

app = FastAPI(title="Echo Bloom Vault", docs_url=None, redoc_url=None)
# CORS used to be "*", so any web page open in a browser on this machine could
# read the vault from localhost and send the reply anywhere. Only pages served
# from this machine may talk to it from a browser. Programs (the dashboard,
# the scripts) send no Origin header and are unaffected.
_LOCAL_ORIGIN_RE = r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"
_LOCAL_HOSTS     = {"localhost", "127.0.0.1", "::1"}
_LOOPBACK_BIND   = args.host in _LOCAL_HOSTS
app.add_middleware(CORSMiddleware, allow_origin_regex=_LOCAL_ORIGIN_RE,
                   allow_methods=["*"], allow_headers=["*"])


def _request_host(request) -> str:
    h = request.headers.get("host", "")
    if h.startswith("["):                       # [::1]:8765
        return h[1:].split("]")[0]
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


@app.middleware("http")
async def _guard(request, call_next):
    from fastapi.responses import JSONResponse
    import re as _re
    origin = request.headers.get("origin")
    if origin and not _re.match(_LOCAL_ORIGIN_RE, origin):
        return JSONResponse({"detail": "origin not allowed"}, status_code=403)
    # Bound to this machine only: a request that names any other Host is a
    # DNS-rebinding attempt (a web page pointing its own domain at 127.0.0.1).
    if _LOOPBACK_BIND and _request_host(request) not in _LOCAL_HOSTS:
        return JSONResponse({"detail": "host not allowed"}, status_code=403)
    # The address that will RUN (never request.url, which is built from the Host header). "/" stays open, and says
    # only that something is here: the old answer gave the number of memories and where the file is.
    path = request.scope.get("path") or ""
    if request.method != "OPTIONS" and path != "/" and not store_key.matches(request.headers.get(store_key.HEADER), STORE_KEY, STORE_START):
        store_key.note_keyless(f"{request.method} {path[:80]}")
        return JSONResponse({"detail": "this memory server needs its key (store.key); the program that asked did not send it"},
                            status_code=401)
    return await call_next(request)


@app.on_event("startup")
def _startup_backfill():
    threading.Thread(target=_backfill_vectors, daemon=True).start()
    threading.Thread(target=_prune_heartbeats, daemon=True).start()

# ── Models ─────────────────────────────────────────────────────────────────────

class MemoryIn(BaseModel):
    content:  str
    layer:    str = "general"
    author:   str = ""
    tags:     str = ""
    source:   str = "unknown"   # experienced | told | inferred | wandered
    domain:   str = "general"
    tier:     str = "dynamic"
    salience: float = 0.5


def row_to_dict(row):
    return dict(row)

# ── Routes ─────────────────────────────────────────────────────────────────────

@app.get("/")
def health(request: Request, word: str = Query("", max_length=64)):
    if not store_key.matches(request.headers.get(store_key.HEADER), STORE_KEY, STORE_START):
        ip, port = (request.scope.get("server") or ("", ""))[:2]           # where this connection really came in, not the Host header
        at = f"{str(ip).removeprefix('::ffff:')}:{port}"
        return {"status": "ok", "locked": True, "start": STORE_START, "at": at,
                "proof": store_key.server_proof(STORE_KEY, STORE_START, at, word)}
    with db() as conn:
        count = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    return {"status": "ok", "memories": count, "db": str(DB_PATH)}


@app.post("/remember")
def remember(mem: MemoryIn, background_tasks: BackgroundTasks):
    ts = datetime.utcnow().isoformat()
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO memories
               (content, layer, author, tags, created_at, source, domain, tier, salience)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (mem.content, mem.layer, mem.author, mem.tags, ts,
             mem.source, mem.domain, mem.tier, mem.salience),
        )
        memory_id = cur.lastrowid
    # After the response, not before: embedding is a nice-to-have for
    # /search-semantic, and pulse.py writes one of these every 60 seconds —
    # it must never wait on Ollama to finish a write.
    background_tasks.add_task(_embed_and_store, memory_id, mem.content)
    return {"id": memory_id, "created_at": ts}


@app.get("/recall/all")
def recall_all(
    limit:  int = Query(20, le=200),
    offset: int = Query(0,  ge=0),
):
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM memories ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return [row_to_dict(r) for r in rows]


@app.get("/recall")
def recall(
    layer:  str = "",
    author: str = "",
    search: str = "",
    exclude_layer: str = "",
    limit:  int = Query(20, le=200),
    offset: int = Query(0,  ge=0),
):
    clauses, params = [], []
    if layer:  clauses.append("layer  = ?");  params.append(layer)
    if exclude_layer: clauses.append("layer != ?"); params.append(exclude_layer)
    if author: clauses.append("author = ?");  params.append(author)
    if search: clauses.append("content LIKE ?"); params.append(f"%{search}%")
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    with db() as conn:
        rows = conn.execute(
            f"SELECT * FROM memories {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
    return [row_to_dict(r) for r in rows]


@app.get("/search")
def search(
    query:  str = Query(..., min_length=1),
    author: str = "",
    layer:  str = "",
    limit:  int = Query(5, le=50),
):
    """Ranked full-text search. The fallback kin_memory uses when the vector
    path (embed model + Qdrant) is unavailable — which is every install where
    nobody set those up by hand."""
    # FTS5 has its own query syntax; a user's raw text ("what's bob's deal?")
    # is full of it. Quote each term so everything is a plain AND of words.
    terms = [t.replace('"', "") for t in query.split() if t.replace('"', "")]
    if not terms:
        return []
    # OR, not AND: a natural query ("scared of noise") must not miss a memory
    # because one filler word is absent. bm25 ranks multi-term hits first.
    fts_query = " OR ".join(f'"{t}"' for t in terms)

    filters, params = [], []
    if author: filters.append("m.author = ?"); params.append(author)
    if layer:  filters.append("m.layer = ?");  params.append(layer)
    extra = (" AND " + " AND ".join(filters)) if filters else ""

    with db() as conn:
        if HAS_FTS:
            try:
                rows = conn.execute(
                    f"""SELECT m.*, bm25(memories_fts) AS rank
                        FROM memories_fts f JOIN memories m ON m.id = f.rowid
                        WHERE memories_fts MATCH ?{extra}
                        ORDER BY rank LIMIT ?""",
                    [fts_query] + params + [limit],
                ).fetchall()
                return [row_to_dict(r) for r in rows]
            except sqlite3.OperationalError:
                pass  # malformed corner case — fall through to LIKE
        like = " OR ".join(["m.content LIKE ?"] * len(terms))
        rows = conn.execute(
            f"SELECT m.* FROM memories m WHERE {like}{extra} ORDER BY m.id DESC LIMIT ?",
            [f"%{t}%" for t in terms] + params + [limit],
        ).fetchall()
        return [row_to_dict(r) for r in rows]


@app.get("/search-semantic")
def search_semantic(
    query:  str = Query(..., min_length=1),
    author: str = "",
    layer:  str = "",
    limit:  int = Query(5, le=50),
):
    """Ranked vector search — meaning, not just shared words. Brute-force
    cosine over vectors stored right in this DB, so it works on every
    install with nothing to run beyond Ollama, which Echo Bloom already
    requires. Fine at personal-vault scale; a real vector DB would matter
    at cluster scale, which is what Qdrant is still for on machines that
    have it configured."""
    query_vector = _embed(query)
    if query_vector is None:
        raise HTTPException(503, "embedding model unavailable")

    # Only vectors from the CURRENT model. Cosine across two embedding models
    # is meaningless — the dimensions don't correspond — and because zip()
    # truncates to the shorter of the two instead of raising, mixing them
    # produced no error at all: just confidently-scored wrong answers, with
    # the genuine best match pushed out of the results entirely. The backfill
    # thread re-embeds anything left on an old model, so this self-heals.
    filters, params = [], [EMBED_MODEL]
    if author: filters.append("m.author = ?"); params.append(author)
    if layer:  filters.append("m.layer = ?");  params.append(layer)
    extra = (" AND " + " AND ".join(filters)) if filters else ""

    with db() as conn:
        rows = conn.execute(
            f"""SELECT m.*, v.vector AS _vector FROM memories m
                JOIN memory_vectors v ON v.memory_id = m.id
                WHERE v.model = ?{extra}""",
            params,
        ).fetchall()

    scored = [
        (_cosine(query_vector, _blob_to_vector(r["_vector"])), r)
        for r in rows
    ]
    scored.sort(key=lambda t: t[0], reverse=True)

    results = []
    for score, r in scored[:limit]:
        d = row_to_dict(r)
        d.pop("_vector")
        d["score"] = score
        results.append(d)
    return results


@app.get("/count")
def count(layer: str = "", author: str = "", search: str = "", exclude_layer: str = ""):
    clauses, params = [], []
    if layer:  clauses.append("layer  = ?");  params.append(layer)
    if exclude_layer: clauses.append("layer != ?"); params.append(exclude_layer)
    if author: clauses.append("author = ?");  params.append(author)
    if search: clauses.append("content LIKE ?"); params.append(f"%{search}%")
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    with db() as conn:
        n = conn.execute(
            f"SELECT COUNT(*) FROM memories {where}", params
        ).fetchone()[0]
    return {"count": n}


@app.get("/layers")
def layers():
    with db() as conn:
        rows = conn.execute(
            "SELECT layer AS name, COUNT(*) AS count FROM memories GROUP BY layer ORDER BY count DESC"
        ).fetchall()
    return {"layers": [dict(r) for r in rows]}


@app.get("/authors")
def authors():
    with db() as conn:
        rows = conn.execute(
            "SELECT author AS name, COUNT(*) AS count FROM memories WHERE author != '' "
            "GROUP BY author ORDER BY count DESC"
        ).fetchall()
    return {"authors": [dict(r) for r in rows]}


@app.post("/memories/{memory_id}/endorse")
def endorse(memory_id: int):
    with db() as conn:
        conn.execute("UPDATE memories SET endorsed = endorsed + 1 WHERE id = ?", (memory_id,))
        row = conn.execute("SELECT endorsed FROM memories WHERE id = ?", (memory_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"id": memory_id, "endorsed": row["endorsed"]}


@app.delete("/memories/{memory_id}")
def delete_memory(memory_id: int):
    with db() as conn:
        result = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        # SQLite does not enforce the foreign key by default, so deleting a
        # memory used to leave its vector behind forever — a slow leak, and a
        # row that can never be reached again.
        conn.execute("DELETE FROM memory_vectors WHERE memory_id = ?", (memory_id,))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"deleted": memory_id}


@app.get("/export")
def export(layer: str = ""):
    """Every memory as plain rows, oldest first, for the person who owns them.

    All columns of the table (no embeddings: those are derived and can be rebuilt). Optional layer.
    """
    where, params = ("WHERE layer = ?", [layer]) if layer else ("", [])
    with db() as conn:
        rows = conn.execute(f"SELECT * FROM memories {where} ORDER BY id ASC", params).fetchall()
    return [row_to_dict(r) for r in rows]


class ForgetIn(BaseModel):
    layer:  str = ""          # one layer, or leave empty and set all
    all:    bool = False
    expect: int            # how many the person was shown; refuse if the store has changed since


@app.post("/forget")
def forget(body: ForgetIn):
    """Delete one whole layer, or everything, but only if exactly `expect` memories would go.

    The count guard means "forget these 412" can never silently become "forget these 9,000".
    Vectors go with their memories; the full-text index follows through its trigger.
    """
    if bool(body.layer) == bool(body.all):
        raise HTTPException(status_code=400, detail="give exactly one of: layer, all")
    with db() as conn:
        if body.all:
            n = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        else:
            n = conn.execute("SELECT COUNT(*) FROM memories WHERE layer = ?", (body.layer,)).fetchone()[0]
        if n != body.expect:
            raise HTTPException(status_code=409, detail=f"the store has {n} memories there now, not {body.expect}")
        if body.all:
            conn.execute("DELETE FROM memory_vectors")
            conn.execute("DELETE FROM memories")
        else:
            conn.execute("DELETE FROM memory_vectors WHERE memory_id IN (SELECT id FROM memories WHERE layer = ?)",
                         (body.layer,))
            conn.execute("DELETE FROM memories WHERE layer = ?", (body.layer,))
    return {"deleted": n}


# ── Run ────────────────────────────────────────────────────────────────────────


# ── Ranked recall ────────────────────────────────────────────────────────────
# /search and /search-semantic both rank by match quality alone. A wander
# thought and a real conversation score identically if the words match
# equally well — so a mind reaching for its own history gets whichever was
# a better keyword hit, not whichever was more real. This ranks by match
# quality x salience x how the memory was acquired, so speculation has to
# be a much better match than lived experience to win a slot.

_SOURCE_WEIGHT = {
    "experienced": 1.00,
    "told":        1.00,
    "inferred":    0.70,
    "unknown":     0.60,
    "wandered":    0.20,
}


def _author_is(col: str) -> str:
    """SQL for "this memory is that AI's": the name itself, or one whole name in a joint memory ("Eli+Coda").

    It was `author LIKE %name%`, so "Sam" was also handed Samantha's memories, and "Al" everyone's with
    those letters in their name. Whole names only, any letter case.
    """
    joint = f"replace(replace(lower({col}), ' +', '+'), '+ ', '+')"      # "Eli + Coda" and "Eli+Coda"; a space inside a name stays
    return f"(lower({col}) = lower(?) OR instr('+' || {joint} || '+', '+' || lower(trim(?)) || '+') > 0)"


def _author_params(author: str) -> list:
    return [author, author]


@app.get("/recall-ranked")
def recall_ranked(
    query: str = Query(..., min_length=1),
    author: str = "",
    limit: int = Query(12, le=100),
    include_wander: bool = True,
    min_salience: float = 0.0,
):
    """Relevance-ranked recall with provenance. Falls back to plain FTS
    ranking (no salience/source weighting) if this vault predates the
    migration somehow, and to LIKE if FTS5 itself is unavailable."""
    terms = [t.replace('"', "") for t in query.split() if t.replace('"', "")]
    if not terms:
        return []
    fts_query = " OR ".join(f'"{t}"' for t in terms)

    filters, params = [], []
    if author:
        # Exact match OR the author field naming this author among others
        # (e.g. "Eli+Coda" for a joint memory) — a shared exchange should
        # still surface for either participant.
        filters.append(_author_is("m.author"))
        params.extend(_author_params(author))
    if not include_wander:
        filters.append("m.source != 'wandered'")
    filters.append("COALESCE(m.salience, 0.5) >= ?")
    params.append(min_salience)
    extra = (" AND " + " AND ".join(filters)) if filters else ""

    case_sql = " ".join(f"WHEN '{k}' THEN {v}" for k, v in _SOURCE_WEIGHT.items())

    with db() as conn:
        if not HAS_FTS:
            like = " OR ".join(["m.content LIKE ?"] * len(terms))
            rows = conn.execute(
                f"SELECT m.* FROM memories m WHERE ({like}){extra} "
                f"ORDER BY COALESCE(m.salience,0.5) DESC LIMIT ?",
                [f"%{t}%" for t in terms] + params + [limit],
            ).fetchall()
            return [row_to_dict(r) for r in rows]
        try:
            rows = conn.execute(
                f"""SELECT m.*,
                           (-bm25(memories_fts))   -- bm25 is negative; more negative = better match
                             * COALESCE(m.salience, 0.5)
                             * (CASE COALESCE(m.source,'unknown') {case_sql}
                                ELSE 0.5 END) AS score
                    FROM memories_fts f JOIN memories m ON m.id = f.rowid
                    WHERE memories_fts MATCH ?{extra}
                    ORDER BY score DESC LIMIT ?""",
                [fts_query] + params + [limit],
            ).fetchall()
            return [row_to_dict(r) for r in rows]
        except sqlite3.OperationalError:
            like = " OR ".join(["m.content LIKE ?"] * len(terms))
            rows = conn.execute(
                f"SELECT m.* FROM memories m WHERE ({like}){extra} "
                f"ORDER BY COALESCE(m.salience,0.5) DESC LIMIT ?",
                [f"%{t}%" for t in terms] + params + [limit],
            ).fetchall()
            return [row_to_dict(r) for r in rows]


@app.get("/recall-tiered")
def recall_tiered(author: str, tier: str = "anchor", limit: int = Query(8, le=50)):
    """Tier-based recall — anchor/standing memories, no query needed."""
    with db() as conn:
        rows = conn.execute(
            """SELECT * FROM memories
               WHERE tier = ? AND """ + _author_is("author") + """
                 AND superseded_by IS NULL
               ORDER BY COALESCE(salience, 0.5) DESC, id DESC
               LIMIT ?""",
            (tier, *_author_params(author), limit),
        ).fetchall()
    return [row_to_dict(r) for r in rows]


if __name__ == "__main__":
    print(f"Echo Bloom Vault — {DB_PATH}")
    print(f"Listening on http://{args.host}:{args.port}")
    if not _LOOPBACK_BIND:
        print("WARNING: the vault is listening beyond this machine. Programs elsewhere need a copy of this computer's "
              f"key ({DB_PATH.parent / store_key.NAME}), but the memories cross the network unencrypted. "
              "Use only on a network you trust, or drop --host.")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")