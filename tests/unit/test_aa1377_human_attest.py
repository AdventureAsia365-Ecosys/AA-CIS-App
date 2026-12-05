"""AA-1377 (S305) — services/quality/human_attest.py: the one human-edit rule of the publish routes.

1. text_sha is stable whatever shape the driver returns (JSONB columns as text or parsed) and changes with any text;
2. cleared: an unedited version passes; a passing re-validation passes; an attestation passes only while the switch is
   on AND its hash still covers the text; a stale or missing attestation does not;
3. attest_on reads the switch in the caller's transaction: no value → the compiled default, a stored false → off, a
   non-boolean or a read error → off (fail closed), no settings table → the default;
4. cleared_in reads the switch only when it decides;
5. confirmable reads cis.content.human_attest_confirm_codes the same way: no value → the compiled default, a stored
   list → its allowed items in a fixed order, a non-list or a read error → () (fail closed: every such finding blocks).
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest

from services.quality import human_attest as ha

ROW = {"aa_name": "Quillmoor Coast Walk", "aa_subtitle": "Ferns and ridges", "aa_summary": "A gentle walk.",
       "aa_description": None, "aa_highlights": ["Fern gullies", "Ridge views", "Island trails"],
       "aa_itineraries": "Day 1 — Arrive\nMeet at the Brindle Inn.", "mobile_card_text": "Ferns.",
       "seo_title": "Quillmoor Coast Walk", "seo_meta": "Walk the Quillmoor coast.", "seo_keywords_used": ["walk"],
       "og_tags": {}}


def test_text_sha_ignores_the_driver_shape_and_follows_the_text():
    as_text = {**ROW, "aa_highlights": json.dumps(ROW["aa_highlights"]), "seo_keywords_used": '["walk"]',
               "og_tags": "{}"}
    assert ha.text_sha(ROW) == ha.text_sha(as_text)
    assert ha.text_sha(ROW) != ha.text_sha({**ROW, "aa_itineraries": ROW["aa_itineraries"] + "!"})
    assert len(ha.text_sha(ROW)) == 64


def _attested(row, **over):
    s = ha.stamp(actor="admin:x", fields=row, confirmed=["FORBIDDEN_WORD", "FORBIDDEN_WORD"], review_id="r",
                 base_version_num=3)
    return {**row, "human_edited": True, "revalidate_passed": None, "metadata": json.dumps({"human_attest": s}),
            **over}


def test_the_stamp_records_who_what_and_never_the_ai_verdict():
    s = ha.stamp(actor="admin:x", fields=ROW, confirmed=["B", "A", "A"], review_id=None, base_version_num=2)
    assert s["by"] == "admin:x" and s["confirmed"] == ["A", "B"] and s["text_sha"] == ha.text_sha(ROW)
    assert "revalidate_passed" not in s


def test_cleared():
    assert ha.cleared({**ROW, "human_edited": False}, attest_on=False)
    assert ha.cleared({**ROW, "human_edited": True, "revalidate_passed": True}, attest_on=False)
    assert not ha.cleared({**ROW, "human_edited": True, "revalidate_passed": None, "metadata": {}}, attest_on=True)
    row = _attested(ROW)
    assert ha.cleared(row, attest_on=True)
    assert not ha.cleared(row, attest_on=False)                        # switch off: re-validation again
    assert not ha.cleared({**row, "seo_title": "Changed"}, attest_on=True)   # edited after the attestation
    assert not ha.cleared({**row, "revalidate_passed": False, "metadata": "{}"}, attest_on=True)


class _Conn:
    def __init__(self, row=None, error=None, key="cis.content.human_attest_publish"):
        self.row, self.error, self.reads, self.key = row, error, 0, key

    @asynccontextmanager
    async def _tx(self):
        yield

    def transaction(self):
        return self._tx()

    async def fetchrow(self, _sql, key):
        assert key == self.key
        self.reads += 1
        if self.error:
            raise self.error
        return self.row


class UndefinedTableError(Exception):
    pass


@pytest.mark.asyncio
@pytest.mark.parametrize("row,error,default,expected", [
    (None, None, True, True),
    (None, None, False, False),
    ({"value_text": "false"}, None, True, False),
    ({"value_text": "true"}, None, False, True),
    ({"value_text": '"yes"'}, None, True, False),
    ({"value_text": "not json"}, None, True, False),
    (None, RuntimeError("down"), True, False),
    (None, UndefinedTableError("no table"), True, True),
])
async def test_attest_on(row, error, default, expected):
    with patch.object(ha, "_default", return_value=default):
        assert await ha.attest_on(_Conn(row, error)) is expected


@pytest.mark.asyncio
async def test_cleared_in_reads_the_switch_only_when_it_decides():
    conn = _Conn({"value_text": "true"})
    assert await ha.cleared_in(conn, {**ROW, "human_edited": False})
    assert await ha.cleared_in(conn, {**ROW, "human_edited": True, "revalidate_passed": True})
    assert conn.reads == 0
    assert await ha.cleared_in(conn, _attested(ROW))
    assert conn.reads == 1


CODES_KEY = "cis.content.human_attest_confirm_codes"


@pytest.mark.asyncio
@pytest.mark.parametrize("row,error,default,expected", [
    (None, None, ["forbidden_word", "meal_claim_unbacked", "clock_time_unbacked"],
     ("forbidden_word", "meal_claim_unbacked", "clock_time_unbacked")),
    (None, None, None, ()),
    ({"value_text": '["clock_time_unbacked", "forbidden_word"]'}, None, None, ("forbidden_word", "clock_time_unbacked")),
    ({"value_text": "[]"}, None, None, ()),
    ({"value_text": '["elephant_riding", "meal_claim_unbacked"]'}, None, None, ("meal_claim_unbacked",)),
    ({"value_text": "true"}, None, None, ()),
    ({"value_text": "not json"}, None, None, ()),
    (None, RuntimeError("down"), None, ()),
    (None, UndefinedTableError("no table"), ["forbidden_word"], ("forbidden_word",)),
])
async def test_confirmable(row, error, default, expected):
    with patch.object(ha, "_default", return_value=default):
        assert await ha.confirmable(_Conn(row, error, key=CODES_KEY)) == expected
