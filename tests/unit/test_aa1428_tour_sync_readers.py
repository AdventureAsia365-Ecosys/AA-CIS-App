"""AA-1428 (S314) CI guard — nothing new hangs on a tour without a check that can prove it is in step.

Every module of api/, services/, shared/ and worker/ whose SQL reads a tour table (services/tour_sync/readers.TABLES) is
listed there: with the checks that find what it stores lagging, or with the reason it needs none."""
from pathlib import Path

import pytest

from services.tour_sync import readers, registry

ROOT = Path(__file__).resolve().parents[2]
HELP = ("\n\n{path} reads {tables} and is not listed in services/tour_sync/readers.py.\n"
        "A change of a tour must reach everything made from it, and the tour sync check must be able to prove it.\n"
        "- It stores something made from that data? Add it to CHECKED with the check that finds it lagging "
        "(no such check yet: write it in services/tour_sync/checks/, with a planted fault in "
        "tests/integration/test_aa1428_tour_sync_checks_db.py).\n"
        "- It stores nothing, or what it stores must stay as it was? Add it to EXEMPT with the reason.\n"
        "How: docs/context/tour-sync.md")


def _modules() -> dict[str, set[str]]:
    """Every module that reads a tour table -> the tables."""
    files = [p for top in ("api", "services", "shared", "worker") for p in sorted((ROOT / top).rglob("*.py"))]
    found = {str(p.relative_to(ROOT)): readers.tables_read(p.read_text(encoding="utf-8")) for p in files}
    return {path: tables for path, tables in found.items() if tables}


def test_every_reader_of_tour_data_names_its_check_or_its_reason():
    known = set(readers.CHECKED) | set(readers.EXEMPT)
    missing = [HELP.format(path=p, tables=", ".join(sorted(t))) for p, t in _modules().items() if p not in known]
    assert not missing, "".join(missing)


def test_the_list_names_only_modules_that_read_and_checks_that_exist():
    reading = _modules()
    stale = sorted((set(readers.CHECKED) | set(readers.EXEMPT)) - set(reading))
    assert not stale, f"no longer read a tour table, take them off services/tour_sync/readers.py: {stale}"
    assert not set(readers.CHECKED) & set(readers.EXEMPT)
    unknown = {c for ids in readers.CHECKED.values() for c in ids} - set(registry.BY_ID)
    assert not unknown, f"not a check of services/tour_sync/registry.py: {sorted(unknown)}"
    assert all(ids for ids in readers.CHECKED.values()) and all(len(r) >= 12 for r in readers.EXEMPT.values())


def test_every_check_that_must_be_zero_guards_a_module():
    """A check nobody names proves something no module stores: name the writer, or drop the check."""
    named = {c for ids in readers.CHECKED.values() for c in ids}
    alone = set(registry.MUST_IDS) - named
    assert alone == {"quality_score_of_version", "agency_review_closed_by_publish", "public_pages_before_last_change"}


@pytest.mark.parametrize("text,tables", [
    ("SELECT 1 FROM gold_aa_internal.published_tours pt", {"gold_aa_internal.published_tours"}),
    ("... join  acp_contract.v_active_tour_atoms a on", {"acp_contract.v_active_tour_atoms"}),
    ("DELETE FROM x USING geo.tour_stop s", {"geo.tour_stop"}),
    ("INSERT INTO gold_aa_internal.published_tours (a)", set()),
    ("FROM gold_aa_internal.published_tours_archive", set()),
    ("the table acp_contract.route holds", set()),
])
def test_what_counts_as_reading(text, tables):
    assert readers.tables_read(text) == tables


def test_the_scan_is_not_empty():
    """The regex works on a real file of this repo, so an empty scan never passes as clean."""
    assert len(_modules()) > 100
