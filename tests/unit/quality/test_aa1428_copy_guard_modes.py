"""AA-1428 — the modes of the two copy checks of a catalogue tour: quality keys, the reader's defaults are the seeded
ones, and a setting that cannot be read (or holds an unknown value) is the seeded default. No DB."""
import pytest

from services.quality import copy_guard_modes as cgm
from services.quality import settings_keys as sk
from shared import settings
from tests.unit.settings_serve import serve

READERS = {cgm.SOURCE_WORDING_KEY: cgm.source_wording_mode, cgm.MEAL_PROMISE_KEY: cgm.meal_promise_mode}


def test_the_reader_names_the_quality_keys():
    assert tuple(READERS) == tuple(cgm.MODES) == sk.A1_COPY_CHECKS


@pytest.mark.parametrize("key", sk.A1_COPY_CHECKS)
def test_the_reader_and_the_setting_agree(key):
    d = settings.definition(key)
    assert key in sk.ALL_KEYS and d.evidence_required is True and d.approval == "maker_checker"
    assert tuple(d.allowed_values) == cgm.MODES[key] and d.default_value == cgm.MODES[key][0]
    assert READERS[key]() == d.default_value
    for value in cgm.MODES[key]:
        with serve({key: value}):
            assert READERS[key]() == value


@pytest.mark.parametrize("key", sk.A1_COPY_CHECKS)
def test_an_unreadable_or_unknown_value_is_the_seeded_default(key, monkeypatch):
    for value in (None, "", "loud"):
        with serve({key: value}):
            assert READERS[key]() == cgm.MODES[key][0]

    def unreadable(*_args):
        raise RuntimeError("no settings")

    monkeypatch.setattr(settings.READER, "get", unreadable)
    assert READERS[key]() == cgm.MODES[key][0]
