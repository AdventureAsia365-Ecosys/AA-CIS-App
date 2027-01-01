"""AA-1390 (root ADR 0025 6.7, CIS 591) — the switch and the limits of the CIS relay: off when in doubt, clamped
limits, the bounds of the settings page equal to the clamps, administrator only."""
import asyncio

import pytest

from api.core import staff_authz as az
from api.services import workqueue_counts as wc
from api.services import workqueue_relay_settings as rs
from shared import settings

SEED = rs.RelayValues(enabled=True, fresh_s=60, stale_max_s=900, timeout_ms=2000, max_parallel=8)
LIMITS = {rs.RELAY_FRESH_S: rs._FRESH_S, rs.RELAY_STALE_MAX_S: rs._STALE_MAX_S, rs.RELAY_TIMEOUT_MS: rs._TIMEOUT_MS,
          rs.RELAY_MAX_PARALLEL: rs._MAX_PARALLEL}


@pytest.fixture
def stored(monkeypatch):
    """Admin values by key; a stored exception is raised. Others read their seeded value."""
    values: dict = {}

    async def aget(key, tenant_id=None):
        got = values.get(key, settings.definition(key).default_value)
        if isinstance(got, Exception):
            raise got
        return got

    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setattr(settings, "aget", aget)
    monkeypatch.setattr(settings, "installed", lambda: False)
    return values


def current() -> rs.RelayValues:
    return asyncio.run(rs.current())


def test_the_seeded_values(stored):
    assert current() == SEED


@pytest.mark.parametrize("value", [False, None, "true", 1, KeyError("gone")],
                         ids=["off", "none", "text", "one", "error"])
def test_only_a_real_true_turns_the_relay_on(stored, value):
    stored[rs.RELAY_ENABLED] = value
    assert current() == rs.RelayValues(False, 60, 900, 2000, 8)


def test_limits_are_clamped_and_an_unreadable_one_is_its_seed(stored):
    stored.update(dict.fromkeys(LIMITS, -5))
    assert current() == rs.RelayValues(True, 10, 0, 500, 1)
    stored.update(dict.fromkeys(LIMITS, 10**9))
    assert current() == rs.RelayValues(True, 300, 900, 3000, 32)
    for odd in ("many", None, True, float("inf"), RuntimeError("x")):
        stored.update(dict.fromkeys(LIMITS, odd))
        assert current() == SEED, odd


@pytest.mark.parametrize("loaded", [False, True])
def test_settings_never_read_from_the_database_are_off(stored, monkeypatch, loaded):
    async def ensure_loaded():
        return loaded

    monkeypatch.setattr(settings, "installed", lambda: True)
    monkeypatch.setattr(settings, "ensure_loaded", ensure_loaded)
    assert current().enabled is loaded


@pytest.mark.parametrize("environment", ["prod", "stg", ""])
def test_off_outside_dev_until_phase_b(stored, monkeypatch, environment):
    monkeypatch.setenv("ENVIRONMENT", environment)
    assert current().enabled is False
    monkeypatch.setattr(wc, "PHASE_B_LIVE", True)
    assert current().enabled is True


def test_the_settings_page_has_the_bounds_of_the_code_and_is_for_administrators():
    switch = settings.definition(rs.RELAY_ENABLED)
    assert (switch.value_type, switch.default_value, switch.approval) == ("bool", True, "single")
    for key, bounds in LIMITS.items():
        d = settings.definition(key)
        assert (d.min_value, d.max_value, d.default_value, d.approval) == (*bounds, "single"), key
    for role in az.ROLE_PERMS:
        assert az.has_perm(role, az.SETTINGS_WRITE) is (role == "admin"), role
