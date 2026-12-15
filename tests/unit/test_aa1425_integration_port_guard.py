"""AA-1425 (S313 lessons guard; lesson S248, AA-986 L1): a local integration run never falls back to port 5432.

``tests/integration/conftest.py`` drops and re-creates the CIS schemas. Its port defaulted to 5432, so a run without
``CIS_TEST_DB_PORT`` used the developer's system Postgres and wiped it when its test role was a superuser. Now the
session exits before any connection unless the port is set or the run is CI (CI=true, its own postgres service).
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GUARD = REPO / "tests" / "integration" / "_replay_guard.py"

_spec = importlib.util.spec_from_file_location("_replay_guard_aa1425", GUARD)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


@pytest.mark.parametrize("env, refused", [
    ({}, True),
    ({"CI": "false"}, True),
    ({"CIS_TEST_DB_PORT": ""}, True),
    ({"CIS_TEST_DB_PORT": "55432"}, False),          # the throwaway cluster of pre-push.sh --integration
    ({"CI": "true"}, False),                         # GitHub Actions: the postgres service on 5432
])
def test_port_refusal(env, refused):
    msg = guard.port_refusal(env)
    assert bool(msg) is refused
    if refused:
        assert "CIS_TEST_DB_PORT" in msg and "pre-push.sh --integration" in msg


def _collect(env: dict) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if k not in ("CI", "CIS_TEST_DB_PORT", "PYTEST_ADDOPTS")
            and not k.startswith(("PYTEST_XDIST", "COV_CORE"))}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "--collect-only", "-p", "no:cacheprovider",
                           "tests/integration/test_aa1024_replay_smoke.py"],
                          cwd=REPO, env={**base, **env}, capture_output=True, text=True, timeout=180)


def test_a_local_run_without_the_port_exits_before_any_connection():
    p = _collect({})
    out = p.stdout + p.stderr
    assert p.returncode == 4 and "CIS_TEST_DB_PORT is not set" in out, out[-2000:]


@pytest.mark.skipif(importlib.util.find_spec("fakeredis") is None,
                    reason="the CI unit job does not install the integration packages")
def test_a_run_with_the_port_goes_on_to_collect():
    p = _collect({"CIS_TEST_DB_PORT": "55999"})
    out = p.stdout + p.stderr
    assert "CIS_TEST_DB_PORT is not set" not in out, out[-2000:]
    assert p.returncode == 0 and "test_aa1024_replay_smoke.py" in out, out[-2000:]
