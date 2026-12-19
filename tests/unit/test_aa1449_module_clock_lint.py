"""AA-1449 (S315 lesson): a test never reads the wall clock at import time.

``NOW = datetime.now(timezone.utc)`` at module level is read when the module is imported. A test that then compares
it with a date the database or the code computes later goes red whenever the run crosses 00:00 UTC (S315 CIS #1923:
``'2026-12-18' != '2026-12-17'`` in a compliance exceptions test and a daily ledger test), and a token minted from it
can expire before a slow shard reaches the test.

This lint parses every ``tests/**/*.py`` (AST only, nothing is imported) and fails on a module-level or class-level
assignment whose value calls the clock at import time (``datetime.now / utcnow / today``, ``date.today``,
``time.time``, also through an alias, or through another such name: ``TODAY = NOW.date()``). Fix: read the clock inside
the test or a fixture, or use a fixed literal date. The modules that had the pattern on 19/12/2026 are in
:data:`BASELINE` (``<path>:<NAME>``), a list that only shrinks.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.unit.test_s276_parametrize_determinism_lint import _aliases, _dotted, _import_time_nodes

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
CLOCK = frozenset({
    "datetime.datetime.now", "datetime.datetime.utcnow", "datetime.datetime.today", "datetime.date.today",
    "time.time", "time.time_ns",
})
# The 13 modules with the pattern on 19/12/2026 (S315 counted them). Only shrinks: fix one, then drop its line.
BASELINE = frozenset({
    "tests/integration/test_aa1025_h1b_spend_check_db.py:NOW",
    "tests/integration/test_aa1173_compliance_exceptions.py:NOW",
    "tests/integration/test_aa1281_weekly_eval_sql.py:NOW",
    "tests/integration/test_aa1368_review_assignment.py:NOW",
    "tests/integration/test_aa1404_policy_reword.py:NOW",
    "tests/integration/test_aa1409_review_expire.py:NOW",
    "tests/integration/test_aa1410_daily_cap_ledger.py:NOW",
    "tests/integration/test_aa1410_daily_cap_ledger.py:TODAY",
    "tests/integration/test_aa858_ops_activity.py:MONDAY",
    "tests/integration/test_aa858_ops_activity.py:NOW",
    "tests/integration/test_aa858_ops_activity.py:TODAY",
    "tests/integration/test_aa900_eval_run_report_sql.py:NOW",
    "tests/unit/test_aa1035_s2_view_as.py:NOW",
    "tests/unit/test_aa1157_staff_view_as.py:NOW",
    "tests/unit/test_aa814_facts_entry.py:FAR",
    "tests/unit/test_aa814_facts_entry.py:PAST",
    "tests/unit/test_s263_ops_checks.py:NOW",
})


def _clock_call(expr: ast.AST, aliases: dict[str, str], tainted: set[str]) -> bool:
    for node in _import_time_nodes(expr):
        if isinstance(node, ast.Call) and _dotted(node.func, aliases) in CLOCK:
            return True
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in tainted:
            return True
    return False


def _assignments(body: list[ast.stmt]):
    for node in body:
        if isinstance(node, ast.Assign):
            yield node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            yield [node.target], node.value
        elif isinstance(node, ast.ClassDef):
            yield from _assignments(node.body)


def clock_findings(rel: str, source: str) -> list[str]:
    tree = ast.parse(source)
    aliases = _aliases(tree)
    tainted: set[str] = set()
    found = []
    for targets, value in _assignments(tree.body):
        if not _clock_call(value, aliases, tainted):
            continue
        for t in targets:
            for n in ast.walk(t):
                if isinstance(n, ast.Name):
                    tainted.add(n.id)
                    found.append(f"{rel}:{n.id}")
    return found


def all_findings() -> set[str]:
    out: set[str] = set()
    for p in sorted(TESTS.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        out |= set(clock_findings(p.relative_to(ROOT).as_posix(), p.read_text(encoding="utf-8")))
    return out


def test_no_test_reads_the_clock_at_import():
    new = sorted(all_findings() - BASELINE)
    assert not new, f"read the clock inside the test or a fixture, or use a fixed date: {new}"


def test_the_baseline_only_shrinks():
    stale = sorted(BASELINE - all_findings())
    assert not stale, f"fixed: drop these from BASELINE in {Path(__file__).name}: {stale}"


@pytest.mark.parametrize("planted", [
    "from datetime import datetime, timezone\nNOW = datetime.now(timezone.utc)\n",
    "import datetime as dt\nTODAY = dt.date.today()\n",
    "import time\nSTART: float = time.time()\n",
    "from datetime import datetime\nNOW = datetime.utcnow()\nDAY = NOW.date()\n",
    "from datetime import date\nclass TestX:\n    FAR = date.today()\n",
])
def test_the_lint_catches_a_planted_clock(planted):
    assert clock_findings("tests/unit/test_x.py", planted)


@pytest.mark.parametrize("allowed", [
    "from datetime import datetime, timezone\nNOW = datetime(2026, 1, 2, tzinfo=timezone.utc)\n",
    "from datetime import datetime\ndef test_a():\n    now = datetime.now()\n",
    "from datetime import datetime\nCLOCK = lambda: datetime.now()\n",
    "from datetime import datetime\nNOW_FN = datetime.now\n",
])
def test_the_lint_allows_a_fixed_or_deferred_clock(allowed):
    assert clock_findings("tests/unit/test_x.py", allowed) == []


def test_a_derived_name_is_reported_too():
    src = "from datetime import datetime\nNOW = datetime.now()\nDAY = NOW.date()\n"
    assert clock_findings("t.py", src) == ["t.py:NOW", "t.py:DAY"]
