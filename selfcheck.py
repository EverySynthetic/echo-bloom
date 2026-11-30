"""selfcheck.py -- "is it working?" in one screen, with a plain fix per line.

First-ten-minutes support. The same five things we would ask a customer about anyway:
Ollama answering, the AI's model installed, the memory service answering, the voice, and the
background schedule. Each line is green or says, in plain words, what to do next.

Two halves, so the logic can be tested without a machine:
  * gather()   -- probes this machine (network, imports, systemctl/launchctl/schtasks). Slow, impure.
  * evaluate() -- turns what was gathered into the checklist. Pure.

Rules for the wording (the page and the copied text share it):
  * A line is "ok", "fix" (with a plain fix) or "unknown" (could not tell; never a green tick).
  * No verdict words. The page says what was found, not that the machine is "safe" or "healthy".
  * Nothing here reads a conversation, a memory, a key or a password. The checklist carries URLs
    from the config, model names and yes/no facts; the text is passed through report._redact anyway.
"""
from __future__ import annotations

import asyncio
import importlib.util
import shutil
import subprocess
import sys
from typing import Any, Optional

import aiohttp

OK, FIX, UNKNOWN = "ok", "fix", "unknown"

_LOCAL = {"localhost", "127.0.0.1", "::1"}


def _row(cid: str, label: str, status: str, detail: str, fix: str = "") -> dict:
    return {"id": cid, "label": label, "status": status, "detail": detail, "fix": fix}


# ── pure half ──────────────────────────────────────────────────────────────────

def evaluate(g: dict) -> list[dict]:
    """g is what gather() returns (or a test's stand-in). Missing keys read as 'not known'."""
    rows: list[dict] = []

    # 1. Ollama
    hosts = g.get("ollama") or {}                 # host url -> list of installed model names, or None if no answer
    if not hosts:
        rows.append(_row("ollama", "Ollama is answering", UNKNOWN,
                         "No AI is set up yet, so there is nothing to check.",
                         "Finish setup at /onboard, then check again."))
    else:
        down = [h for h, tags in hosts.items() if tags is None]
        if not down:
            rows.append(_row("ollama", "Ollama is answering", OK, "Answering at " + ", ".join(sorted(hosts))))
        else:
            rows.append(_row("ollama", "Ollama is answering", FIX,
                             "Not answering at " + ", ".join(sorted(down)),
                             "Open the Ollama app (or run `ollama serve` in a terminal), wait a few seconds, then check again."))

    # 2. the AI's model is installed
    models = g.get("models") or []                # [{name, host, model}]
    if not models:
        rows.append(_row("model", "Your AI's model is installed", UNKNOWN,
                         "No AI is set up yet.", "Finish setup at /onboard."))
    else:
        missing, cannot = [], []
        for m in models:
            tags = hosts.get(m.get("host"))
            if tags is None:
                cannot.append(m)
            elif m.get("model") not in tags:
                missing.append(m)
        if missing:
            m = missing[0]
            rows.append(_row("model", "Your AI's model is installed", FIX,
                             f"{m.get('name') or 'Your AI'} uses {m.get('model')}, which Ollama does not have.",
                             f"Run `ollama pull {m.get('model')}` in a terminal, or pick another model at /onboard."))
        elif cannot:
            rows.append(_row("model", "Your AI's model is installed", UNKNOWN,
                             "Cannot tell until Ollama answers.", "Fix the Ollama line above first."))
        else:
            rows.append(_row("model", "Your AI's model is installed", OK,
                             ", ".join(sorted({str(m.get("model")) for m in models}))))

    # 3. memory service
    vault = g.get("vault")                        # {"url": ..., "up": bool|None}
    if not vault or not vault.get("url") or vault.get("url") == "none":
        rows.append(_row("memory", "Memory is answering", UNKNOWN,
                         "No memory service is set in your settings.", "Choose one at /onboard (step 3)."))
    elif vault.get("up"):
        rows.append(_row("memory", "Memory is answering", OK, "Answering at " + vault["url"]))
    else:
        rows.append(_row("memory", "Memory is answering", FIX,
                         "Not answering at " + vault["url"],
                         "Restart Echo Bloom. If it still does not answer, run the installer again from the install page (an update does not touch your AI, its memory or its settings)."))

    # 4. voice
    v = g.get("voice") or {}
    if v.get("piper") and v.get("voice_file") and v.get("onnxruntime"):
        rows.append(_row("voice", "The voice is set up", OK, "piper, a voice file and its runtime are all present."))
    else:
        parts = []
        if not v.get("piper"):
            parts.append("piper is not installed")
        if not v.get("voice_file"):
            parts.append("no voice file was found")
        if not v.get("onnxruntime"):
            parts.append("the voice runtime (onnxruntime) will not load")
        rows.append(_row("voice", "The voice is set up", FIX,
                         "Your AI will answer in text only: " + "; ".join(parts) + ".",
                         "Run the installer again from the install page. It installs the voice, or tells you why it could not."))

    # 5. schedule
    s = g.get("schedule") or {}
    kind, state = s.get("kind"), s.get("state")
    if state == "on":
        rows.append(_row("schedule", "The background schedule is on", OK, s.get("detail") or "Nightly note and reflections are scheduled."))
    elif state == "off":
        rows.append(_row("schedule", "The background schedule is on", FIX,
                         s.get("detail") or "The nightly note and reflections are not scheduled.",
                         s.get("fix") or "Run the installer again from the install page; it sets the schedule up."))
    else:
        rows.append(_row("schedule", "The background schedule is on", UNKNOWN,
                         s.get("detail") or "Could not tell on this system" + (f" ({kind})" if kind else "") + ".",
                         ""))
    return rows


def summary(rows: list[dict]) -> str:
    marks = {OK: "[ok]", FIX: "[fix]", UNKNOWN: "[?]"}
    out = ["Self-check"]
    for r in rows:
        line = f"{marks.get(r['status'], '[?]')} {r['label']}: {r['detail']}"
        if r["status"] == FIX and r["fix"]:
            line += f"  Fix: {r['fix']}"
        out.append(line)
    return "\n".join(out)


def counts(rows: list[dict]) -> dict:
    return {k: sum(1 for r in rows if r["status"] == k) for k in (OK, FIX, UNKNOWN)}


# ── probing half ───────────────────────────────────────────────────────────────

async def _ollama_tags(session: aiohttp.ClientSession, host: str) -> Optional[list[str]]:
    try:
        async with session.get(host.rstrip("/") + "/api/tags", timeout=aiohttp.ClientTimeout(total=3)) as r:
            if r.status >= 400:
                return None
            data = await r.json(content_type=None)
            return [str(m.get("name")) for m in (data.get("models") or []) if m.get("name")]
    except Exception:
        return None


async def _http_up(session: aiohttp.ClientSession, url: str) -> bool:
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=3)) as r:
            return r.status < 500
    except Exception:
        return False


def _run(argv: list[str], timeout: float = 5.0) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except Exception:
        return None


def probe_schedule(platform: str = sys.platform, run=_run) -> dict:
    """Is the background schedule installed and running? Reports 'unknown' rather than guessing."""
    if platform.startswith("linux"):
        if not shutil.which("systemctl"):
            return {"kind": "linux", "state": "unknown", "detail": "systemctl was not found."}
        states = {}
        for unit in ("echo_bloom_bedtime.timer", "echo_bloom_reflect.timer"):
            r = run(["systemctl", "--user", "is-active", unit])
            states[unit] = (r.stdout.strip() if r else "") or "unknown"
        if all(v == "active" for v in states.values()):
            return {"kind": "linux", "state": "on", "detail": "Nightly note and 3-hour reflection timers are active."}
        if any(v in ("inactive", "failed") for v in states.values()):
            return {"kind": "linux", "state": "off",
                    "detail": "A schedule timer is not running (" + ", ".join(f"{u.split('.')[0].replace('echo_bloom_', '')}: {v}" for u, v in states.items()) + ").",
                    "fix": "Run `systemctl --user start echo_bloom_bedtime.timer echo_bloom_reflect.timer`, or run the installer again."}
        return {"kind": "linux", "state": "unknown", "detail": "Could not read the schedule timers' state."}
    if platform == "darwin":
        r = run(["launchctl", "list"])
        if not r or r.returncode != 0:
            return {"kind": "mac", "state": "unknown", "detail": "launchctl did not answer."}
        if "echobloom.bedtime" in r.stdout and "echobloom.reflect" in r.stdout:
            return {"kind": "mac", "state": "on", "detail": "Nightly note and 3-hour reflection jobs are loaded."}
        return {"kind": "mac", "state": "off", "detail": "The schedule jobs are not loaded.",
                "fix": "Run the installer again from the install page."}
    if platform.startswith("win"):
        r = run(["schtasks", "/Query", "/TN", "EchoBloom"])
        if r is None:
            return {"kind": "windows", "state": "unknown", "detail": "schtasks did not answer."}
        if r.returncode == 0:
            return {"kind": "windows", "state": "on", "detail": "Echo Bloom starts when you log in."}
        return {"kind": "windows", "state": "off", "detail": "The start-at-login task is missing.",
                "fix": "Run the installer again from the install page."}
    return {"kind": platform, "state": "unknown", "detail": "Not checked on this system."}


def probe_voice(piper_command=None, voice_file=None) -> dict:
    """Same lookups the app uses for speech, plus whether onnxruntime loads."""
    onnx = False
    try:
        if importlib.util.find_spec("onnxruntime") is not None:
            import onnxruntime  # noqa: F401
            onnx = True
    except Exception:
        onnx = False
    return {"piper": bool(piper_command), "voice_file": bool(voice_file), "onnxruntime": onnx}


async def gather(config: dict, *, piper_command=None, voice_file=None, vault_url: str = "") -> dict:
    kin = (config or {}).get("kin") or []
    hosts = sorted({str(k.get("host")).rstrip("/") for k in kin if k.get("host")})
    models = [{"name": k.get("name"), "host": str(k.get("host") or "").rstrip("/"), "model": k.get("model")}
              for k in kin if k.get("model") and k.get("host")]
    async with aiohttp.ClientSession() as session:
        tags = await asyncio.gather(*[_ollama_tags(session, h) for h in hosts])
        vault_up = await _http_up(session, vault_url.rstrip("/") + "/") if vault_url and vault_url != "none" else None
    voice, schedule = await asyncio.gather(
        asyncio.to_thread(probe_voice, piper_command, voice_file),
        asyncio.to_thread(probe_schedule),
    )
    return {
        "ollama": dict(zip(hosts, tags)),
        "models": models,
        "vault": {"url": vault_url, "up": vault_up},
        "voice": voice,
        "schedule": schedule,
    }
