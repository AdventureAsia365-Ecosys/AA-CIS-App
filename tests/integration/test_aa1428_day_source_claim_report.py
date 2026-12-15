"""AA-1428 — the query of the read-only dry run (scripts/aa1428/day_source_claim_report.py) runs on the live schema
(every column it names exists and casts) in a read-only session, and its rows feed the report."""
import os
import sys

import asyncpg
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from scripts.aa1428 import day_source_claim_report as rep  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"


@pytest.mark.asyncio
async def test_the_active_tours_query_runs_read_only_and_feeds_the_report():
    conn = await asyncpg.connect(DSN, server_settings={"default_transaction_read_only": "on"})
    try:
        rows = [dict(r) for r in await conn.fetch(rep.ACTIVE_SQL)]
        types = await conn.prepare(rep.ACTIVE_SQL)
        names = [a.name for a in types.get_attributes()]
    finally:
        await conn.close()
    assert names == ["tour_id", "aa_name", "country", "written", "source"]
    _lines, counts = rep.evaluate(rows, rep.load_modules())
    assert counts["active_tours"] == len(rows)
