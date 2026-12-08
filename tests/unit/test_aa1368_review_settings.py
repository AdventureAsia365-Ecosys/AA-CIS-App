"""AA-1368 (CIS 533) — services/quality/review_settings.py names exactly the five CIS 533 settings, and its seed
equals the compiled defaults (shared/settings/compiled_defaults.json, generated from the migration)."""
from services.quality import review_settings as rs
from shared import settings


def test_the_module_names_the_533_settings_and_the_seed_is_the_compiled_default():
    assert len(set(rs.ALL)) == 5 and set(rs.SEED) == set(rs.ALL)
    for key in rs.ALL:
        assert key.startswith("cis.content.review."), key
        d = settings.definition(key)
        assert d.default_value == rs.SEED[key][0], key
        assert (d.min_value, d.max_value) == rs.SEED[key][1:], key
    assert tuple(settings.definition(rs.DEFAULT_REVIEWER).allowed_values) == rs.REVIEWER_CHOICES
