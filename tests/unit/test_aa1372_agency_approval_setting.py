"""AA-1372 (CIS 521) — the agency approval switch ``cis.content.t2_requires_agency_approval`` as compiled from the
migration seed: a bool, on by default (the business owner's rule: an agency approves AI text in its own brand before
its site shows it), settable per agency (platform + tenant), no env override (the database policy behind
catalog.v_tenant_tour_v1 reads the value itself and cannot see an env var), enforced, with an EN + VI guide. No DB."""
from __future__ import annotations

from services.tenant_account import agency_approval_settings as aas
from shared import settings


def test_the_key_is_compiled_from_the_521_seed():
    d = settings.definition(aas.T2_REQUIRES_AGENCY_APPROVAL)
    assert d.app == "cis" and d.area == "content"
    assert d.value_type == "bool" and d.default_value is True
    assert d.scope_kind == "platform+tenant" and d.tenant_scoped
    assert d.env_override is None and d.enforced
    assert d.impact == "high" and d.approval == "single" and not d.evidence_required
    assert aas.ALL == (aas.T2_REQUIRES_AGENCY_APPROVAL,)


def test_the_default_is_served_with_no_stored_value():
    assert settings.READER.resolve(aas.T2_REQUIRES_AGENCY_APPROVAL).source in ("default", "env", "platform")
    assert settings.get(aas.T2_REQUIRES_AGENCY_APPROVAL) is True


def test_the_guide_explains_both_ways_in_english_and_vietnamese():
    g = settings.guide(aas.T2_REQUIRES_AGENCY_APPROVAL)
    for lang in ("en", "vi"):
        assert set(g[lang]) == {"what", "raise", "lower", "when", "example"}
    assert "Show on my site" in g["en"]["raise"]
    assert "AA-" not in str(g) and "AA-" not in settings.definition(aas.T2_REQUIRES_AGENCY_APPROVAL).description
