"""AA-1347 — the shape of tripplanner.shared_trip.wording: the admin refuses what TripPlanner would refuse when it
reads the value (AA-TripPlanner-Web backend/tests/test_aa1347_shared_trip_wording.py holds the reader's side). No DB."""
import pytest

from api.services import settings_registry
from api.services.tp_shared_trip_setting import KEY, MAX_CHARS
from shared import settings

DEFAULT = settings.definition(KEY).default_value


def _with(**lines):
    return {**DEFAULT, **lines}


def test_the_seeded_default_fits_its_own_shape():
    assert set(DEFAULT) == set(MAX_CHARS)
    assert settings_registry.shape_problem(KEY, DEFAULT) is None


@pytest.mark.parametrize("name,size", sorted(MAX_CHARS.items()))
def test_each_line_has_its_own_length(name, size):
    assert settings_registry.shape_problem(KEY, _with(**{name: "x" * size})) is None
    assert str(size) in settings_registry.shape_problem(KEY, _with(**{name: "x" * (size + 1)}))


@pytest.mark.parametrize("value,why", [
    (None, "exactly these lines"),
    ([], "exactly these lines"),
    ({k: v for k, v in DEFAULT.items() if k != "own_note"}, "exactly these lines"),
    (_with(extra="x"), "exactly these lines"),
    (_with(own_action="  "), "own_action must be a text"),
    (_with(own_action=3), "own_action must be a text"),
    (_with(agency_note="two\nlines"), "agency_note must be one line"),
    (_with(agency_action="Contact {tenant}"), "agency_action may hold no placeholder but"),
    (_with(own_action="Contact {agency}"), "own_action may hold no placeholder"),
    (_with(agency_note="Ask Adventure  Asia"), "agency_note must not name Adventure Asia"),
])
def test_a_broken_value_is_refused_with_the_line_named(value, why):
    assert why in settings_registry.shape_problem(KEY, value)


def test_a_proposal_of_a_broken_value_is_a_422():
    with pytest.raises(settings_registry.SettingsError) as e:
        settings_registry._check_value(settings.definition(KEY), _with(own_note=""))
    assert e.value.args and "own_note" in str(e.value)
