"""AA-1428 — the per-field stale check of a draft save (services/content_generation/tour_draft.py) and who may ask for the
plan of a cut (POST /admin/review-queue/{id}/sentences/plan): a preview for the roles that write content, nobody else.
Invented tour text only."""
from __future__ import annotations

import pytest

from api.core.staff_authz import ROLE_PERMS, denial_reason, principal_from_role
from services.content_generation import tour_draft as td

STORED = {"aa_name": "Quillmoor Coast", "aa_summary": "A gentle walk.", "aa_highlights": ["Falls", "Wharf"],
          "seo_meta": None}
SHAS = {f: td.field_sha(v) for f, v in STORED.items()}
PLAN = "/admin/review-queue/{review_id}/sentences/plan"


def test_a_field_nobody_touched_is_saved():
    assert td.stale_fields(STORED, {"aa_summary": "A calm walk.", "aa_highlights": ["Falls"]}, SHAS) == []


def test_only_the_field_both_changed_is_refused_with_the_other_text():
    now = {**STORED, "aa_summary": "A steep walk.", "aa_name": "Quillmoor Cliffs"}
    sent = {"aa_summary": "A calm walk.", "aa_highlights": ["Falls"]}
    assert td.stale_fields(now, sent, SHAS) == [{"field": "aa_summary", "current": "A steep walk."}]


def test_the_same_edit_twice_and_a_save_without_hashes_are_not_refused():
    now = {**STORED, "aa_summary": "A calm walk."}
    assert td.stale_fields(now, {"aa_summary": "A calm walk."}, SHAS) == []
    assert td.stale_fields(now, {"aa_summary": "Another walk."}, {}) == []
    assert td.stale_fields(now, {"aa_summary": "Another walk."}, None) == []


def test_a_list_and_an_empty_field_have_a_stable_hash():
    assert td.field_sha(["Falls", "Wharf"]) == SHAS["aa_highlights"] != td.field_sha(["Wharf", "Falls"])
    assert td.field_sha(None) != td.field_sha("")


@pytest.mark.parametrize("role", sorted(ROLE_PERMS))
def test_the_plan_is_for_the_roles_that_write_content(role):
    refused = denial_reason(principal_from_role(role), "POST", PLAN) is not None
    assert refused is ("content.write" not in ROLE_PERMS[role])
