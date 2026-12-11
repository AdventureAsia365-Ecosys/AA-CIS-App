"""AA-1404 (CIS 537) — services/quality/review_settings.py names the policy assignee setting, and its seed equals the
compiled default (shared/settings/compiled_defaults.json, generated from the migration): an enum content_writer
(default) | platform_owner | none, single approval, enforced, area content."""
from services.quality import review_settings as rs
from shared import settings


def test_the_policy_assignee_key_and_its_seed_are_the_compiled_default():
    key = rs.POLICY_ASSIGNEE
    assert key == "cis.content.review.policy_assignee" and key not in rs.ALL and set(rs.POLICY_SEED) == {key}
    d = settings.definition(key)
    assert (d.default_value, d.min_value, d.max_value) == rs.POLICY_SEED[key] == ("content_writer", None, None)
    assert tuple(d.allowed_values) == rs.POLICY_ASSIGNEE_CHOICES == ("content_writer", "platform_owner", "none")
    assert (d.value_type, d.area, d.approval, d.enforced) == ("enum", "content", "single", True)


def test_the_content_preset_is_the_cis_532_preset():
    assert rs.CONTENT_PRESET == "content_b2b_desk"
