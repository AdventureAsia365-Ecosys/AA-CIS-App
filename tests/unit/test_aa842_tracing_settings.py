"""AA-842 (CIS 535) — the AI gateway tracing switches as compiled from the migration seed, and the reader
(shared/llm_client/tracing_settings.py): off by default, the pilot stage list, prefix entries, the sample bounds, and
"off" on any read problem. No DB; invented stage names and failures."""
from __future__ import annotations

import pytest

from shared import settings
from shared.llm_client import tracing_settings as ts

SHAPE = {
    ts.ENABLED: ("bool", None, None, False),
    ts.STAGES: ("list", None, None, ["s1_*", "ops_assist"]),
    ts.SAMPLE_PCT: ("pct", 0, 100, 100),
}


def test_each_key_is_compiled_from_the_535_seed():
    assert ts.KEYS == (ts.ENABLED, ts.STAGES, ts.SAMPLE_PCT)
    for key, (vtype, lo, hi, default) in SHAPE.items():
        d = settings.definition(key)
        assert (d.app, d.area, d.value_type, d.scope_kind) == ("cis", "ai", vtype, "platform"), key
        assert d.approval == "maker_checker" and not d.evidence_required and d.env_override is None, key
        assert d.enforced and d.cache_s == 30, key
        assert (d.min_value, d.max_value) == (lo, hi) and d.default_value == default, key


def test_each_guide_explains_both_ways_in_english_and_vietnamese():
    for key in ts.KEYS:
        g = settings.guide(key)
        for lang in ("en", "vi"):
            assert set(g[lang]) == {"what", "raise", "lower", "when", "example"}, key
        assert g["en"]["example"].startswith("With the default"), key
        assert "AA-" not in str(g) and "AA-" not in settings.definition(key).description, key


def test_the_compiled_default_is_off():
    assert ts.policy() == ts.OFF
    assert not ts.policy().allows("s1_generate")


def _values(monkeypatch, values: dict) -> None:
    monkeypatch.setattr(ts, "_read", lambda key: values[key])


def test_on_with_the_pilot_list(monkeypatch):
    _values(monkeypatch, {ts.ENABLED: True, ts.STAGES: ["s1_*", "ops_assist"], ts.SAMPLE_PCT: 100})
    p = ts.policy()
    assert p.enabled and p.sample_pct == 100.0
    for stage in ("s1_generate", "s1_judge", "ops_assist"):
        assert p.allows(stage), stage
    for stage in ("t9_write", "ops_assist_extra", "s2_generate", "", None):
        assert not p.allows(stage), stage


def test_a_bare_star_or_blank_entry_matches_nothing(monkeypatch):
    _values(monkeypatch, {ts.ENABLED: True, ts.STAGES: ["*", "  ", 7, "t9_write"], ts.SAMPLE_PCT: 50})
    p = ts.policy()
    assert p.stages == ("*", "t9_write")
    assert p.allows("t9_write") and not p.allows("s1_generate")


def test_an_empty_list_traces_nothing(monkeypatch):
    _values(monkeypatch, {ts.ENABLED: True, ts.STAGES: [], ts.SAMPLE_PCT: 100})
    assert not ts.policy().allows("s1_generate")


@pytest.mark.parametrize("raw,expected", [(-5, 0.0), (0, 0.0), (37.5, 37.5), (100, 100.0), (250, 100.0)])
def test_the_sample_share_stays_within_0_and_100(monkeypatch, raw, expected):
    _values(monkeypatch, {ts.ENABLED: True, ts.STAGES: ["s1_*"], ts.SAMPLE_PCT: raw})
    assert ts.policy().sample_pct == expected


def test_switch_off_reads_nothing_else(monkeypatch):
    seen = []

    def read(key):
        seen.append(key)
        return False
    monkeypatch.setattr(ts, "_read", read)
    assert ts.policy() == ts.OFF and seen == [ts.ENABLED]


def test_a_failed_read_or_an_unknown_key_is_off(monkeypatch):
    def broken(key):
        raise KeyError(f"unknown setting {key!r} (not in the compiled defaults)")
    monkeypatch.setattr(ts, "_read", broken)
    assert ts.policy() == ts.OFF


def test_a_non_bool_switch_is_off(monkeypatch):
    _values(monkeypatch, {ts.ENABLED: "true", ts.STAGES: ["s1_*"], ts.SAMPLE_PCT: 100})
    assert ts.policy() == ts.OFF
