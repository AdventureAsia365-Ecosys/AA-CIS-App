"""AA-1427 (S313, business owner on Jira CON-44) — a photo folder matches a tour SKU at the start OR the end of its
name (one whole token; two different SKUs refused), the rename report keeps working with end-position SKUs, and the
reviewed SKU backfill from a mapping file (DRY RUN, apply, never overwrite). Invented SKUs, tours and countries.
"""
from __future__ import annotations

import asyncio

import pytest

from services.photos import match as M
from services.photos import sku_backfill as SB
from services.photos import sku_report as SR
from services.photos import sync as S

T1, T2, T3, T4, T5 = ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
                      "33333333-3333-3333-3333-333333333333", "44444444-4444-4444-4444-444444444444",
                      "55555555-5555-5555-5555-555555555555")


def _index():
    return M.build_sku_index([(T1, "BT-PBH-001"), (T2, "PBH-001"), (T3, "QX-77"), (T4, "DD-01"), (T5, "dd-01")])


# ── the folder match: start or end, whole token ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("folder,expected", [
    ("Druk Path Trek - 8 days BT-PBH-001", M.FolderSku("BT-PBH-001")),       # the sheet's form: SKU at the end
    ("BT-PBH-001 Druk Path Trek", M.FolderSku("BT-PBH-001")),                # SKU at the start
    ("BT-PBH-001", M.FolderSku("BT-PBH-001")),
    ("bt-pbh-001  druk path trek", M.FolderSku("BT-PBH-001")),               # case and spaces as sku_key
    ("Druk Path Trek (BT-PBH-001)", M.FolderSku("BT-PBH-001")),              # separators around the name ignored
    ("Druk Path Trek_BT-PBH-001", M.FolderSku("BT-PBH-001")),
    ("Trek PBH-001", M.FolderSku("PBH-001")),                                # a shorter known SKU on its own
    ("XBT-PBH-0012", M.FolderSku()),                                         # partial at both ends: refused
    ("Trek XBT-PBH-001", M.FolderSku()),                                     # part of a longer code at the end
    ("Trek ZZ-PBH-001", M.FolderSku()),                                      # "PBH-001" joined to a code segment
    ("BT-PBH-001-2 Trek", M.FolderSku()),                                    # joined to a digit segment
    ("BT-PBH-001-Druk Path", M.FolderSku("BT-PBH-001")),                     # a hyphen before a word ends it
    ("Druk Path Trek-BT-PBH-001", M.FolderSku("BT-PBH-001")),                # a hyphen after a word starts it
    ("BT-PBH-0012 Trek", M.FolderSku()),                                     # part of a longer code at the start
    ("Trek BT-PBH-001 extra", M.FolderSku()),                                # in the middle: not a start or end
    ("BT-PBH-001 Trek QX-77", M.FolderSku(None, False, ("BT-PBH-001", "QX-77"))),   # two SKUs: refused
    ("BT-PBH-001 Trek BT-PBH-001", M.FolderSku("BT-PBH-001")),               # the same SKU twice is one SKU
    ("Trek DD-01", M.FolderSku("DD-01", True)),                              # shared SKU at the end
    ("Somewhere Trek", M.FolderSku()),
    (None, M.FolderSku()),
    ("", M.FolderSku()),
])
def test_find_folder_sku(folder, expected):
    assert M.find_folder_sku(folder, _index()) == expected


def test_longest_known_sku_wins_at_the_end():
    # "PBH-001" is a known SKU too, and ends "…BT-PBH-001" after a separator: the longer one wins, as at the start.
    assert M.find_folder_sku("Trek BT-PBH-001", _index()).sku == "BT-PBH-001"


def test_folder_sku_keeps_its_old_shape():
    assert M.folder_sku("Druk Path Trek - 8 days BT-PBH-001", _index()) == ("BT-PBH-001", False)
    assert M.folder_sku("BT-PBH-001 Trek QX-77", _index()) == (None, False)
    assert M.folder_sku("Trek DD-01", _index()) == ("DD-01", True)


def test_match_folder_end_sku_conflict_and_no_name_fallback_on_conflict():
    idx = _index()
    tours = [("n1", "Druk Path Trek", None)]
    assert M.match_folder("Druk Path Trek - 8 days BT-PBH-001", idx, tours, True) == M.FolderMatch(M.SKU, T1,
                                                                                                   "BT-PBH-001")
    conflict = M.match_folder("BT-PBH-001 Druk Path Trek QX-77", idx, tours, True)
    assert conflict == M.FolderMatch(M.SKU_CONFLICT, None, None, ("BT-PBH-001", "QX-77"))
    assert M.match_folder("Druk Path Trek DD-01", idx, tours, True).rule == M.SKU_DUPLICATE
    assert M.match_folder("Druk Path Trek - 8 days", idx, tours, True) == M.FolderMatch(M.NAME, "n1")


def test_sync_folder_report_counts_conflicts():
    by_sku = M.FolderMatch(M.SKU, T1, "BT-PBH-001")
    plan = [(("Somewhere", "A BT-PBH-001"), None, "A BT-PBH-001", T1, T1, False, by_sku),
            (("Somewhere", "A BT-PBH-001"), None, "A BT-PBH-001", T1, T1, False, by_sku),
            (("Somewhere", "BT-PBH-001 B QX-77"), None, "BT-PBH-001 B QX-77", None, None, False,
             M.FolderMatch(M.SKU_CONFLICT, None, None, ("BT-PBH-001", "QX-77")))]
    out = S.folder_report(plan)
    assert out["folders_by_sku"] == 1 and out["matched_by_sku"] == 2 and out["folders_sku_conflict"] == 1
    assert out["folder_report"][0]["rule"] == M.SKU_CONFLICT
    assert out["folder_report"][0]["conflict"] == ["BT-PBH-001", "QX-77"]


def test_sku_report_with_end_position_skus_and_a_conflict():
    tours = [{"tour_id": T1, "country": "Somewhere", "src_name": "A", "sku": "BT-PBH-001"},
             {"tour_id": T3, "country": "Somewhere", "src_name": "B", "sku": "QX-77"}]
    folders = [{"country": "Somewhere", "folder_path": "A - 8 days BT-PBH-001", "tour_folder": "A - 8 days BT-PBH-001",
                "photos": 4, "rule": "sku", "tour_name": "A", "tour_sku": "BT-PBH-001"},
               {"country": "Somewhere", "folder_path": "BT-PBH-001 B QX-77", "tour_folder": "BT-PBH-001 B QX-77",
                "photos": 2, "rule": "unmatched", "tour_name": None, "tour_sku": None}]
    out = SR.build(folders, tours)
    row = out["countries"][0]
    assert row["folders_sku"] == 1 and row["folders_sku_conflict"] == 1 and row["folders_unmatched"] == 0
    assert [f["rule"] for f in out["folders_to_rename"]] == ["sku_conflict"]
    assert out["folders_to_rename"][0]["folder_skus"] == ["BT-PBH-001", "QX-77"]


# ── a tour by its catalogue name ────────────────────────────────────────────────────────────────────────────────────

NAMES = [(T1, "Misty Ridge Trek", None), (T2, "Copper Valley Loop - 5 days", "Copper Valley Loop"),
         (T3, "Lantern Lake Escape", None), (T4, "Lantern Lake Escape", None),
         (T5, "Granite Coast Discovery Tour", None)]


@pytest.mark.parametrize("name,outcome,tour_id", [
    ("Misty Ridge Trek", M.TOUR_EXACT, T1),
    ("misty ridge trek - 8 days", M.TOUR_EXACT, T1),          # duration tail and case as the photo sync compares
    ("Copper Valley Loop", M.TOUR_EXACT, T2),                  # the rewritten name counts too
    ("Lantern Lake Escape", M.TOUR_AMBIGUOUS, None),           # two tours with that exact name
    ("Granite Coast Discovery Tours", M.TOUR_SIMILAR, T5),     # one clear best by similarity
    ("Nothing Like It At All", M.TOUR_NOT_FOUND, None),
    ("", M.TOUR_NOT_FOUND, None),
])
def test_resolve_tour_name(name, outcome, tour_id):
    found = M.resolve_tour_name(name, NAMES)
    assert (found.outcome, found.tour_id) == (outcome, tour_id)


def test_resolve_tour_name_close_tie_is_ambiguous():
    found = M.resolve_tour_name("Amber Hill Walk", [(T1, "Amber Hill Walks", None), (T2, "Amber Hills Walk", None)])
    assert found.outcome == M.TOUR_AMBIGUOUS and found.candidates == tuple(sorted((T1, T2)))


# ── the SKU backfill plan ───────────────────────────────────────────────────────────────────────────────────────────

def _tours():
    return [
        {"tour_id": T1, "country": "Somewhere", "country_iso2": "SW", "src_name": "Misty Ridge Trek", "sku": None,
         "aa_name": None},
        {"tour_id": T2, "country": "Somewhere", "country_iso2": "SW", "src_name": "Copper Valley Loop", "sku": "OLD-1",
         "aa_name": None},
        {"tour_id": T3, "country": "Somewhere", "country_iso2": "SW", "src_name": "Lantern Lake Escape", "sku": None,
         "aa_name": None},
        {"tour_id": T4, "country": "Elsewhere", "country_iso2": "EW", "src_name": "Lantern Lake Escape", "sku": "HAS-9",
         "aa_name": None},
        {"tour_id": T5, "country": "Somewhere", "country_iso2": "SW", "src_name": "Granite Coast Discovery Tour",
         "sku": None, "aa_name": None},
    ]


def _row(country, name, sku, status="Match"):
    return {"country": country, "tour_name": name, "sku": sku, "status": status}


def _outcomes(plan):
    return [r.outcome for r in plan.rows]


def test_plan_outcomes_for_each_kind_of_row():
    rows = [_row("Somewhere", "Misty Ridge Trek", "MR-001"),                 # set
            _row("somewhere", "Copper Valley Loop", "NEW-2"),                # tour already has another SKU
            _row("Somewhere", "Copper Valley Loop", "old-1"),                # unchanged (same SKU, other case)
            _row("Somewhere", "Lantern Lake Escape", "HAS-9"),               # SKU already on a tour elsewhere
            _row("Somewhere", "Granite Coast Discovery Tours", "GC-5"),      # similar name only
            _row("Somewhere", "Nothing Like It At All", "NL-1"),             # not found
            _row("Nowhere", "Misty Ridge Trek", "MR-002"),                   # country without tours: not found
            _row("Somewhere", "Misty Ridge Trek", "X"),                      # too short to be a SKU
            _row("Somewhere", "Misty Ridge Trek", "MR-001", "Check"),        # not a Match row: listed only
            _row("Somewhere", "Misty Ridge Trek", "", "No match")]
    plan = SB.plan_rows(rows, _tours())
    assert _outcomes(plan) == [SB.SET, SB.TOUR_HAS_OTHER_SKU, SB.UNCHANGED, SB.SKU_ON_OTHER_TOUR, SB.SET_SIMILAR,
                               SB.NOT_FOUND, SB.NOT_FOUND, SB.INVALID_SKU, SB.SKIPPED_STATUS, SB.SKIPPED_STATUS]
    assert plan.rows[0].tour_id == T1 and plan.rows[3].other_tours == [T4]
    assert plan.rows[1].current_sku == "OLD-1"
    assert [r.line for r in plan.writes(False)] == [1]
    assert [r.line for r in plan.writes(True)] == [1, 5]
    summary = plan.summary(False)
    assert summary["rows"] == 10 and summary["match_rows"] == 8 and summary["to_write"] == 1
    assert summary["by_status"] == {"Match": 8, "Check": 1, "No match": 1}
    assert {c["country"] for c in summary["countries"]} == {"Somewhere", "somewhere", "Nowhere"}


def test_country_by_iso2_and_ambiguous_names_in_one_country():
    tours = _tours() + [{"tour_id": "t6", "country": "Somewhere", "country_iso2": "SW", "src_name": "Misty Ridge Trek",
                         "sku": None, "aa_name": None}]
    plan = SB.plan_rows([_row("SW", "Misty Ridge Trek", "MR-001"), _row("EW", "Lantern Lake Escape", "HAS-9")], tours)
    assert _outcomes(plan) == [SB.AMBIGUOUS, SB.UNCHANGED]
    assert plan.rows[0].candidates == sorted([T1, "t6"])


def test_repeats_inside_the_file_are_refused_or_written_once():
    rows = [_row("Somewhere", "Misty Ridge Trek", "SAME-1"), _row("Somewhere", "Lantern Lake Escape", "SAME-1"),
            _row("Somewhere", "Granite Coast Discovery Tour", "GC-1"), _row("Somewhere", "Granite Coast Discovery Tour",
                                                                             "GC-2")]
    assert _outcomes(SB.plan_rows(rows, _tours())) == [SB.SKU_REPEATED, SB.SKU_REPEATED, SB.TOUR_REPEATED,
                                                       SB.TOUR_REPEATED]
    twice = [_row("Somewhere", "Misty Ridge Trek", "MR-001"), _row("Somewhere", "Misty Ridge Trek", " mr-001 ")]
    assert _outcomes(SB.plan_rows(twice, _tours())) == [SB.SET, SB.DUPLICATE_ROW]


def test_a_rerun_after_apply_is_unchanged():
    tours = _tours()
    tours[0]["sku"] = "MR-001"
    assert _outcomes(SB.plan_rows([_row("Somewhere", "Misty Ridge Trek", "MR-001")], tours)) == [SB.UNCHANGED]


class _Conn:
    def __init__(self, filled=()):
        self.calls, self.filled = [], set(filled)

    async def execute(self, sql, *args):
        self.calls.append((sql, args))
        if "UPDATE silver_aa_internal.raw_tours" in sql:
            return "UPDATE 0" if args[0] in self.filled else "UPDATE 1"
        return "INSERT 0 1"


def test_apply_fills_empty_skus_then_writes_one_audit_row_per_tour():
    rows = [_row("Somewhere", "Misty Ridge Trek", "MR-001"), _row("Somewhere", "Granite Coast Discovery Tours", "GC-5"),
            _row("Somewhere", "Lantern Lake Escape", "LL-3")]
    plan = SB.plan_rows(rows, _tours())
    conn = _Conn(filled={T3})                   # T3 got a SKU between the plan and the write
    written = asyncio.run(SB.apply_plan(conn, plan, include_similar=False, actor="tester", source="folder sheet"))
    assert written == 1
    kinds = ["update" if "UPDATE" in sql else "audit" for sql, _ in conn.calls]
    assert kinds == ["update", "update", "audit"]           # audit rows after every write (QRY-4)
    assert conn.calls[0][1] == (T1, "MR-001")
    assert "btrim(coalesce(sku, '')) = ''" in conn.calls[0][0]   # only an empty SKU is filled
    audit_args = conn.calls[2][1]
    assert audit_args[1:5] == ("tester", SB.AUDIT_ACTION, "raw_tour", T1)
    assert '"source": "folder sheet"' in audit_args[5]
    assert [r.outcome for r in plan.rows] == [SB.SET, SB.SET_SIMILAR, SB.CHANGED_MEANWHILE]


def test_apply_with_include_similar_writes_the_similar_rows_too():
    plan = SB.plan_rows([_row("Somewhere", "Granite Coast Discovery Tours", "GC-5")], _tours())
    conn = _Conn()
    assert asyncio.run(SB.apply_plan(conn, plan, include_similar=True, actor="", source=None)) == 1
    assert conn.calls[0][1] == (T5, "GC-5") and conn.calls[1][1][1] == "admin"


# ── the route ───────────────────────────────────────────────────────────────────────────────────────────────────────

class _Tx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _RouteConn(_Conn):
    def transaction(self):
        return _Tx()

    async def fetch(self, sql, *args):
        return _tours()


def _req(conn):
    class _Acquire:
        async def __aenter__(self):
            return conn

        async def __aexit__(self, *exc):
            return False

    class _Pool:
        def acquire(self):
            return _Acquire()

    class _Req:
        class app:
            class state:
                pool = _Pool()
    return _Req()


def test_route_dry_run_writes_nothing_and_apply_writes():
    from api.routers import admin_photos as AP

    rows = [AP.SkuBackfillRow(country="Somewhere", tour_name="Misty Ridge Trek", sku="MR-001", status="Match"),
            AP.SkuBackfillRow(country="Somewhere", tour_name="Copper Valley Loop", sku="NEW-2", status="Match")]
    conn = _RouteConn()
    out = asyncio.run(AP.sku_backfill(AP.SkuBackfillBody(rows=rows), _req(conn), "tester"))
    assert out["dry_run"] is True and out["applied"] == 0 and conn.calls == []
    assert out["summary"]["by_outcome"][SB.SET] == 1 and out["summary"]["by_outcome"][SB.TOUR_HAS_OTHER_SKU] == 1
    assert [r["outcome"] for r in out["rows"]] == [SB.SET, SB.TOUR_HAS_OTHER_SKU]
    out = asyncio.run(AP.sku_backfill(AP.SkuBackfillBody(rows=rows, dry_run=False), _req(conn), "tester"))
    assert out["applied"] == 1 and len(conn.calls) == 2


def test_route_body_refuses_unknown_fields_and_empty_rows():
    from pydantic import ValidationError

    from api.routers import admin_photos as AP

    with pytest.raises(ValidationError):
        AP.SkuBackfillBody(rows=[])
    with pytest.raises(ValidationError):
        AP.SkuBackfillBody(rows=[{"country": "Somewhere", "tour_name": "A", "sku": "AB-1", "status": "Match",
                                  "sheet_id": "x"}])


def test_route_is_a_bulk_photo_capability():
    from api.core.staff_authz import PHOTOS_BULK, POLICY
    assert POLICY[("POST", "/admin/photos/sku-backfill")] == PHOTOS_BULK
