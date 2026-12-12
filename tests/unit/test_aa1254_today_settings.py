"""AA-1254 (CIS 531; AA-1406 CIS 540) — the ten Today wait-time settings as compiled from the migration seeds, and the
reader (api/services/today_settings.py): defaults, the fallback on a failed read or a bad value, no key for a watch
queue. No DB; invented failures."""
from __future__ import annotations

import pytest

from api.services import today_settings
from shared import settings

DEFAULTS = {
    "settings_to_approve": 48, "compliance_exceptions_to_approve": 72, "erasure_to_approve": 72,
    "review_waiting": 48, "supply_drafts": 72, "supply_no_description": 168, "aa_content_drafts": 72,
    "compliance_holds": 48, "ops_open_problems": 4, "content_to_publish": 48,
}


def test_each_key_is_compiled_from_the_531_and_540_seeds():
    assert today_settings.QUEUES == tuple(DEFAULTS)
    for queue, hours in DEFAULTS.items():
        key = today_settings.KEYS[queue]
        assert key == f"cis.today.sla_hours_{queue}"
        d = settings.definition(key)
        assert (d.app, d.area, d.value_type, d.unit, d.scope_kind) == ("cis", "today", "int", "hours", "platform")
        assert d.approval == "single" and not d.evidence_required and d.env_override is None and d.enforced, key
        assert (d.min_value, d.max_value) == (1, 720) and d.default_value == hours, key


def test_each_guide_explains_both_ways_in_english_and_vietnamese():
    for key in today_settings.KEYS.values():
        g = settings.guide(key)
        for lang in ("en", "vi"):
            assert set(g[lang]) == {"what", "raise", "lower", "when", "example"}, key
        assert "AA-" not in str(g) and "AA-" not in settings.definition(key).description, key


@pytest.mark.asyncio
async def test_sla_hours_answers_the_default_and_none_for_a_watch_queue():
    assert await today_settings.sla_hours("ops_open_problems") == 4
    assert await today_settings.sla_hours("supply_no_description") == 168
    for watch in ("review_held", "place_cards", "tours_without_cover", "no_such_queue"):
        assert await today_settings.sla_hours(watch) is None


@pytest.mark.asyncio
async def test_a_failed_read_falls_back_to_the_compiled_default(monkeypatch):
    async def broken(_key, _tenant=None):
        raise RuntimeError("db down")
    monkeypatch.setattr(today_settings.settings, "aget", broken)
    assert await today_settings.sla_hours("review_waiting") == 48


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [None, "soon", 0, -3])
async def test_a_value_that_is_not_a_positive_number_falls_back_to_the_default(monkeypatch, stored):
    async def value(_key, _tenant=None):
        return stored
    monkeypatch.setattr(today_settings.settings, "aget", value)
    assert await today_settings.sla_hours("compliance_holds") == 48


@pytest.mark.asyncio
async def test_a_stored_value_wins_over_the_default(monkeypatch):
    async def value(_key, _tenant=None):
        return 12
    monkeypatch.setattr(today_settings.settings, "aget", value)
    assert await today_settings.sla_hours("supply_drafts") == 12
