"""/recall-ranked must put the best match first.

SQLite's bm25() is negative and a better match is MORE negative. The score used
1/(1+ABS(bm25)), which shrinks as the match improves, so the worst match came first.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = r'''
import os, sys
os.environ["HOME"] = sys.argv.pop(1)          # after startup, so installed packages are still found
sys.path.insert(0, sys.argv.pop(1))
import vault_server as v
assert str(v.DB_PATH).startswith(os.environ["HOME"])
v.init_db(); v._run_migration()
rows = ["My dog Pepper is allergic to chicken, so Pepper only eats salmon food.",
        "I had a sandwich for lunch and it is raining, so the dog next door was barking.",
        "The meeting is moved to Tuesday.", "I think my neighbour has a boat.", "My car needs new tires."]
with v.db() as c:
    c.execute("INSERT INTO memories(content,author,created_at,salience) VALUES(?,?,?,?)",
              ("My neighbour is an important person to me.", "T", "2026-01-01", 1.0))   # important, wrong
    for r in rows:
        c.execute("INSERT INTO memories(content,author,created_at) VALUES(?,?,?)", (r, "T", "2026-01-01"))
got = v.recall_ranked(query="What is my dog Pepper allergic to?", author="T", limit=5,
                      include_wander=True, min_salience=0.0)
print("FIRST=" + got[0]["content"])
'''


def test_best_match_comes_first():
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([sys.executable, "-c", CODE, d, str(ROOT / "scripts")],
                           capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    assert "FIRST=My dog Pepper is allergic" in r.stdout, r.stdout
