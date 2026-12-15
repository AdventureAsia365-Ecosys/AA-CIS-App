"""AA-1425 (S313 lessons guard; lesson S247, AA-859 CIS #938): an asyncpg pool built in a sync test gets its own loop.

``asyncpg.Pool(...)`` / ``asyncpg.create_pool(...)`` called outside a coroutine reads ``asyncio.get_event_loop()``; once
an earlier test in the same process closed the default loop that raises, so the test is green alone and red on CI by
test order. This lint parses every ``tests/**/*.py`` (AST only, nothing is imported) and fails when such a call sits
in a plain ``def`` (a test, a fixture or a helper) without a ``loop=`` argument. A call inside an ``async def`` runs on
the running loop and is fine; a local stub named ``create_pool`` (``async def create_pool(*a, **k)``) is not asyncpg's.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"

POOL_CALLS = frozenset({"Pool", "create_pool"})


def _asyncpg_names(tree: ast.AST) -> tuple[set[str], set[str]]:
    """(module aliases of asyncpg / asyncpg.pool, bare names imported from them)."""
    modules, bare = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in ("asyncpg", "asyncpg.pool"):
                    modules.add(a.asname or a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module in ("asyncpg", "asyncpg.pool"):
            for a in node.names:
                if a.name in POOL_CALLS:
                    bare.add(a.asname or a.name)
    return modules, bare


def _is_pool_call(call: ast.Call, modules: set[str], bare: set[str]) -> bool:
    f = call.func
    if isinstance(f, ast.Name):
        return f.id in bare
    if isinstance(f, ast.Attribute) and f.attr in POOL_CALLS:
        v = f.value
        if isinstance(v, ast.Name):                                  # asyncpg.create_pool(...)
            return v.id in modules
        if isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name):   # asyncpg.pool.Pool(...)
            return v.attr == "pool" and v.value.id in modules
    return False


def findings(source: str, name: str = "<test>") -> list[str]:
    tree = ast.parse(source)
    modules, bare = _asyncpg_names(tree)
    if not modules and not bare:
        return []
    out: list[str] = []

    def visit(node: ast.AST, in_sync_def: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.AsyncFunctionDef):
                visit(child, False)
            elif isinstance(child, (ast.FunctionDef, ast.Lambda)):
                visit(child, True)
            else:
                if (in_sync_def and isinstance(child, ast.Call) and _is_pool_call(child, modules, bare)
                        and not any(k.arg == "loop" for k in child.keywords)):
                    out.append(f"{name}:{child.lineno}: asyncpg pool built in a sync function without loop=: pass "
                               "loop=asyncio.new_event_loop() (lesson S247, AA-859)")
                visit(child, in_sync_def)

    visit(tree, False)
    return out


def test_no_asyncpg_pool_in_a_sync_function_without_its_own_loop():
    bad = []
    for path in sorted(TESTS.rglob("*.py")):
        bad += findings(path.read_text(encoding="utf-8"), str(path.relative_to(ROOT)))
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("source", [
    "import asyncpg\ndef test_x():\n    pool = asyncpg.Pool('postgresql://a@b/c')\n",
    "import asyncpg\n@pytest.fixture\ndef pool():\n    return asyncpg.create_pool('dsn', min_size=0)\n",
    "from asyncpg import create_pool as cp\ndef helper():\n    return cp('dsn')\n",
    "import asyncpg.pool\ndef test_y():\n    asyncpg.pool.Pool('dsn')\n",
])
def test_refuses_a_sync_pool_without_loop(source):
    assert len(findings(source)) == 1


@pytest.mark.parametrize("source", [
    "import asyncio, asyncpg\ndef test_x():\n    asyncpg.Pool('dsn', loop=asyncio.new_event_loop())\n",
    "import asyncpg\nasync def test_x():\n    p = await asyncpg.create_pool('dsn')\n",
    "import asyncpg\ndef test_x():\n    async def go():\n        return await asyncpg.create_pool('dsn')\n",
    "def test_x():\n    async def create_pool(*a, **k):\n        return 1\n    create_pool('dsn')\n",
])
def test_passes_a_pool_with_its_own_loop_or_inside_a_coroutine(source):
    assert findings(source) == []
