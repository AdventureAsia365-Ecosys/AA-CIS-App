"""AA-1279 (CIS 524) — the six settings of the nightly LLM cost reconciliation as compiled from the migration seed, and
the shape check / parse of the payer-change key (services/llm_cost/reconcile_settings.py). No DB; invented values."""
from __future__ import annotations

from datetime import date

import pytest

from services.llm_cost import reconcile_settings as rs
from shared import settings

EXPECTED = {
    rs.TOLERANCE_PCT: ("pct", 5, 0, 100, "medium"),
    rs.NOISE_FLOOR_USD: ("usd", 0.01, 0, 10, "medium"),
    rs.RATIO_LIMIT: ("numeric", 2, 1.5, 100, "medium"),
    rs.RATIO_FLOOR_USD: ("usd", 0.0005, 0, 10, "medium"),
    rs.NIGHTLY_DAYS: ("int", 7, 1, 31, "low"),
    rs.VIEW_CHANGES: ("json", None, None, None, "low"),
}


def test_each_key_is_compiled_from_the_524_seed():
    assert rs.ALL == tuple(EXPECTED)
    for key, (vtype, default, lo, hi, impact) in EXPECTED.items():
        d = settings.definition(key)
        assert (d.app, d.area, d.value_type, d.scope_kind) == ("cis", "spend", vtype, "platform"), key
        assert d.approval == "single" and not d.evidence_required and d.env_override is None and d.enforced
        assert d.impact == impact
        if default is not None:
            assert d.default_value == default and settings.get(key) == default
            assert (d.min_value, d.max_value) == (lo, hi)


def test_the_view_change_default_passes_its_shape_check():
    default = settings.get(rs.VIEW_CHANGES)
    assert rs.value_problem(default) is None
    parsed = rs.parse_view_changes(default)
    assert parsed["acc3"] == (date(2026, 11, 11), 7)
    assert parsed["acc2"] == (date(2026, 12, 1), None)


@pytest.mark.parametrize("value, fragment", [
    ([], "JSON object"),
    ({"Bad Key": {"changed_on": "2026-01-02"}}, "connection key"),
    ({"zz-one": {"when": "2026-01-02"}}, "changed_on"),
    ({"zz-one": {"changed_on": "2026-13-40"}}, "date"),
    ({"zz-one": {"changed_on": 20260102}}, "date"),
    ({"zz-one": {"changed_on": "2026-01-02", "trust_after_days": -1}}, "trust_after_days"),
    ({"zz-one": {"changed_on": "2026-01-02", "trust_after_days": True}}, "trust_after_days"),
    ({"zz-one": {"changed_on": "2026-01-02", "extra": 1}}, "changed_on"),
])
def test_a_broken_view_change_value_is_refused(value, fragment):
    problem = rs.value_problem(value)
    assert problem and fragment in problem


def test_the_parse_skips_broken_entries():
    value = {"zz-one": {"changed_on": "2026-01-02"}, "zz-two": {"changed_on": "nope"},
             "zz-three": {"changed_on": "2026-02-03", "trust_after_days": 5}}
    assert rs.parse_view_changes(value) == {"zz-one": (date(2026, 1, 2), None), "zz-three": (date(2026, 2, 3), 5)}
    assert rs.parse_view_changes(None) == {} and rs.parse_view_changes([1]) == {}


def test_each_guide_explains_both_ways_in_english_and_vietnamese():
    for key in rs.ALL:
        g = settings.guide(key)
        for lang in ("en", "vi"):
            assert set(g[lang]) == {"what", "raise", "lower", "when", "example"}
        assert "AA-" not in str(g) and "AA-" not in settings.definition(key).description
