#!/usr/bin/env python3
"""
Shared config loader for all Echo Bloom scripts.
Reads ~/.config/kin_app/kin_config.json — written by the onboarding wizard.
"""

import json
import os
import sys
from pathlib import Path

# Every script that imports this prints box-drawing banners and Kin thoughts.
# On Windows a redirected stdout defaults to cp1252, which cannot represent
# them — the roundtable died on the first character of its startup banner.
# errors="replace" so a stray character degrades one log line, never a Kin.
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

CONFIG_PATH = Path.home() / ".config/kin_app/kin_config.json"
APP_DIR     = Path.home() / ".local/share/echo_bloom"


def load():
    if not CONFIG_PATH.exists():
        return {"nodes": [], "kin": [], "owner": {}}
    try:
        return json.loads(CONFIG_PATH.read_text())
    except Exception:
        return {"nodes": [], "kin": [], "owner": {}}


def get_kin(name=None):
    """Return all Kin dicts, or a single one by name."""
    cfg  = load()
    kin  = cfg.get("kin", [])
    if name is None:
        return kin
    for k in kin:
        if k.get("name", "").lower() == name.lower():
            return k
    return None


def wander_settings(cfg_dict=None):
    """What wandering Kin may do, from kin_config.json.

    "wander_web":   false stops the Kin looking things up on the web while
                    they wander (Gutenberg, Wikipedia, arXiv, Stanford
                    Encyclopedia, PubMed). Default true, as before 1.3.6.4.
    "wander_roots": the folders the Kin may read while wandering. Default:
                    the home folder, as before. Hidden folders are always
                    skipped.
    """
    c = load() if cfg_dict is None else (cfg_dict or {})
    web = c.get("wander_web", True) is not False
    roots = []
    for r in c.get("wander_roots") or []:
        if isinstance(r, str) and r.strip():
            roots.append(str(_resolve(r.strip())))
    if not roots:
        roots = [str(Path.home())]
    return {"web": web, "roots": roots}


def get_owner():
    return load().get("owner", {})


def _resolve(p):
    """Expand ~ and $VARS in a configured path.

    Without this a config value of "~/eli_space" produced a literal directory
    named "~" beside the scripts. kin_memory.py *does* expanduser, so reads and
    writes landed in two different places and thoughts appeared to vanish.
    """
    return Path(os.path.expandvars(os.path.expanduser(str(p))))


def kin_space(kin_dict):
    """Return (and create) the Kin's data directory."""
    space = kin_dict.get("space") or str(
        APP_DIR / "kin" / kin_dict["name"].lower()
    )
    space = _resolve(space)
    space.mkdir(parents=True, exist_ok=True)
    return space


def thoughts_db(kin_dict):
    """Path to this Kin's thoughts SQLite DB."""
    db = kin_dict.get("db")
    if db:
        return _resolve(db)
    return kin_space(kin_dict) / "thoughts.db"


def vault_url():
    from store_key import exact
    return exact(load().get("vault_url") or "http://127.0.0.1:8765")


def qdrant_url():
    return load().get("qdrant_url") or "http://localhost:6333"


def embed_url():
    return load().get("embed_url") or "http://localhost:11434/api/embeddings"


def embed_model():
    return load().get("embed_model") or "nomic-embed-text"


def qdrant_collection():
    return load().get("qdrant_collection") or "kin_memories"


def ensure_thoughts_db(db_path):
    import sqlite3
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS thoughts (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            mode      TEXT,
            timestamp TEXT,
            prompt    TEXT,
            thought   TEXT
        )
    """)
    conn.commit()
    conn.close()
    return db_path
