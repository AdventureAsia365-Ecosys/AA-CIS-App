"""AA-1402 part B — the settings reader of the weekly place card sample: the seed equals the compiled definitions once
the migration is compiled, a broken read falls back to the default, and values are clamped to the seeded bounds."""
import pytest

from services.acp_shared import place_card_sample_settings as s
from shared import settings


def _compiled(key):
    try:
        return settings.definition(key)
    except Exception:  # noqa: BLE001 — a checkout without the migration
        return None


@pytest.mark.parametrize("key", list(s.ALL))
def test_the_seed_is_the_migration_row(key):
    d = _compiled(key)
    if d is None:
        pytest.skip("not compiled in this checkout (the code PR before the migration PR merges)")
    assert (d.default_value, d.min_value, d.max_value) == s.SEED[key]
    assert d.app == "cis" and d.area == "content" and d.enforced


def test_a_failed_read_serves_the_default(monkeypatch):
    def boom(key, tenant_id=None):
        raise RuntimeError("settings store down")
    monkeypatch.setattr(settings, "get", boom)
    assert s.enabled() is True
    assert s.size_per_week() == 10
    assert s.rebuild_error_pct() == 3
    assert s.min_n() == 30 and s.window_days() == 182 and s.new_card_days() == 7 and s.thin_max_facts() == 2


def test_values_are_clamped_to_the_bounds(monkeypatch):
    values = {s.SIZE_PER_WEEK: 5000, s.REBUILD_ERROR_PCT: 0.01, s.MIN_N: 1, s.WINDOW_DAYS: "bad"}
    monkeypatch.setattr(settings, "get", lambda key, tenant_id=None: values.get(key, s.SEED[key][0]))
    assert s.size_per_week() == 100
    assert s.rebuild_error_pct() == 0.5
    assert s.min_n() == 5
    assert s.window_days() == 182
    snap = s.snapshot()
    assert snap["size_per_week"] == 100 and set(snap) == {"size_per_week", "rebuild_error_pct", "min_n",
                                                          "window_days", "new_card_days", "thin_max_facts"}
