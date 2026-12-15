"""GRD-12 (AA-1425, S313 lessons guard; lesson S274, AA-1055): every active gateway route has code that calls it.

Migration 335 created the ``segment_research`` route, but the code still called the old haiku chain, so the run died
after 4.52 USD of DataForSEO spend. A route nobody passes is a decision that never took effect.

This reads the decided final route state (the LATEST ``snapshots/*_routes_after_<NNN>.json``, the loader of
``test_aa900_w0_route_lint.py``) plus every stage a later migration INSERTs into ``shared.llm_role_config`` (487 added
``ops_assist`` without a snapshot), and needs, for every active stage, a call site
in ``api/``, ``services/`` or ``shared/`` (AST only, nothing is imported). A call site is:

- a call that passes the stage: a ``stage=`` / ``*stage*=`` keyword whose value is (or contains) the literal, or a
  name of a module-level string constant with that value; or
- a module-level string constant with ``STAGE`` in its name (``FIT_STAGE = "t9_faq_answer_fit"``) that some code reads
  (as a default, an argument or a field); or
- a twin of ``services/content_generation/stages.T2_TWINS`` (``stage_for()`` hands it to the shared graph's calls).

A registry that only lists stage names (role_config, llm_route_chains, the lab, the contract smoke cases, the spend
views) is not a call site, nor is a job kind of the same name. ``NO_CALL_SITE`` holds the stages without one, each with
the reason; an entry that gets a call site, or whose route is gone, must leave the list.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tests.unit.test_aa900_w0_route_lint import SNAPSHOT_RE, _routes, latest_snapshot

REPO = Path(__file__).resolve().parents[2]
ROOTS = ("api", "services", "shared")
TWINS_MODULE = "services/content_generation/stages.py"

NO_CALL_SITE = {
    "t10_claims": "retired: CIS 517 switches the route off (after the 383 snapshot) and its smoke case is gone",
    "tp_compose": "called by AA-TripPlanner-Web (its backend reads the same shared.llm_role_config)",
}


def _sources() -> dict[str, str]:
    return {str(p.relative_to(REPO)): p.read_text(encoding="utf-8")
            for root in ROOTS for p in sorted((REPO / root).rglob("*.py"))}


def _module_strings(tree: ast.Module) -> dict[str, str]:
    """Module-level ``NAME = "text"`` constants."""
    out = {}
    for n in tree.body:
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(n.value, ast.Constant) \
                and isinstance(n.value.value, str):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                if isinstance(t, ast.Name):
                    out[t.id] = n.value.value
    return out


def call_sites(stages: set[str], sources: dict[str, str]) -> dict[str, list[str]]:
    """{stage: ["path:line", ...]} (see the module docstring); a stage without one is absent."""
    # Parse only what can hit (the tree is ~300k lines): the files naming a stage, then those naming one of their
    # constants.
    quoted = re.compile("|".join(f"[\"']{re.escape(s)}[\"']" for s in sorted(stages)))
    trees = {path: ast.parse(text) for path, text in sources.items() if quoted.search(text)}
    names = {name for tree in trees.values() for name, value in _module_strings(tree).items() if value in stages}
    if names:
        named = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(names))) + r")\b")
        trees.update({path: ast.parse(text) for path, text in sources.items()
                      if path not in trees and named.search(text)})
    local = {path: _module_strings(tree) for path, tree in trees.items()}
    shared_names: dict[str, set[str]] = {}
    for names in local.values():
        for name, value in names.items():
            shared_names.setdefault(name, set()).add(value)
    hits: dict[str, list[str]] = {}

    def add(value, path: str, line: int) -> None:
        if value in stages:
            hits.setdefault(value, []).append(f"{path}:{line}")

    for path, tree in trees.items():
        def values(node: ast.AST) -> set:
            if isinstance(node, ast.Constant):
                return {node.value} if isinstance(node.value, str) else set()
            if isinstance(node, ast.Name):
                return {local[path][node.id]} if node.id in local[path] else shared_names.get(node.id, set())
            if isinstance(node, ast.Attribute):
                return shared_names.get(node.attr, set())
            return set()

        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                for kw in n.keywords:
                    if kw.arg and "stage" in kw.arg.lower():
                        for c in ast.walk(kw.value):
                            for v in values(c):
                                add(v, path, n.lineno)
            elif isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, ast.Load):
                name = n.id if isinstance(n, ast.Name) else n.attr
                if "STAGE" in name:
                    for v in values(n):
                        add(v, path, n.lineno)
        if path == TWINS_MODULE:
            for n in tree.body:
                if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "T2_TWINS" for t in n.targets):
                    for v in getattr(n.value, "values", []):
                        add(getattr(v, "value", None), path, v.lineno)
    return hits


INSERT_ROUTE_RE = re.compile(r"INSERT\s+INTO\s+shared\.llm_role_config\s*\(\s*stage\b[^)]*\)\s*VALUES(.*?);",
                             re.I | re.S)


def inserted_stages(sql: str) -> set[str]:
    """Stages a migration adds with ``INSERT INTO shared.llm_role_config (stage, ...) VALUES ('x', ...)``."""
    body = re.sub(r"--[^\n]*", "", sql)
    return {t for m in INSERT_ROUTE_RE.finditer(body)
            for t in re.findall(r"(?:^|,)\s*\(\s*'([a-z0-9_]+)'", m.group(1))}


def _active_stages() -> set[str]:
    snapshot = latest_snapshot()
    stages = {stage for stage, r in _routes(snapshot).items() if r.get("is_active", True)}
    after = int(SNAPSHOT_RE.match(snapshot.name).group(1))
    for path in (REPO / "api" / "migrations").glob("[0-9][0-9][0-9]_*.sql"):
        if int(path.name[:3]) > after:
            stages |= inserted_stages(path.read_text(encoding="utf-8"))
    return stages


def test_a_stage_inserted_after_the_snapshot_counts():
    sql = ("INSERT INTO shared.llm_role_config\n    (stage, role) -- (stage, 'x')\nVALUES\n"
           "    ('new_one', 'writer'),\n    ('new_two', 'judge')\nON CONFLICT (stage) DO NOTHING;\n"
           "INSERT INTO shared.other (a) VALUES ('no');\n")
    assert inserted_stages(sql) == {"new_one", "new_two"}
    assert "ops_assist" in _active_stages()                       # CIS 487


@pytest.fixture(scope="module")
def repo_hits() -> tuple[set[str], dict[str, list[str]]]:
    stages = _active_stages()
    return stages, call_sites(stages, _sources())


def test_every_active_route_has_a_call_site(repo_hits):
    stages, hits = repo_hits
    missing = sorted(s for s in stages if s not in hits and s not in NO_CALL_SITE)
    assert not missing, (f"active routes (after {latest_snapshot().name}) that no code passes as stage=: {missing}. "
                         "Wire the call (or a *_STAGE constant it uses), or list it in NO_CALL_SITE with the reason")


def test_the_no_call_site_list_is_current(repo_hits):
    stages, hits = repo_hits
    for stage, reason in NO_CALL_SITE.items():
        assert reason.strip(), stage
        assert stage in stages, f"{stage} is no longer an active route: drop its NO_CALL_SITE entry"
        assert stage not in hits, f"{stage} has a call site now ({hits.get(stage)}): drop its NO_CALL_SITE entry"


@pytest.mark.parametrize("source", [
    # S274: the route existed; only a job kind and a registry named it, the call kept the old chain
    'KIND = "segment_research"\nWRITERS = ("segment_research", "x")\nclient.generate(stage="old_haiku_chain")\n',
    'SEGMENT_STAGE = "segment_research"\n',                                      # a constant nobody reads
])
def test_refuses_a_route_only_named_in_a_kind_or_a_registry(source):
    assert call_sites({"segment_research"}, {"services/x.py": source}) == {}


@pytest.mark.parametrize("sources", [
    {"services/x.py": 'client.generate(LLMRequest(prompt, stage="segment_research"))\n'},
    {"services/x.py": 'R1_STAGE = "segment_research"\ndef run(stage=R1_STAGE):\n    pass\n'},
    {"services/a.py": 'R1 = "segment_research"\n', "services/b.py": "from a import R1\ncall(stage=R1)\n"},
    {"services/x.py": 'call(generate_stage="segment_research" if deep else "other")\n'},
])
def test_accepts_the_stage_passed_by_its_service(sources):
    assert "segment_research" in call_sites({"segment_research"}, sources)
