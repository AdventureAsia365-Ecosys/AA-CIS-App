"""AA-1488 — services/ingestion/import_key.py: a file is "imported before" only with the same chosen tabs, and the page
is told so by the preview exactly when Commit would refuse it. Invented names only."""
from datetime import datetime, timezone

from services.ingestion.excel_parser import TabReport
from services.ingestion.import_key import import_key, imported_message

HASH = "a" * 64


def _tabs(*chosen, names=("North Coast", "South Coast"), kind="template"):
    return [TabReport(name=n, kind=kind, selected=n in chosen) for n in names] + [TabReport(name="Notes", kind="reference")]


def test_each_choice_of_tabs_is_its_own_import():
    north, south, both = (import_key(HASH, _tabs(*c)) for c in (
        ("North Coast",), ("South Coast",), ("North Coast", "South Coast")))
    assert len({HASH, north, south, both}) == 4
    assert all(len(k) == 64 for k in (north, south, both))          # raw_sources.file_hash is varchar(64)
    assert north == import_key(HASH, _tabs("North Coast"))
    assert north != import_key("b" * 64, _tabs("North Coast"))


def test_a_workbook_with_one_tour_tab_keeps_the_file_hash():
    """The files imported before AA-1488 stored the plain hash: they are still known."""
    assert import_key(HASH, _tabs("North Coast", names=("North Coast",))) == HASH
    assert import_key(HASH, []) == HASH


def test_the_message_says_when():
    assert "on 2026-12-01" in imported_message({"parsed_at": datetime(2026, 12, 1, tzinfo=timezone.utc)})
    assert "choose them in the details" in imported_message({"parsed_at": None}, _tabs("North Coast"))
    assert "tabs" not in imported_message({"parsed_at": None}, _tabs("North Coast", names=("North Coast",)))
    assert "an earlier date" in imported_message({"parsed_at": None})
