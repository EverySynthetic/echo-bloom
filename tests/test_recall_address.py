"""The store's addresses answer what they are named for.

On 2026-12-30 a helper was put between @app.get("/recall-ranked") and its function. Every test called the function by name
and passed, two reviews passed it, and the address Echo really uses would have run the helper: no AI could recall anything.
So these ask over the address.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = r'''
import json, os, sys
os.environ["HOME"] = sys.argv.pop(1)
sys.path.insert(0, sys.argv.pop(1))
import vault_server as v
from fastapi.testclient import TestClient
assert str(v.DB_PATH).startswith(os.environ["HOME"])
v.init_db(); v._run_migration()
with v.db() as c:
    for who, text in (("Sam", "Sam likes the tall lighthouse."), ("Samantha", "Samantha painted the lighthouse."),
                      ("Sam + Eve", "We both saw the lighthouse at night."), ("Mary Ann", "Mary Ann fixed the lighthouse lamp.")):
        c.execute("INSERT INTO memories(content,author,created_at) VALUES(?,?,?)", (text, who, "2026-01-01"))
web, out = TestClient(v.app, base_url="http://127.0.0.1:8765", headers={v.store_key.HEADER: v.store_key.client_proof(v.STORE_KEY, v.STORE_START)}), {}
for who in ("Sam", "samantha", "Eve", "Mary Ann", "Ann", ""):
    r = web.get("/recall-ranked", params={"query": "lighthouse", "author": who, "min_salience": 0, "limit": 9})
    out[who] = sorted(m["author"] for m in r.json()) if r.status_code == 200 and isinstance(r.json(), list) else [r.status_code, r.text[:200]]
names = {r.path: r.endpoint.__name__ for r in v.app.routes if hasattr(r, "endpoint")}
print("OUT=" + json.dumps({"recall": out, "ranked": names.get("/recall-ranked"), "private": [p for p, n in names.items() if n.startswith("_")]}))
'''


def test_recall_over_its_address():
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([sys.executable, "-c", CODE, d, str(ROOT / "scripts")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    got = json.loads(r.stdout.split("OUT=")[1])
    assert got["ranked"] == "recall_ranked" and got["private"] == [], got      # a helper is never an address
    assert got["recall"] == {"Sam": ["Sam", "Sam + Eve"], "samantha": ["Samantha"], "Eve": ["Sam + Eve"], "Mary Ann": ["Mary Ann"],
                             "Ann": [], "": ["Mary Ann", "Sam", "Sam + Eve", "Samantha"]}, got
