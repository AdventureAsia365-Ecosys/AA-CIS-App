"""S298 (S297 UI evidence F2) — CIS 499: no issue id in the Platform › Settings and Plans text (conftest replays every
migration). Registered; every edited setting equals the compiled default the reader serves; no setting label,
description or guide and no plan feature description names an issue id; the two feature descriptions are plain words;
values, defaults and approval rules are unchanged; a re-run changes nothing; the post-checks refuse a misspelt key and
a description that still names an id. Runs in a transaction that is rolled back; invented values only."""
import json
import os
import pathlib
import re
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M499 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "499_s298_descriptions_without_issue_ids.sql")
EDIT_RE = re.compile(r"\$edit\$(.*?)\$edit\$", re.DOTALL)
ISSUE_ID = re.compile(r"(?<![A-Za-z0-9])AA-\d+")
FEATURES = ("crm.ai_budget_usd_monthly", "ai.budget_addon_usd_monthly")


def _text() -> str:
    return pathlib.Path(M499).read_text(encoding="utf-8")


def _body() -> str:
    return _text().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]


def _block() -> list[dict]:
    return json.loads(EDIT_RE.search(_text()).group(1))


def _edited_later() -> set:
    """Keys whose description / guide a later file changes (a settings-guide or settings-edit block after 499, e.g. CIS
    504 on cis.ops.status_history_days): the later file owns their text, so the full replay ends on it and a replay of
    499 alone puts 499's text back on them (the test_aa1096_migration_424 rule)."""
    from scripts.settings import gen_compiled_defaults as gen
    keys: set = set()
    for path in sorted(gen.MIGRATIONS.glob("*.sql")):
        m = gen.FILE_RE.match(path.name)
        if not m or int(m.group(1)) <= 499:
            continue
        text = path.read_text(encoding="utf-8")
        for block in gen.GUIDE_RE.findall(text) + gen.EDIT_RE.findall(text):
            keys |= {r["key"] for r in json.loads(block)}
    return keys


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


@pytest.mark.asyncio
async def test_499_registered_and_rows_are_the_compiled_defaults(conn):
    assert await conn.fetchval("SELECT version AS ok FROM shared.schema_versions WHERE version = '499'") == "499"
    block = _block()
    assert len(block) == 79 and all(set(r) == {"key", "description"} for r in block)
    rows = {r["key"]: r["description"] for r in await conn.fetch(
        "SELECT key, description FROM shared.setting_definition WHERE key = ANY($1::text[])", [r["key"] for r in block])}
    later = _edited_later()
    for r in block:
        assert rows[r["key"]] == settings.definition(r["key"]).description, r["key"]
        if r["key"] not in later:
            assert rows[r["key"]] == r["description"], r["key"]


@pytest.mark.asyncio
async def test_no_issue_id_in_any_setting_or_feature_text(conn):
    hits = []
    for r in await conn.fetch("SELECT key, label, description, guide::text AS g FROM shared.setting_definition"):
        for field in ("label", "description", "g"):
            if r[field] and ISSUE_ID.search(r[field]):
                hits.append(f"setting {r['key']} {field}")
    for r in await conn.fetch("SELECT feature_key, description FROM shared.entitlement_feature"):
        if ISSUE_ID.search(r["description"] or ""):
            hits.append(f"feature {r['feature_key']}")
    assert not hits, hits


@pytest.mark.asyncio
async def test_feature_descriptions_are_plain_words(conn):
    rows = {r["feature_key"]: r for r in await conn.fetch(
        "SELECT feature_key, description, product, value_kind, unit FROM shared.entitlement_feature "
        "WHERE feature_key = ANY($1::text[])", list(FEATURES))}
    assert set(rows) == set(FEATURES)
    for key, r in rows.items():
        text = r["description"]
        assert not re.search(r"CIS \d{3}|crm_entitlement_pull|AA-Partner", text), key
        assert 1 <= len(text) <= 500
    assert (rows["crm.ai_budget_usd_monthly"]["product"], rows["crm.ai_budget_usd_monthly"]["unit"]) == ("crm",
                                                                                                         "usd_month")


@pytest.mark.asyncio
async def test_values_and_rules_unchanged(conn):
    """Only the text moves: the compiled default of every edited key still carries its seeded value and rules."""
    for r in _block():
        row = await conn.fetchrow("SELECT default_value::text AS d, approval, impact, enforced FROM "
                                  "shared.setting_definition WHERE key = $1", r["key"])
        d = settings.definition(r["key"])
        assert json.loads(row["d"]) == d.default_value and row["approval"] == d.approval, r["key"]
        assert (row["impact"], row["enforced"]) == (d.impact, d.enforced), r["key"]


@pytest.mark.asyncio
async def test_rerun_changes_nothing(conn):
    sql = ("SELECT key, description FROM shared.setting_definition WHERE NOT key = ANY($1::text[]) UNION ALL "
           "SELECT feature_key, description FROM shared.entitlement_feature ORDER BY 1")
    later = sorted(_edited_later())
    before = await conn.fetch(sql, later)
    await conn.execute(_body())
    assert [tuple(r) for r in before] == [tuple(r) for r in await conn.fetch(sql, later)]


@pytest.mark.asyncio
async def test_the_post_check_refuses_a_misspelt_key(conn):
    first = _block()[0]["key"]
    body = _body().replace(f'{{"key": "{first}"', '{"key": "cis.zz_misspelt_key"', 1)
    with pytest.raises(asyncpg.RaiseError, match="CIS 499: no definition or not edited"):
        await conn.execute(body)


@pytest.mark.asyncio
async def test_the_post_check_refuses_a_remaining_issue_id(conn):
    await conn.execute("UPDATE shared.entitlement_feature SET description = 'Invented text (AA-1) for the guard' "
                       "WHERE feature_key = 'tp.embed'")
    with pytest.raises(asyncpg.RaiseError, match="CIS 499: a description still names an issue id: tp.embed"):
        await conn.execute(_body())
