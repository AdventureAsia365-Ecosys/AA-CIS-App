"""AA-1449 settings-lint rule 5: no policy value inline either (tech lead S279, reminded again 18/12/2026 for price
version durations).

``test_s279_settings_lint`` catches a module-level policy-looking constant. A number written straight into an
expression slipped past it. Over the modules of rule 4's scope plus the governed ones (``api/``, ``services/``,
``shared/``, ``worker/``, minus tests, scripts and migrations) a finding is:

- a number other than 0 in ``timedelta(...)``; ``timedelta(<unit>=1)``, the calendar step "next day", is not one;
- a number compared directly with ``.days`` / ``.hours`` / ``.seconds`` / ``.minutes`` / ``.weeks`` or
  ``total_seconds()`` (a literal compared with something else in the same chain is not);
- a numeric default of an argument named like policy (rule 1's name pattern, lower-cased: ``max_attempts=5``,
  ``ttl_days=30``); an argument named ``limit`` alone is a page size, not one.

A finding fails unless a line of the expression carries ``# technical-constant: <why>`` or it is in
``snapshots/aa1449_inline_literals_baseline.json`` (finding -> count on 19/12/2026, keyed without line numbers, a
list that only shrinks). Fix: read a setting (``shared.settings``), or mark a true engineering constant. A copy source
(``COPY_SOURCES`` of rule 4) is never marked on its own: its finding stays in the baseline until the copy refresh.

No DB. Rewrite the baseline only to remove entries: ``python -m tests.unit.test_aa1449_inline_policy_literals`` (it
never adds a finding or raises a count). CI: the "Unit Tests" job runs this file.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from tests.unit.test_s279_settings_lint import EXCLUDED_PARTS, MARK, POLICY_NAME, REPO, SCANNED

BASELINE = Path(__file__).resolve().parent / "snapshots" / "aa1449_inline_literals_baseline.json"
DURATION_ATTRS = ("days", "hours", "seconds", "minutes", "weeks")
PAGE_SIZE_ARGS = ("limit",)


def _literal_number(node: ast.AST | None) -> float | None:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        node = node.operand
    if isinstance(node, ast.Constant) and type(node.value) in (int, float) and node.value != 0:
        return node.value
    return None


def _is_duration(node: ast.AST) -> bool:
    if isinstance(node, ast.Attribute) and node.attr in DURATION_ATTRS:
        return True
    return isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "total_seconds"


def _call_name(node: ast.Call) -> str:
    return getattr(node.func, "id", getattr(node.func, "attr", ""))


def inline_lint(rel: str, source: str) -> list[str]:
    """Findings of one module as ``<rel>:<kind>:<expression>`` (no line number: the baseline survives edits)."""
    tree = ast.parse(source)
    lines = source.splitlines()
    hits: list[tuple[ast.AST, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _call_name(node) == "timedelta":
            values = [_literal_number(a) for a in [*node.args, *(k.value for k in node.keywords)]]
            if any(v is not None and v != 1 for v in values):
                hits.append((node, "timedelta"))
        elif isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            for a, b in zip(sides, sides[1:]):
                if (_is_duration(a) and _literal_number(b) is not None) or (
                        _is_duration(b) and _literal_number(a) is not None):
                    hits.append((node, "compare"))
                    break
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            positional = [*args.posonlyargs, *args.args]
            pairs = list(zip(positional[len(positional) - len(args.defaults):], args.defaults))
            pairs += [(a, d) for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is not None]
            for arg, default in pairs:
                if arg.arg in PAGE_SIZE_ARGS or _literal_number(default) is None:
                    continue
                if POLICY_NAME.search(arg.arg.upper()):
                    hits.append((default, f"default {arg.arg}"))
    found = []
    for node, kind in hits:
        span = lines[node.lineno - 1:(node.end_lineno or node.lineno)]
        if any(MARK in line for line in span):
            continue
        found.append(f"{rel}:{kind}:{ast.unparse(node)[:80]}")
    return found


def scanned_files() -> list[Path]:
    out = []
    for top in SCANNED:
        for p in sorted((REPO / top).rglob("*.py")):
            if not EXCLUDED_PARTS & set(p.relative_to(REPO).parts):
                out.append(p)
    return out


def inline_findings(files: list[Path] | None = None) -> dict[str, int]:
    counts: dict[str, int] = {}
    for path in scanned_files() if files is None else files:
        rel = path.relative_to(REPO).as_posix()
        for f in inline_lint(rel, path.read_text(encoding="utf-8")):
            counts[f] = counts.get(f, 0) + 1
    return dict(sorted(counts.items()))


def _baseline() -> dict[str, int]:
    return json.loads(BASELINE.read_text(encoding="utf-8"))["findings"]


def test_no_new_inline_policy_literal():
    base = _baseline()
    new = {k: n for k, n in inline_findings().items() if n > base.get(k, 0)}
    assert not new, ("inline durations / limits with no setting (read a setting, or mark the line "
                     f"'{MARK} <why>'): {new}")


def test_the_inline_baseline_only_shrinks():
    current = inline_findings()
    stale = {k: n for k, n in _baseline().items() if current.get(k, 0) < n}
    assert not stale, (f"lower these in {BASELINE.name} "
                       f"(python -m tests.unit.test_aa1449_inline_policy_literals): {stale}")


def test_the_scope_skips_tests_scripts_and_migrations():
    rels = {p.relative_to(REPO).as_posix() for p in scanned_files()}
    assert rels and not any(set(r.split("/")) & EXCLUDED_PARTS for r in rels)
    assert any(r.startswith("services/") for r in rels) and any(r.startswith("shared/") for r in rels)


@pytest.mark.parametrize("planted", [
    "from datetime import timedelta\nHOLD = timedelta(days=30)\n",
    "def f(a, b):\n    return (b - a).days > 366\n",
    "def f(d):\n    return d.total_seconds() >= 3600\n",
    "def f(d):\n    return 7 < d.days\n",
    "def keep(row, ttl_days=90):\n    return row\n",
    "async def run(*, max_attempts=5):\n    return 1\n",
])
def test_the_inline_lint_catches_a_planted_value(planted):
    assert inline_lint("services/quality/x.py", planted)


@pytest.mark.parametrize("allowed", [
    "from datetime import timedelta\nNEXT = timedelta(days=1)\nZERO = timedelta(0)\n",
    "def f(d):\n    return d.days < 0\n",
    "def f(n, facts):\n    return 1 <= n < facts.days\n",
    "def page(limit=50, name='x', flag=True):\n    return limit\n",
    "from datetime import timedelta\nX = timedelta(days=31)  # technical-constant: one calendar month window\n",
    "def f(d):\n    return (\n        d.days\n        > 31  # technical-constant: a calendar month\n    )\n",
])
def test_the_inline_lint_allows_a_technical_value(allowed):
    assert inline_lint("services/quality/x.py", allowed) == []


def test_a_planted_file_fails_the_scan(tmp_path, monkeypatch):
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "planted.py").write_text("def f(d):\n    return d.days > 45\n", encoding="utf-8")
    (tmp_path / "services" / "tests").mkdir()
    (tmp_path / "services" / "tests" / "test_x.py").write_text("X = timedelta(days=9)\n", encoding="utf-8")
    monkeypatch.setattr("tests.unit.test_aa1449_inline_policy_literals.REPO", tmp_path)
    assert inline_findings() == {"services/planted.py:compare:d.days > 45": 1}


def _write(current: dict[str, int]) -> None:
    doc = ("AA-1449 settings-lint rule 5 baseline: inline durations, duration comparisons and policy-named numeric "
           "defaults of api/, services/, shared/ and worker/ on 19/12/2026 (finding -> count), not classified yet. "
           "Only shrinks.")
    BASELINE.write_text(json.dumps({"_doc": doc, "findings": current}, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":  # rewrite the baseline to the current findings (only to remove entries)
    found = inline_findings()
    if BASELINE.exists():  # never adds a finding or raises a count: a new one is fixed or marked instead
        old = _baseline()
        found = {k: min(n, old[k]) for k, n in found.items() if k in old}
    _write(found)
    print(f"wrote {BASELINE.relative_to(REPO)} ({len(found)} entries)")
