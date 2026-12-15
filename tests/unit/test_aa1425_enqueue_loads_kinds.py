"""AA-1425 (S313 lessons guard; lesson S255): ``registry.enqueue`` finds a real job kind in a process that never
imported the job handlers (an ECS exec script). The registry was empty there, so ``enqueue(pool, "s1_rewrite", ...)``
raised ``ValueError: unknown job kind`` unless the script called ``shared.jobs.worker.load_kinds()`` first.

Each case runs in its own interpreter: in this process other tests have already loaded every kind.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

SCRIPT = """
import asyncio
from shared.jobs import queue, registry
assert registry.get_kind({kind!r}) is None, "the registry must start empty in this process"
calls = []
async def fake_enqueue(pool, kind, payload, **kw):
    calls.append((kind, kw.get("max_attempts")))
    return "job-1", True
queue.enqueue = fake_enqueue
print("RESULT", asyncio.run(registry.enqueue(None, {kind!r}, {{"cap_usd": 1.0}})), calls)
"""


def _run(kind: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(REPO), "ENVIRONMENT": "test"}
    return subprocess.run([sys.executable, "-c", SCRIPT.format(kind=kind)], cwd=REPO, env=env, capture_output=True,
                          text=True, timeout=180)


def test_enqueue_of_a_real_kind_without_load_kinds_resolves_it():
    p = _run("s1_rewrite")
    assert p.returncode == 0, p.stderr[-2000:]
    assert "RESULT ('job-1', True) [('s1_rewrite', 1)]" in p.stdout, p.stdout[-2000:]   # its registered max_attempts


def test_an_unknown_kind_still_raises():
    p = _run("no_such_kind_aa1425")
    assert p.returncode != 0 and "unknown job kind 'no_such_kind_aa1425'" in p.stderr, p.stderr[-2000:]
