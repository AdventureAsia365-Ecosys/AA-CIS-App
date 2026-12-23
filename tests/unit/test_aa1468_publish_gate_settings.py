"""AA-1468 — the settings reader of the cheap publish gate: the seed equals the compiled definitions once the migration
is compiled, a broken read falls back to the default, and values are clamped to the seeded bounds."""
import pytest

from services.quality import publish_gate_settings as s
from shared import settings


def _compiled(key):
    try:
        return settings.definition(key)
    except Exception:  # noqa: BLE001 — a checkout without the migration
        return None


@pytest.mark.parametrize("key", list(s.ALL))
def test_the_seed_is_the_migration_row(key):
    d = _compiled(key)
    assert d is not None, "the settings seed ships in the same PR as its reader"
    assert (float(d.default_value), float(d.min_value), float(d.max_value)) == tuple(float(v) for v in s.SEED[key])
    # review fix: the day-oracle values carry decision D6 b and a share of 0 turns the sample off
    assert d.app == "cis" and d.enforced and d.approval == "maker_checker" and d.evidence_required


def test_a_failed_read_serves_the_default(monkeypatch):
    def boom(key, tenant_id=None):
        raise RuntimeError("settings store down")
    monkeypatch.setattr(settings, "get", boom)
    assert s.sample_pct() == 5
    assert s.precision_floor() == 0.7
    assert s.min_labels() == 30


def test_values_are_clamped_to_the_bounds(monkeypatch):
    values = {s.SAMPLE_PCT: 250, s.PRECISION_FLOOR: 0.1, s.MIN_LABELS: "bad"}
    monkeypatch.setattr(settings, "get", lambda key, tenant_id=None: values[key])
    assert s.sample_pct() == 100
    assert s.precision_floor() == 0.5
    assert s.min_labels() == 30
