"""AA-1367 (S308, business owner D6 / D7 / D13) — the photo sync matches a Drive folder to its tour by the tour SKU
(exact; a SKU two tours share is refused; the name match only as a fallback while the folders are renamed), the rename
report, and the photo import sheet (template, read, DRY RUN, idempotent apply). Invented SKUs, tours and file names.
"""
from __future__ import annotations

import asyncio
import io
from datetime import date, datetime

import pytest
from openpyxl import Workbook, load_workbook

from services.photos import cdn_state as CS
from services.photos import match as M
from services.photos import sheet as SH
from services.photos import sku_report as SR
from services.photos import sync as S
from services.photos.drive import FOLDER_MIME, DriveFile
from services.photos.policy import ImportPolicy

T1, T2, T3, T4 = ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
                  "33333333-3333-3333-3333-333333333333", "44444444-4444-4444-4444-444444444444")
POLICY = ImportPolicy(max_rows=50, min_cover_width=1600, min_body_width=1000)


# ── SKU index and folder match ──────────────────────────────────────────────────────────────────────────────────────

def _index():
    return M.build_sku_index([(T1, "zq-09"), (T2, "ZQ-091"), (T3, "ZZ DUP"), (T4, " zz  dup "), ("t5", "AB"),
                              ("t6", None), ("t7", "")])


def test_sku_key_trims_collapses_uppercases_and_drops_short_codes():
    assert M.sku_key("  zq-09 ") == "ZQ-09" and M.sku_key("zz   dup") == "ZZ DUP"
    assert M.sku_key("AB") == "" and M.sku_key(None) == ""


def test_index_refuses_a_sku_two_tours_share():
    idx = _index()
    assert idx.tours == {"ZQ-09": T1, "ZQ-091": T2}
    assert idx.duplicates == {"ZZ DUP": tuple(sorted((T3, T4)))}


@pytest.mark.parametrize("folder,expected", [
    ("ZQ-09", ("ZQ-09", False)),
    ("zq-09 Best of Somewhere - 9 days", ("ZQ-09", False)),
    ("ZQ-09-Best of Somewhere", ("ZQ-09", False)),
    ("ZQ-091 Other trip", ("ZQ-091", False)),    # the longest known SKU, never the shorter one inside it
    ("ZQ-0912 Unknown", (None, False)),          # a SKU must end at a separator
    ("XZQ-09", (None, False)),                   # it must START the name
    ("ZZ DUP trek", ("ZZ DUP", True)),
    ("Best of Somewhere", (None, False)),
    (None, (None, False)),
])
def test_folder_sku(folder, expected):
    assert M.folder_sku(folder, _index()) == expected


def test_match_folder_rules_in_order():
    idx = _index()
    tours = [("n1", "The Druk Path", None)]
    assert M.match_folder("ZQ-09 The Druk Path", idx, tours, True) == M.FolderMatch(M.SKU, T1, "ZQ-09")
    assert M.match_folder("ZZ DUP The Druk Path", idx, tours, True) == M.FolderMatch(M.SKU_DUPLICATE, None, "ZZ DUP")
    assert M.match_folder("The Druk Path - 8 days", idx, tours, True) == M.FolderMatch(M.NAME, "n1")
    assert M.match_folder("The Druk Path - 8 days", idx, tours, False) == M.FolderMatch(M.UNMATCHED)
    assert M.match_folder("Nothing like it", idx, tours, True) == M.FolderMatch(M.UNMATCHED)


# ── the sync ────────────────────────────────────────────────────────────────────────────────────────────────────────

class _Conn:
    def __init__(self, skus=(), tours=()):
        self.skus, self.tours, self.writes = list(skus), list(tours), []

    def transaction(self):
        class _Tx:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False
        return _Tx()

    async def fetch(self, sql, *a):
        if "geo.tour_place" in sql:
            return []
        if sql == S.SKU_TOURS_SQL:
            return [{"tour_id": t, "sku": s} for t, s in self.skus]
        if sql == S.NAME_TOURS_SQL:
            return [{"tour_id": t, "src_name": n, "aa_name": None} for t, n in self.tours]
        if sql == S.TOURS_WITHOUT_SKU_SQL:
            return [{"sku": s} for _t, s in self.skus] + [{"sku": None}, {"sku": " "}]
        return []

    async def fetchval(self, sql, *a):      # AA-1480: no reject waits for its check
        return None

    async def execute(self, sql, *a):
        if "set_config" in sql:
            return
        if sql in (CS.STORE_LOCK_SQL, CS.MARK_STEM_SQL, CS.STORE_UNLOCK_SQL):     # around every store
            return
        self.writes.append(a)


class _Drive:
    def __init__(self, tree):
        self.tree = tree

    async def list_children(self, folder_id):
        return self.tree.get(folder_id, [])

    async def download_to(self, file_id, dest, *, thumbnail_link=None, max_bytes=None):
        raise AssertionError("dry run never downloads")


def _folder(fid, name):
    return DriveFile(fid, name, FOLDER_MIME, None, None)


def _img(fid, name):
    return DriveFile(fid, name, "image/jpeg", "2026-12-01T00:00:00Z", 10)


def _tree():
    return {"root": [_folder("a", "ZQ-09 Best of Somewhere"), _folder("b", "The Druk Path - 8 days"),
                     _folder("c", "ZZ DUP trek"), _folder("d", "Mystery folder")],
            "a": [_img("a1", "x1.jpg"), _img("a2", "x2.jpg")], "b": [_img("b1", "y.jpg")],
            "c": [_img("c1", "z.jpg")], "d": [_img("d1", "w.jpg")]}


def _run(conn, **kw):
    return asyncio.run(S.sync_folder(conn, _Drive(_tree()), None, country="Somewhere", root_id="root", **kw))


def test_sync_matches_by_sku_then_by_name_and_reports_the_folders_to_rename():
    conn = _Conn(skus=[(T1, "ZQ-09"), (T3, "ZZ DUP"), (T4, "zz dup")], tours=[(T2, "THE DRUK PATH")])
    res = _run(conn, name_fallback=True)
    assert (res["folders_by_sku"], res["folders_by_name"], res["folders_unmatched"],
            res["folders_sku_duplicate"]) == (1, 1, 1, 1)
    assert res["matched_by_sku"] == 2 and res["matched_by_name"] == 1 and res["matched_tour"] == 3
    assert res["tours_without_sku"] == 2
    assert [(f["folder"], f["rule"]) for f in res["folder_report"]] == [
        ("The Druk Path - 8 days", "name"), ("ZZ DUP trek", "sku_duplicate"), ("Mystery folder", "unmatched")]


def test_sync_writes_the_rule_with_each_photo():
    # every file is already stored and unchanged: the sync writes each row without a download
    conn2 = _FreshConn(skus=[(T1, "ZQ-09")], tours=[(T2, "THE DRUK PATH")])
    asyncio.run(S.sync_folder(conn2, _Drive(_tree()), None, country="Somewhere", root_id="root", name_fallback=True))
    rules = {w[0]: (w[7], w[23]) for w in conn2.writes}
    assert rules["a1"] == (T1, "sku") and rules["b1"] == (T2, "name")
    assert rules["c1"] == (None, None) and rules["d1"] == (None, None)


def test_name_fallback_off_leaves_name_folders_unmatched():
    conn = _FreshConn(skus=[(T1, "ZQ-09")], tours=[(T2, "THE DRUK PATH")])
    res = asyncio.run(S.sync_folder(conn, _Drive(_tree()), None, country="Somewhere", root_id="root",
                                    name_fallback=False))
    assert res["folders_by_name"] == 0 and res["matched_by_name"] == 0
    assert {w[0]: w[7] for w in conn.writes}["b1"] is None


class _FreshConn(_Conn):
    """Every file is already stored and unchanged, so the sync writes its row without a download."""

    async def fetch(self, sql, *a):
        if "FROM shared.place_photo WHERE drive_file_id" in sql:
            return [{"drive_file_id": fid, "drive_modified_at": datetime.fromisoformat("2026-12-01T00:00:00+00:00"),
                     "s3_key_small": "k", "s3_key_original": "o", "match_source": "auto", "status": "matched",
                     "tour_id": None} for fid in a[0]]
        return await super().fetch(sql, *a)


def test_upsert_keeps_the_rule_of_a_manual_row_and_clears_tour_bound_facts_when_the_tour_changes():
    # the kept rows (AA-1414): $19, a live rejected row, or one a person changed during the run
    assert S.KEEP_ROW.startswith("($19 OR place_photo.status = 'rejected' OR ") and S.DECIDED_MEANWHILE in S.KEEP_ROW
    flat = " ".join(S.UPSERT_SQL.split()).replace(" ".join(S.KEEP_ROW.split()), "KEEP")
    assert "tour_match_rule = CASE WHEN KEEP THEN place_photo.tour_match_rule ELSE EXCLUDED.tour_match_rule END" in flat
    assert ("photo_kind = CASE WHEN NOT KEEP AND place_photo.tour_id IS DISTINCT FROM EXCLUDED.tour_id "
            "AND place_photo.photo_kind IN ('tour_cover', 'body') THEN NULL "
            # AA-1413: a photo moved to another country leaves its country cover role
            "WHEN place_photo.country IS DISTINCT FROM EXCLUDED.country AND place_photo.photo_kind = 'country_cover' "
            "THEN NULL ELSE place_photo.photo_kind END") in flat


def test_assign_sql_clears_the_rule_and_cover_roles():
    from api.routers import admin_photos as AP
    flat = " ".join(AP.ASSIGN_SQL.split())
    assert "tour_match_rule = NULL" in flat
    assert "AND (status = 'rejected' OR $4 = 'rejected') THEN NULL" in flat
    assert "tour_match_rule = NULL" in " ".join(AP.FOLDER_ASSIGN_SQL.split())


# ── the rename report ───────────────────────────────────────────────────────────────────────────────────────────────

def test_sku_report_counts_rules_and_lists_tours_without_sku():
    tours = [{"tour_id": T1, "country": "Somewhere", "src_name": "A", "sku": "ZQ-09"},
             {"tour_id": T2, "country": "Somewhere", "src_name": "B", "sku": None},
             {"tour_id": T3, "country": "Elsewhere", "src_name": "C", "sku": "ZZ DUP"},
             {"tour_id": T4, "country": "Elsewhere", "src_name": "D", "sku": "zz dup"}]
    folders = [{"country": "Somewhere", "folder_path": "ZQ-09 A", "tour_folder": "ZQ-09 A", "photos": 3, "rule": "sku",
                "tour_name": "A", "tour_sku": "ZQ-09"},
               {"country": "Somewhere", "folder_path": "B trip", "tour_folder": "B trip", "photos": 2, "rule": "name",
                "tour_name": "B", "tour_sku": None},
               {"country": "Elsewhere", "folder_path": "ZZ DUP x", "tour_folder": "ZZ DUP x", "photos": 1,
                "rule": "unmatched", "tour_name": None, "tour_sku": None}]
    out = SR.build(folders, tours)
    by = {c["country"]: c for c in out["countries"]}
    assert by["Somewhere"]["folders_sku"] == 1 and by["Somewhere"]["folders_name"] == 1
    assert by["Somewhere"]["tours_with_sku"] == 1 and by["Somewhere"]["tours_without_sku"] == 1
    assert by["Elsewhere"]["folders_sku_duplicate"] == 1 and by["Elsewhere"]["tours_with_sku"] == 2
    assert [f["rule"] for f in out["folders_to_rename"]] == ["name", "sku_duplicate"]
    assert out["tours_without_sku"] == [{"tour_id": T2, "name": "B", "country": "Somewhere"}]
    assert out["duplicate_skus"] == [{"sku": "ZZ DUP", "tours": 2}]
    assert SR.build(folders, tours, "Somewhere")["tours_without_sku_total"] == 1


# ── the import sheet ────────────────────────────────────────────────────────────────────────────────────────────────

def _facts(**kw):
    base = {f: None for f in SH.FACTS}
    base.update(kw)
    return base


def _ctx(photos=None):
    photos = photos if photos is not None else [
        SH.Photo("p1", "Somewhere", "x1.jpg", T1, "ZQ-09 A", True, 2000, _facts()),
        SH.Photo("p2", "Somewhere", "x2.jpg", T1, "ZQ-09 A", True, 1200, _facts()),
        SH.Photo("p3", "Somewhere", "root.jpg", None, None, True, 3000, _facts()),
        SH.Photo("p4", "Somewhere", "y.jpg", T2, "B trip", True, 2000, _facts()),
        SH.Photo("p5", "Somewhere", "old.jpg", T1, "ZQ-09 A", True, 2000, _facts(photo_kind="tour_cover")),
    ]
    return SH.Context(photos=photos, skus=M.build_sku_index([(T1, "ZQ-09"), (T3, "DUP-1"), (T4, "dup-1")]),
                      policy=POLICY, today=date(2026, 12, 8))


def _rows(*rows):
    return [SH.SheetRow(i, r) for i, r in enumerate(rows, start=2)]


def test_a_good_sheet_plans_updates_and_takes_the_cover_over():
    plan = SH.plan_rows(_rows(
        {"country": "somewhere", "kind": "Tour cover", "sku": "zq-09", "file_name": "X1.JPG", "licence": "AA owned",
         "identifiable": "No", "author": "Zz Lens"},
        {"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x2.jpg", "order": 2.0},
        {"country": "Somewhere", "kind": "Country cover", "file_name": "root.jpg", "valid_until": "31/12/2027"},
        {"country": "Somewhere", "kind": None, "file_name": "anything.jpg"},
    ), _ctx())
    actions = [(r.action, r.photo_id) for r in plan.rows]
    assert actions == [("update", "p1"), ("update", "p2"), ("update", "p3"), ("skipped", None)]
    assert plan.rows[0].replaces == "p5" and plan.rows[0].facts["licence"] == "aa_owned"
    assert plan.rows[0].facts["identifiable_person"] is False and plan.rows[1].facts["sort_order"] == 2
    assert plan.rows[2].facts["valid_until"] == date(2027, 12, 31)
    assert plan.summary() == {"rows": 4, "changes": 3, "unchanged": 0, "skipped": 1, "errors": 0, "warnings": 0}


@pytest.mark.parametrize("row,needle", [
    ({"country": "Nowhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x2.jpg"}, "No synced photos in"),
    ({"country": "Somewhere", "kind": "Banner", "sku": "ZQ-09", "file_name": "x2.jpg"}, "Photo type 'Banner'"),
    ({"country": "Somewhere", "kind": "In article", "file_name": "root.jpg"}, "not matched to any tour"),
    ({"country": "Somewhere", "kind": "In article", "file_name": "x2.jpg", "folder": "B trip"}, "in the folder"),
    ({"country": "Somewhere", "kind": "In article", "sku": "NOPE-1", "file_name": "x2.jpg"}, "No active tour"),
    ({"country": "Somewhere", "kind": "In article", "sku": "DUP-1", "file_name": "x2.jpg"}, "used by 2 active"),
    ({"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x2.pdf"}, "must end in"),
    ({"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "y.jpg"}, "not matched to tour"),
    ({"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "none.jpg"}, "No synced photo"),
    ({"country": "Somewhere", "kind": "Tour cover", "sku": "ZQ-09", "file_name": "x2.jpg"}, "1200 pixels wide"),
    ({"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x2.jpg", "order": "1.5"}, "Order"),
    ({"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x2.jpg", "licence": "Free"},
     "Licence 'Free'"),
    ({"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x2.jpg", "valid_until": "soon"},
     "not a date"),
    ({"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x2.jpg", "identifiable": "maybe"},
     "Yes or No"),
    ({"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x2.jpg", "caption": "c" * 301},
     "longer than 300"),
])
def test_dry_run_errors(row, needle):
    plan = SH.plan_rows(_rows(row), _ctx())
    r = plan.rows[0]
    assert r.action == "error" and any(needle in e for e in r.errors), r.errors


def test_two_covers_of_one_tour_and_a_photo_named_twice_are_errors_on_the_later_row():
    plan = SH.plan_rows(_rows(
        {"country": "Somewhere", "kind": "Tour cover", "sku": "ZQ-09", "file_name": "x1.jpg"},
        {"country": "Somewhere", "kind": "Tour cover", "sku": "ZQ-09", "file_name": "old.jpg"},
        {"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x1.jpg"},
    ), _ctx())
    assert [r.action for r in plan.rows] == ["update", "error", "error"]
    assert "already names the tour cover" in plan.rows[1].errors[0]
    assert "already on line 2" in plan.rows[2].errors[0]


def test_a_past_end_date_and_an_order_on_a_cover_are_warnings():
    plan = SH.plan_rows(_rows({"country": "Somewhere", "kind": "Tour cover", "sku": "ZQ-09", "file_name": "x1.jpg",
                               "valid_until": datetime(2026, 1, 1), "order": 3}), _ctx())
    r = plan.rows[0]
    assert r.action == "update" and len(r.warnings) == 2 and r.facts["sort_order"] is None


def test_same_name_twice_in_the_tour_is_ambiguous_until_the_drive_folder_picks_one():
    photos = [SH.Photo("p1", "Somewhere", "x1.jpg", T1, "ZQ-09 A", True, 2000, _facts(), "ZQ-09 A"),
              SH.Photo("p9", "Somewhere", "X1.jpg", T1, "sub", True, 2000, _facts(), "ZQ-09 A › sub")]
    row = {"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x1.jpg"}
    r = SH.plan_rows(_rows(row), _ctx(photos)).rows[0]
    assert r.action == "error" and "2 synced photos" in r.errors[0] and "Drive folder" in r.errors[0]
    r = SH.plan_rows(_rows({**row, "folder": " zq-09 a  ›  SUB "}), _ctx(photos)).rows[0]
    assert (r.action, r.photo_id) == ("update", "p9")


def test_a_tour_row_without_sku_keeps_the_tour_the_photo_is_matched_to():
    # S306: most tours have no SKU yet; their folders match by name (or by hand), and the sheet still works for them.
    plan = SH.plan_rows(_rows(
        {"country": "Somewhere", "kind": "Tour cover", "file_name": "y.jpg"},
        {"country": "Somewhere", "kind": "Tour cover", "file_name": "x1.jpg"},
    ), _ctx())
    assert [(r.action, r.photo_id, r.tour_id) for r in plan.rows] == [("update", "p4", T2), ("update", "p1", T1)]
    assert plan.rows[0].replaces is None and plan.rows[1].replaces == "p5"


def test_a_country_cover_with_a_common_file_name_is_picked_by_folder_or_sku():
    photos = [SH.Photo("a", "Somewhere", "1.jpg", T1, "ZQ-09 A", True, 2000, _facts(), "ZQ-09 A"),
              SH.Photo("b", "Somewhere", "1.jpg", T2, "B trip", True, 2000, _facts(), "B trip")]
    row = {"country": "Somewhere", "kind": "Country cover", "file_name": "1.jpg"}
    assert SH.plan_rows(_rows(row), _ctx(photos)).rows[0].action == "error"
    assert SH.plan_rows(_rows({**row, "folder": "B trip"}), _ctx(photos)).rows[0].photo_id == "b"
    assert SH.plan_rows(_rows({**row, "sku": "zq-09"}), _ctx(photos)).rows[0].photo_id == "a"
    r = SH.plan_rows(_rows({**row, "sku": "NOPE-1", "folder": "B trip"}), _ctx(photos)).rows[0]
    assert (r.action, r.photo_id) == ("update", "b") and "ignored on a country cover" in r.warnings[0]


def test_a_rerun_of_the_same_sheet_is_unchanged():
    row = {"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x2.jpg", "order": 4,
           "caption": "Sunrise", "licence": "No reuse", "identifiable": "yes"}
    first = SH.plan_rows(_rows(row), _ctx()).rows[0]
    photos = [SH.Photo("p2", "Somewhere", "x2.jpg", T1, "ZQ-09 A", True, 1200, dict(first.facts))]
    second = SH.plan_rows(_rows(row), _ctx(photos))
    assert first.action == "update" and second.rows[0].action == "unchanged" and second.summary()["changes"] == 0


class _Recorder:
    def __init__(self):
        self.calls = []

    async def execute(self, sql, *a):
        self.calls.append((sql, a))


def test_apply_clears_the_old_cover_first_and_writes_only_changed_rows():
    plan = SH.plan_rows(_rows(
        {"country": "Somewhere", "kind": "Tour cover", "sku": "ZQ-09", "file_name": "x1.jpg"},
        {"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "x2.jpg"},
    ), _ctx())
    plan.rows[1].action = "unchanged"
    rec = _Recorder()
    assert asyncio.run(SH.apply_plan(rec, plan)) == 1
    assert rec.calls[0][0] == SH.CLEAR_COVER_SQL and rec.calls[0][1] == ("p5", "tour_cover")
    assert rec.calls[1][0] == SH.SET_FACTS_SQL and rec.calls[1][1][0] == "p1" and len(rec.calls) == 2


def test_apply_clears_the_cover_a_named_photo_gives_up_before_any_write():
    plan = SH.plan_rows(_rows(
        {"country": "Somewhere", "kind": "Tour cover", "sku": "ZQ-09", "file_name": "x1.jpg"},
        {"country": "Somewhere", "kind": "In article", "sku": "ZQ-09", "file_name": "old.jpg"},
    ), _ctx())
    rec = _Recorder()
    asyncio.run(SH.apply_plan(rec, plan))
    assert [(c[0], c[1][0]) for c in rec.calls] == [(SH.CLEAR_COVER_SQL, "p5"), (SH.SET_FACTS_SQL, "p1"),
                                                     (SH.SET_FACTS_SQL, "p5")]


class _CoverDb:
    """A fake connection holding photo_kind per photo, with CIS 528's one-cover indexes enforced on every write."""

    def __init__(self, photos):
        self.kind = {p.id: p.facts.get("photo_kind") for p in photos}
        self.scope = {p.id: (p.tour_id, p.country) for p in photos}

    async def execute(self, sql, *a):
        if sql == SH.CLEAR_COVER_SQL:
            if self.kind[a[0]] == a[1]:
                self.kind[a[0]] = None
            return
        self.kind[a[0]] = a[1]
        held = [SH.cover_key(k, *self.scope[pid]) for pid, k in self.kind.items() if k in SH.COVERS]
        if len(held) != len(set(held)):
            raise RuntimeError("unique violation: " + a[1])


@pytest.mark.parametrize("a_now,a_new,b_new", [
    ("country_cover", "Tour cover", "Country cover"),   # the country cover becomes the tour cover, B the new one
    ("tour_cover", "Country cover", "Tour cover"),      # and the other way round
])
def test_apply_swaps_two_covers_without_hitting_the_one_cover_indexes(a_now, a_new, b_new):
    photos = [SH.Photo("A", "Somewhere", "a.jpg", T1, "ZQ-09 A", True, 2000, _facts(photo_kind=a_now)),
              SH.Photo("B", "Somewhere", "b.jpg", T1, "ZQ-09 A", True, 2000, _facts())]
    plan = SH.plan_rows(_rows(
        {"country": "Somewhere", "kind": b_new, "sku": "ZQ-09", "file_name": "b.jpg"},
        {"country": "Somewhere", "kind": a_new, "sku": "ZQ-09", "file_name": "a.jpg"},
    ), _ctx(photos))
    assert plan.summary()["errors"] == 0 and plan.rows[0].replaces == "A"
    db = _CoverDb(photos)
    assert asyncio.run(SH.apply_plan(db, plan)) == 2
    assert db.kind == {"A": SH.KINDS[a_new.lower()], "B": SH.KINDS[b_new.lower()]}


def test_a_tour_cover_held_in_another_country_is_taken_over():
    # The SKU index is global: a folder in one country can carry the SKU of a tour whose cover sits in another.
    other = SH.Photo("far", "Elsewhere", "far.jpg", T1, "ZQ-09", True, 2000, _facts(photo_kind="tour_cover"))
    photos = [SH.Photo("p1", "Somewhere", "x1.jpg", T1, "ZQ-09 A", True, 2000, _facts())]
    ctx = SH.Context(photos=photos, skus=M.build_sku_index([(T1, "ZQ-09")]), policy=POLICY, today=date(2026, 12, 8),
                     other_covers=[other])
    plan = SH.plan_rows(_rows({"country": "Somewhere", "kind": "Tour cover", "sku": "ZQ-09", "file_name": "x1.jpg"}),
                        ctx)
    assert plan.rows[0].replaces == "far"
    db = _CoverDb([*photos, other])
    asyncio.run(SH.apply_plan(db, plan))
    assert db.kind == {"p1": "tour_cover", "far": None}


def test_import_maps_a_cover_conflict_to_409_nothing_saved(monkeypatch):
    import asyncpg
    from fastapi import HTTPException
    from api.routers import admin_photos as AP
    from services.photos import policy as PO

    class _Tx:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Conn:
        def transaction(self):
            return _Tx()

    class _Acquire:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, *exc):
            return False

    class _Pool:
        def acquire(self):
            return _Acquire()

    class _Req:
        class app:
            class state:
                pool = _Pool()

    async def _policy():
        return POLICY

    async def _ctx_of(*_a):
        return _ctx()

    async def _boom(*_a):
        raise asyncpg.UniqueViolationError("duplicate key value violates unique constraint")

    monkeypatch.setattr(PO, "import_policy", _policy)
    monkeypatch.setattr(SH, "load_context", _ctx_of)
    monkeypatch.setattr(SH, "apply_plan", _boom)
    content = _xlsx(["Country", "Photo type", "Tour SKU", "File name"], ["Somewhere", "Tour cover", "ZQ-09", "x1.jpg"])
    body = AP.PhotoImportBody(file_base64=__import__("base64").b64encode(content).decode(), dry_run=False)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(AP.import_sheet(body, _Req(), "tester"))
    assert exc.value.status_code == 409 and "nothing was saved" in exc.value.detail["message"]


# ── reading and the template ────────────────────────────────────────────────────────────────────────────────────────

def _xlsx(header, *rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Photos"
    ws.append(header)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_read_rows_finds_columns_by_header_and_drops_blank_rows():
    content = _xlsx(["file name", "PHOTO TYPE", "Country", "Unknown"], ["a.jpg", "In article", "Somewhere", "x"],
                    [None, None, None, None], ["b.jpg", None, "Somewhere", None])
    rows = SH.read_rows(content, 10)
    assert [(r.line, r.get("file_name"), r.get("kind")) for r in rows] == [(2, "a.jpg", "In article"),
                                                                           (4, "b.jpg", None)]


def test_read_rows_stops_at_the_scan_limit_even_on_blank_rows(monkeypatch):
    monkeypatch.setattr(SH, "SCAN_MAX", 5)
    content = _xlsx(["Country", "Photo type", "File name"], *([[None, None, None]] * 4), ["S", None, "late.jpg"])
    with pytest.raises(SH.SheetError, match="more than 5 rows"):
        SH.read_rows(content, 10)


def test_read_rows_refuses_a_missing_column_too_many_rows_and_a_non_workbook():
    with pytest.raises(SH.SheetError, match="Missing column"):
        SH.read_rows(_xlsx(["Country", "File name"], ["S", "a.jpg"]), 10)
    with pytest.raises(SH.SheetError, match="more than 1"):
        SH.read_rows(_xlsx(["Country", "Photo type", "File name"], ["S", None, "a"], ["S", None, "b"]), 1)
    with pytest.raises(SH.SheetError, match="not an Excel"):
        SH.read_rows(b"not a workbook", 10)


def test_template_prefills_rows_reads_back_and_keeps_text_as_text():
    row = {"country": "Somewhere", "file_name": "=x1.jpg", "tour_folder": "ZQ-09 A", "folder_path": "ZQ-09 A",
           "credit": "Zz Lens", "sku": "ZQ-09", "src_name": "Tour A", "photo_kind": "body", "sort_order": 2,
           "caption": None, "place_name": None, "place_label": "Some Place", "photo_source": None, "author": None,
           "licence": "no_reuse", "valid_until": date(2027, 1, 31), "identifiable_person": True}
    content = SH.template_bytes([row], POLICY)
    wb = load_workbook(io.BytesIO(content))
    assert wb.sheetnames == ["Photos", "Read me"]
    ws = wb["Photos"]
    assert [c.value for c in ws[2]][:12] == ["Somewhere", "In article", "ZQ-09", "=x1.jpg", 2, "Some Place", None,
                                             None, "Zz Lens", "No reuse", "2027-01-31", "Yes"]
    assert ws["D2"].data_type == "s"
    assert any("1600 pixels" in (c.value or "") for c in wb["Read me"]["A"])
    back = SH.read_rows(content, 10)[0]
    assert back.get("kind") == "In article" and back.get("sku") == "ZQ-09"
    assert SH.template_filename("Sri Lanka") == "aa-photo-import-sri-lanka.xlsx"
