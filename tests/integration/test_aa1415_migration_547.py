"""AA-1415 (S314) — CIS 547: the match score setting of the Sheet reconcile page in shared.setting_definition (conftest
replays every migration), and the text of the backfill score setting, which the page reads too. Registered once; the row has the content-area shape (app
cis, platform scope, single approval, no evidence, no env override, enforced, a label and a complete EN + VI guide) and
equals the compiled default the reader serves; values within their bounds only; a re-run changes nothing. Runs in a
transaction that is rolled back; invented values only."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.ingestion import policy as P  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M547 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "547_aa1415_sheet_reconcile_setting.sql")
COMPILED = os.path.join(os.path.dirname(__file__), "..", "..", "shared", "settings", "compiled_defaults.json")
EXPECTED = {P.RECONCILE_MIN_SCORE_KEY: (0.75, 0.5, 1, "score", "numeric")}   # key: (default, min, max, unit, value_type)
INS = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
       "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of at least twenty characters', NULL) RETURNING id")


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


async def _refused(c, *args):
    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        async with c.transaction():
            await c.fetchval(INS, *args)


@pytest.mark.asyncio
async def test_547_setting_rows_are_the_compiled_defaults(conn):
    for key, (default, lo, hi, unit, vtype) in EXPECTED.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, unit, app, area, "
            "scope_kind, approval, evidence_required, env_override, enforced, value_type, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == default == d.default_value, key
        assert (row["lo"], row["hi"], row["unit"], row["value_type"]) == (float(lo), float(hi), unit, vtype), key
        assert (row["app"], row["area"], row["scope_kind"], row["approval"]) == ("cis", "content", "platform", "single")
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True, key
        assert row["guided"] is True and row["label"] == d.label, key


@pytest.mark.asyncio
async def test_547_backfill_score_text_names_the_page_that_reads_it_too(conn):
    """The row holds the compiled text (what Platform > Settings shows) and keeps its default and bounds."""
    row = await conn.fetchrow(
        "SELECT description, guide::text AS guide, default_value::text AS d, min_value::float AS lo, "
        "max_value::float AS hi FROM shared.setting_definition WHERE key = $1", P.BACKFILL_MIN_SCORE_KEY)
    with open(COMPILED, encoding="utf-8") as fh:
        (compiled,) = [d for d in json.load(fh)["definitions"] if d["key"] == P.BACKFILL_MIN_SCORE_KEY]
    assert row["description"] == compiled["description"] and "Sheet reconcile page" in row["description"]
    guide = json.loads(row["guide"])
    assert guide == compiled["guide"]
    for lang, page in (("en", "Sheet reconcile page"), ("vi", "trang Đối chiếu sheet")):
        for part in ("what", "raise", "lower"):
            assert page.lower() in guide[lang][part].lower(), (lang, part)
    assert (json.loads(row["d"]), row["lo"], row["hi"]) == (0.95, 0.5, 1.0)


@pytest.mark.asyncio
async def test_a_value_must_stay_within_its_bounds(conn):
    await _refused(conn, P.RECONCILE_MIN_SCORE_KEY, "0.4")
    await _refused(conn, P.RECONCILE_MIN_SCORE_KEY, "1.1")
    assert await conn.fetchval(INS, P.RECONCILE_MIN_SCORE_KEY, "0.8") is not None


@pytest.mark.asyncio
async def test_547_registered_and_rerun_changes_nothing(conn):
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '547'") == 1
    body = open(M547, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '547'") == 1
