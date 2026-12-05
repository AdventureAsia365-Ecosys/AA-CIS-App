"""AA-1377 (CIS 523) — the settings of the human-attest publish as compiled from the migration seed.

``cis.content.human_attest_publish``: a bool, on by default (tech lead approved option A of the S304 Review Queue
decision). ``cis.content.human_attest_confirm_codes``: the list of findings a tick may clear, default all three, and
elephant riding is never one of its values (the policy is always a tick). Both platform scope, maker-checker, no env
override (read in the publish transaction), enforced, with an EN + VI guide and no issue id in the copy. No DB."""
from __future__ import annotations

from services.quality import human_attest_settings as has
from shared import settings


def test_the_switch_is_compiled_from_the_523_seed():
    d = settings.definition(has.HUMAN_ATTEST_PUBLISH)
    assert d.app == "cis" and d.area == "content"
    assert d.value_type == "bool" and d.default_value is True
    assert d.scope_kind == "platform" and not d.tenant_scoped
    assert d.env_override is None and d.enforced
    assert d.impact == "high" and d.approval == "maker_checker" and not d.evidence_required
    assert has.ALL == (has.HUMAN_ATTEST_PUBLISH, has.HUMAN_ATTEST_CONFIRM_CODES)


def test_the_confirm_list_is_compiled_from_the_523_seed():
    d = settings.definition(has.HUMAN_ATTEST_CONFIRM_CODES)
    assert d.app == "cis" and d.area == "content" and d.value_type == "list"
    assert tuple(d.allowed_values) == has.CONFIRMABLE
    assert tuple(d.default_value) == has.CONFIRMABLE
    assert "elephant_riding" not in d.allowed_values
    assert d.scope_kind == "platform" and d.env_override is None and d.enforced
    assert d.impact == "high" and d.approval == "maker_checker"
    assert settings.validate(d, ["forbidden_word"]) is None
    assert settings.validate(d, []) is None
    assert settings.validate(d, ["elephant_riding"]) is not None


def test_the_defaults_are_served_with_no_stored_value():
    assert settings.get(has.HUMAN_ATTEST_PUBLISH) is True
    assert tuple(settings.get(has.HUMAN_ATTEST_CONFIRM_CODES)) == has.CONFIRMABLE


def test_each_guide_explains_both_ways_in_english_and_vietnamese():
    for key in has.ALL:
        g = settings.guide(key)
        for lang in ("en", "vi"):
            assert set(g[lang]) == {"what", "raise", "lower", "when", "example"}
        assert "Publish to Master" in g["en"]["raise"] + g["en"]["lower"]
        assert "AA-" not in str(g) and "AA-" not in settings.definition(key).description
