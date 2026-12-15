"""AA-1410 (S313) — CIS 543: the guide of the automatic publishing switch of a custom staff role's rewrites reads the
right way round (conftest replays every migration). For a choice setting the page shows ``raise`` under "The stricter
choice" and ``lower`` under "The looser choice": after 543 ``raise`` speaks of off and ``lower`` of on, in English and
Vietnamese, and the row equals the compiled default the page serves. Registered once; a re-run changes nothing. Runs
in a transaction that is rolled back."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.content_generation import s1_custom_role_settings as s1_keys  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M543 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "543_aa1410_auto_publish_guide_direction.sql")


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


async def _guide(c) -> dict:
    return json.loads(await c.fetchval("SELECT guide::text AS g FROM shared.setting_definition WHERE key = $1",
                                       s1_keys.AUTO_PUBLISH))


@pytest.mark.asyncio
async def test_543_the_stricter_part_is_off_and_the_looser_part_is_on(conn):
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '543'") == 1
    guide = await _guide(conn)
    assert guide["en"]["raise"].startswith("Off, the stricter choice")
    assert guide["en"]["lower"].startswith("On, the looser choice")
    assert "second administrator" in guide["en"]["lower"] and "second administrator" not in guide["en"]["raise"]
    assert guide["vi"]["raise"].startswith("Off, lựa chọn chặt hơn")
    assert guide["vi"]["lower"].startswith("On, lựa chọn nới hơn")
    assert guide["en"]["example"].startswith("With the default of shadow")
    assert await conn.fetchval("SELECT shared.setting_guide_complete(guide) AS ok FROM shared.setting_definition "
                               "WHERE key = $1", s1_keys.AUTO_PUBLISH) is True
    assert guide == settings.guide(s1_keys.AUTO_PUBLISH)


@pytest.mark.asyncio
async def test_543_rerun_changes_nothing(conn):
    body = open(M543, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await _guide(conn)
    await conn.execute(body)
    assert await _guide(conn) == before
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '543'") == 1
