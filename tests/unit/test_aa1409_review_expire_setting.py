"""AA-1409 (CIS 536) — services/quality/review_settings.py names the expire setting, and its seed equals the compiled
default (shared/settings/compiled_defaults.json, generated from the migration): an int in days, 0-90, default 0 (off,
a dry run), single approval, enforced, area content."""
from services.quality import review_settings as rs
from shared import settings


def test_the_expire_key_and_its_seed_are_the_compiled_default():
    key = rs.EXPIRE_LIVE_DAYS
    assert key == "cis.content.review.expire_live_days" and key not in rs.ALL and set(rs.EXPIRE_SEED) == {key}
    d = settings.definition(key)
    assert (d.default_value, d.min_value, d.max_value) == rs.EXPIRE_SEED[key] == (0, 0, 90)
    assert (d.value_type, d.unit, d.area, d.approval, d.enforced) == ("int", "days", "content", "single", True)
