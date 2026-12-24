"""AA-1414 (CIS 548) — the link service: the one place that decides and writes which tour a Drive photo folder belongs
to (shared.photo_folder_link) and moves the folder's photos with it.

    load_context        the active tours (titles, length, supplier, places), the SKU index, the settings in force
    plan_folders        what each folder's link should be now: a hand decision first, else the scorer
                        (services/photos/folder_score.py) against the link the folder has. Pure.
    save_plans          writes the link rows; a row somebody changed since it was read is left alone (``version``)
    move_photos         gives the photos of a folder its tour. A photo a person set to another tour alone stays.
    decide_folder       a person's decision (Content > Photos): this tour, a folder of places, no tour, not this
                        candidate, or back to the matcher

Three callers: the photo_sync job (a source that has rows: every walk plans its folders, so new photos follow the folder
and a hand decision outlives a rename), the photo_match job (writes the first rows of a source after a reviewed dry run)
and the decision route. Until a source has rows the sync keeps the old name match (the bootstrap gate, source_open).
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional, Sequence

from services.photos import folder_score as fs
from services.content_workspace.sku_alias import alias_rows
from services.photos.match import (NAME, SKU, SKU_CONFLICT, SKU_DUPLICATE, UNMATCHED, FolderMatch, SkuIndex,
                                   build_sku_index, find_folder_sku)
from services.photos.tour_length import tour_days

PATH_SEP = " › "
BACKFILL_ACTOR = "backfill:AA-1414"          # folders whose photos were all set by hand before CIS 548
R_NO_TOUR = "no_tour"                        # hand: this folder belongs to no tour
R_RENAMED_OTHER_SKU = "renamed_other_sku"    # hand: the folder was renamed to another tour's SKU; the link is kept
R_REJECTED = "candidates_rejected"


def open_flag(photo: str) -> str:
    """SQL: the photo (the table or alias ``photo``) waits for a person because it seems to show another country
    (services/photos/photo_places.py). Every statement that writes place_photo.status keeps such a photo hidden."""
    return (f"EXISTS (SELECT 1 FROM shared.photo_place_review flag WHERE flag.photo_id = {photo}.id "
            "AND flag.kind = 'wrong_country' AND flag.state = 'open')")


HAND_RULE = "hand"                           # FolderMatch.rule of a folder a person decided

# Every title a tour has had: a folder often carries an older one.
TOURS_SQL = """
    SELECT rt.tour_id::text AS tour_id, COALESCE(rt.source_group_id, rt.tour_id)::text AS source_key, rt.src_name,
           rt.duration, rt.provider, rt.sku, rt.country_iso2,
           (SELECT array_agg(DISTINCT gc.aa_name::text) FROM silver_aa_internal.generated_content gc
             WHERE gc.tour_id = rt.tour_id AND btrim(coalesce(gc.aa_name, '')) <> '') AS titles
      FROM silver_aa_internal.raw_tours rt
     WHERE rt.source_status = 'active' AND rt.deleted_at IS NULL
     ORDER BY rt.tour_id"""
PLACES_SQL = """
    SELECT tp.source_id, array_agg(DISTINCT tp.name) || array_agg(DISTINCT d.name) AS places
      FROM geo.tour_place tp
      LEFT JOIN shared.destinations d ON d.id = tp.destination_id AND d.duplicate_of IS NULL
     WHERE tp.source_id = ANY($1::text[])
     GROUP BY tp.source_id"""
_LINK_COLUMNS = """l.drive_folder_id, l.drive_source_id::text AS drive_source_id, l.folder_path, l.folder_name,
           l.photos, l.state, l.tour_id::text AS tour_id, l.tour_source_key, l.rule, l.score::float AS score, l.reason,
           l.candidates::text AS candidates, l.rejected_tours::text[] AS rejected_tours, l.decided_by, l.decided_at,
           l.decided_name, l.version"""
# The rows of these sources, and of these folders wherever they were (a folder moved to another source keeps its
# row).
LINKS_SQL = f"""SELECT {_LINK_COLUMNS} FROM shared.photo_folder_link l
                 WHERE l.drive_source_id = ANY($1::uuid[]) OR l.drive_folder_id = ANY($2::text[])"""
LINK_FOR_UPDATE_SQL = f"""SELECT {_LINK_COLUMNS} FROM shared.photo_folder_link l WHERE l.drive_folder_id = $1
                           FOR UPDATE"""
SOURCE_OPEN_SQL = "SELECT EXISTS (SELECT 1 FROM shared.photo_folder_link WHERE drive_source_id = $1::uuid) AS open"
# Tours other folders hold: given by a person anywhere, or by a similar name in a source that is not being planned now.
# A folder that holds no photos any more (emptied, or deleted in Drive) claims nothing.
HELD_SQL = """SELECT drive_folder_id, tour_id::text AS tour_id, state FROM shared.photo_folder_link
               WHERE tour_id IS NOT NULL AND photos > 0
                 AND (state = 'hand' OR (state IN ('auto', 'confirm') AND rule IN ('head', 'fuzzy')))"""
SOURCE_OF_FOLDER_SQL = """
    SELECT s.id::text AS source_id, s.kind, s.supplier_hint, s.country_iso2, c.name AS country
      FROM shared.drive_source s JOIN shared.countries c ON c.iso2 = s.country_iso2 WHERE s.id = $1::uuid"""

# $5 NULL keeps the photo count. $11 the version read (0: no row was there); another version = somebody decided
# meanwhile: nothing is written. $17 the link changed, $18 a person decides now (else decided_at stays).
SAVE_SQL = """
    INSERT INTO shared.photo_folder_link AS l (drive_folder_id, drive_source_id, folder_path, folder_name, photos,
        state, tour_id, tour_source_key, rule, score, reason, candidates, scorer_version, decided_by, decided_at,
        decided_name)
    VALUES ($1, $2::uuid, $3, $4, coalesce($5::int, 0), $6, $7::uuid, $8, $9, $10::float8::numeric(4,3), $12,
            $13::jsonb, $14, $15, CASE WHEN $15::text IS NULL THEN NULL ELSE now() END, $16)
    ON CONFLICT (drive_folder_id) DO UPDATE SET
        drive_source_id = EXCLUDED.drive_source_id, folder_path = EXCLUDED.folder_path,
        folder_name = EXCLUDED.folder_name, photos = coalesce($5::int, l.photos), state = EXCLUDED.state,
        tour_id = EXCLUDED.tour_id, tour_source_key = EXCLUDED.tour_source_key, rule = EXCLUDED.rule,
        score = EXCLUDED.score, reason = EXCLUDED.reason, candidates = EXCLUDED.candidates,
        scorer_version = EXCLUDED.scorer_version, decided_by = EXCLUDED.decided_by,
        decided_at = CASE WHEN EXCLUDED.decided_by IS NULL THEN NULL WHEN $18 THEN now()
                          ELSE coalesce(l.decided_at, now()) END,
        decided_name = EXCLUDED.decided_name, last_seen_at = now(),
        version = l.version + CASE WHEN $17 THEN 1 ELSE 0 END,
        updated_at = CASE WHEN $17 THEN now() ELSE l.updated_at END
     WHERE l.version = $11
    RETURNING l.version"""
# Folders of a source a COMPLETE walk did not see any more hold no photos (the row and a hand decision stay).
EMPTY_SQL = """UPDATE shared.photo_folder_link SET photos = 0
                WHERE drive_source_id = $1::uuid AND NOT (drive_folder_id = ANY($2::text[])) AND photos > 0"""

# The photos a folder's link moves: the automatic ones and, when $5, the hand-set ones that are on the folder's previous
# tour ($6). $5 is true when the link was a person's (they followed it) and when a person decides about the folder now
# (decide_folder). A photo a person set to another tour alone, and a rejected one, stay. What belongs to the old tour is
# cleared with it: its cover / in-article role, and a place matched automatically against its itinerary. A photo flagged
# as another country's stays hidden.
MOVE_PHOTOS_SQL = f"""
    UPDATE shared.place_photo p
       SET tour_id = $2::uuid, match_source = $3, tour_match_rule = $4, updated_at = now(),
           photo_kind = CASE WHEN p.tour_id IS DISTINCT FROM $2::uuid AND p.photo_kind IN ('tour_cover', 'body')
                             THEN NULL ELSE p.photo_kind END,
           sort_order = CASE WHEN p.tour_id IS DISTINCT FROM $2::uuid AND p.photo_kind IN ('tour_cover', 'body')
                             THEN NULL ELSE p.sort_order END,
           destination_id = CASE WHEN p.tour_id IS DISTINCT FROM $2::uuid
                                      AND p.destination_match_source IS DISTINCT FROM 'manual'
                                 THEN NULL ELSE p.destination_id END,
           destination_match_source = CASE WHEN p.tour_id IS DISTINCT FROM $2::uuid
                                                AND p.destination_match_source IS DISTINCT FROM 'manual'
                                           THEN NULL ELSE p.destination_match_source END,
           status = CASE WHEN p.status IN ('gone', 'error') THEN p.status
                         WHEN {open_flag("p")} THEN 'unmatched'
                         WHEN $2::uuid IS NOT NULL THEN 'matched'
                         WHEN p.destination_id IS NOT NULL AND p.destination_match_source = 'manual' THEN 'matched'
                         ELSE 'unmatched' END
     WHERE p.drive_folder_id = $1 AND p.status <> 'rejected'
       AND (p.match_source = 'auto' OR ($5::boolean AND p.tour_id = $6::uuid))
       AND (p.tour_id, p.match_source, p.tour_match_rule) IS DISTINCT FROM ($2::uuid, $3::text, $4::text)
    RETURNING p.id"""
KEPT_PHOTOS_SQL = """
    SELECT count(*) AS n FROM shared.place_photo
     WHERE drive_folder_id = $1 AND status NOT IN ('rejected', 'gone') AND match_source = 'manual'
       AND tour_id IS NOT NULL AND tour_id IS DISTINCT FROM $2::uuid"""
FILES_SQL = """SELECT file_name FROM shared.place_photo
                WHERE drive_folder_id = $1 AND status <> 'gone' ORDER BY file_name"""
TOUR_SQL = """SELECT tour_id::text AS tour_id, COALESCE(source_group_id, tour_id)::text AS source_key, src_name
                FROM silver_aa_internal.raw_tours
               WHERE tour_id = $1::uuid AND source_status = 'active' AND deleted_at IS NULL"""

SOURCE_KEYS_SQL = """SELECT tour_id::text AS tour_id, COALESCE(source_group_id, tour_id)::text AS source_key
                       FROM silver_aa_internal.raw_tours WHERE tour_id = ANY($1::uuid[])"""


class LinkError(Exception):
    """A decision that cannot be made: the HTTP status, the message, and the row as it is now (a stale version)."""

    def __init__(self, status: int, detail: str, row: Optional[dict] = None):
        super().__init__(status, detail, row)
        self.status, self.detail, self.row = status, detail, row


@dataclass(frozen=True)
class Source:
    source_id: str
    kind: str
    country_iso2: str
    country: str
    supplier_hint: Optional[str] = None


@dataclass(frozen=True)
class SeenFolder:
    """A folder as a walk (or the stored photos) shows it. For a folder without a link row yet: ``current``, the tour
    its automatic photos have, or ``hand_tour``, the one tour a person set every photo of it to (each with its key)."""
    folder_id: str
    source: Source
    path: tuple[str, ...]
    files: tuple[str, ...]
    current: Optional[str] = None
    current_key: Optional[str] = None
    hand_tour: Optional[str] = None
    hand_key: Optional[str] = None

    @property
    def name(self) -> Optional[str]:
        return self.path[-1] if self.path else None


@dataclass
class Plan:
    """The link a folder gets, against the row it had."""
    seen: SeenFolder
    state: str
    tour_id: Optional[str]
    source_key: Optional[str]
    rule: Optional[str]
    score: Optional[float]
    reason: Optional[str]
    candidates: list
    action: str                                  # hand | keep | link | switch | confirm | remove | none
    previous_tour: Optional[str] = None
    previous_hand: bool = False
    read_version: int = 0
    changed: bool = True
    decided_by: Optional[str] = None
    decided_name: Optional[str] = None
    decided_now: bool = False                    # a person's decision, not one that is carried on
    conflict: Optional[str] = None               # SKU_DUPLICATE | SKU_CONFLICT, for the folder report
    sku: Optional[str] = None
    skus: tuple = ()
    photos: Optional[int] = None                 # None: not counted now (the row keeps its count)

    @property
    def hand(self) -> bool:
        return self.state == fs.HAND

    def folder_match(self) -> FolderMatch:
        """The link as the sync writes it on the photos and reports it (services/photos/match.py). Its tour is always
        the tour of the link row: a link kept to confirm although the SKU is unclear keeps its photos."""
        if self.hand:
            return FolderMatch(HAND_RULE, self.tour_id, self.sku)
        if self.tour_id:
            return FolderMatch(SKU if self.rule == fs.RULE_SKU else NAME, self.tour_id, self.sku, self.skus)
        if self.conflict:
            return FolderMatch(self.conflict, None, self.sku, self.skus)
        return FolderMatch(UNMATCHED)


@dataclass
class Context:
    tours: fs.TourIndex
    skus: SkuIndex
    policy: fs.MatchPolicy
    name_match: bool
    held: list = field(default_factory=list)     # HELD_SQL rows


# ── reads ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _tour(row, places: Mapping[str, Sequence]) -> fs.Tour:
    names = [row["src_name"]] + sorted(t for t in (row["titles"] or []) if t != row["src_name"])
    names = tuple(n for n in names if n and n.strip())
    return fs.Tour(row["tour_id"], row["source_key"], names, tour_days(row["duration"], row["src_name"]),
                   (row["country_iso2"] or "").strip(), row["provider"], row["sku"],
                   fs.place_text(places.get(row["source_key"], ()), names))


async def load_context(conn, *, name_match: Optional[bool] = None) -> Context:
    """Every active tour with its titles and places, and the settings in force (read once per run)."""
    from services.photos.policy import match_policy, name_fallback
    from services.places.store import _catalog_fetch

    rows = await _catalog_fetch(conn, TOURS_SQL)
    places = {r["source_id"]: r["places"] for r in await conn.fetch(PLACES_SQL, [r["source_key"] for r in rows])}
    index = fs.TourIndex(_tour(r, places) for r in rows)
    skus = build_sku_index([*((t.tour_id, t.sku) for t in index.tours.values()), *await alias_rows(conn)])
    return Context(index, skus, await match_policy(),
                   await name_fallback() if name_match is None else bool(name_match),
                   [dict(r) for r in await conn.fetch(HELD_SQL)])


async def source_open(conn, source_id: Optional[str]) -> bool:
    """The bootstrap gate: the source has link rows (a reviewed photo_match apply wrote them)."""
    if not source_id:
        return False
    rows = await conn.fetch(SOURCE_OPEN_SQL, source_id)
    return bool(rows and rows[0]["open"])


def link_row(row) -> dict:
    d = dict(row)
    d["candidates"] = json.loads(d["candidates"] or "[]")
    d["rejected_tours"] = [str(t) for t in d["rejected_tours"] or []]
    return d


async def _source_keys(conn, tour_ids: Iterable[str]) -> dict[str, str]:
    """tour id -> its source key, for any version of a tour (a superseded one too); a deleted tour is its own key."""
    ids = sorted({str(t) for t in tour_ids})
    if not ids:
        return {}
    return {t: t for t in ids} | {r["tour_id"]: r["source_key"] for r in await conn.fetch(SOURCE_KEYS_SQL, ids)}


async def load_links(conn, source_ids: Iterable[str], folder_ids: Iterable[str]) -> dict[str, dict]:
    """The link rows, each with ``rejected_keys``: the source keys of the tours a person ruled out, so that a new
    version of such a tour stays ruled out."""
    rows = [link_row(r) for r in await conn.fetch(LINKS_SQL, sorted(set(source_ids)),
                                                  sorted({f for f in folder_ids if f}))]
    keys = await _source_keys(conn, (t for r in rows for t in r["rejected_tours"]))
    return {r["drive_folder_id"]: {**r, "rejected_keys": sorted({keys[t] for t in r["rejected_tours"]})} for r in rows}


# ── planning (pure) ───────────────────────────────────────────────────────────────────────────────────────────────
def linked_by_hand(row: Mapping) -> bool:
    """A person gave the folder a TOUR ("no tour" and "a folder of places" are hand decisions without one)."""
    return row["state"] == fs.HAND and row["rule"] == fs.RULE_HAND


def _active_version(tours: fs.TourIndex, tour_id: Optional[str], source_key: Optional[str]) -> Optional[str]:
    """The active version of a linked tour: itself, or the version that replaced it (a re-upload)."""
    if tour_id in tours.tours:
        return tour_id
    newer = tours.by_source_key.get(source_key or "")
    return newer.tour_id if newer else None


def _hand_plan(seen: SeenFolder, row: Optional[dict], ctx: Context) -> Plan:
    """A person's decision is kept: a new version of its tour is followed, a rename is only reported."""
    found = find_folder_sku(seen.name, ctx.skus)
    if row is None:
        tour_id = _active_version(ctx.tours, seen.hand_tour, seen.hand_key) or seen.hand_tour
        return Plan(seen, fs.HAND, tour_id, seen.hand_key, fs.RULE_HAND, None, None, [], "hand", seen.hand_tour, True,
                    0, True, BACKFILL_ACTOR, seen.name, sku=found.sku)
    linked = linked_by_hand(row)
    tour_id = _active_version(ctx.tours, row["tour_id"], row["tour_source_key"]) or row["tour_id"] if linked else None
    reason = row["reason"]
    if linked:
        named = ctx.skus.tours.get(found.sku or "")
        reason = R_RENAMED_OTHER_SKU if named and named != tour_id else None
    plan = Plan(seen, fs.HAND, tour_id, row["tour_source_key"], row["rule"], None, reason, [], "hand", row["tour_id"],
                linked, row["version"], True, row["decided_by"], row["decided_name"], sku=found.sku)
    plan.changed = (tour_id, reason) != (row["tour_id"], row["reason"])
    return plan


def _rejected(row: Mapping, tours: fs.TourIndex) -> frozenset[str]:
    """The tours a person ruled out for the folder, with the active version of each (a re-upload changes the id)."""
    keys = set(row.get("rejected_keys") or ())
    active = (t.tour_id for t in tours.tours.values() if t.source_key in keys) if keys else ()
    return frozenset(row["rejected_tours"]).union(active)


def _score_folder(seen: SeenFolder, row: Optional[dict], ctx: Context) -> fs.Folder:
    rejected = _rejected(row, ctx.tours) if row else frozenset()
    current = _active_version(ctx.tours, row["tour_id"], row["tour_source_key"]) if row else (
        _active_version(ctx.tours, seen.current, seen.current_key))
    return fs.Folder(seen.folder_id, seen.path, seen.source.country_iso2, seen.source.country, seen.files,
                     seen.source.supplier_hint, seen.source.kind == "place_library", rejected,
                     None if current in rejected else current)


def _row_key(state, tour_id, rule, reason, candidates) -> tuple:
    return state, tour_id, rule, reason, tuple(c["tour_id"] for c in candidates)


def _auto_plan(seen: SeenFolder, row: Optional[dict], settled: fs.Settled, ctx: Context) -> Plan:
    tour = settled.tour
    candidates = [c.as_dict() for c in settled.candidates]
    had = row["tour_id"] if row else seen.current
    plan = Plan(seen, settled.state, tour.tour_id if tour else None, tour.source_key if tour else None,
                settled.rule, settled.score, settled.reason, candidates, settled.action, had, False,
                row["version"] if row else 0)
    if had and not settled.folder.current:       # the tour it had is not active any more, or a person ruled it out
        plan.action = "switch" if tour else "remove"
    if row:
        plan.changed = _row_key(plan.state, plan.tour_id, plan.rule, plan.reason, candidates) != _row_key(
            row["state"], row["tour_id"], row["rule"], row["reason"], row["candidates"])
        plan.previous_hand = linked_by_hand(row)
    found = find_folder_sku(seen.name, ctx.skus)
    plan.sku, plan.skus = found.sku, found.conflict
    plan.conflict = {fs.R_SKU_DUPLICATE: SKU_DUPLICATE, fs.R_SKU_CONFLICT: SKU_CONFLICT}.get(settled.reason or "")
    return plan


def plan_folders(seen: Iterable[SeenFolder], links: Mapping[str, dict], ctx: Context) -> list[Plan]:
    """The link of every folder, all of them decided together (two folders that want one tour see each other)."""
    seen = sorted(seen, key=lambda s: (s.source.source_id, s.path, s.folder_id))
    plans: dict[str, Plan] = {}
    scored: list[tuple[SeenFolder, fs.Folder]] = []
    for s in seen:
        row = links.get(s.folder_id)
        if (row and row["state"] == fs.HAND) or (row is None and s.hand_tour):
            plans[s.folder_id] = _hand_plan(s, row, ctx)
        else:
            scored.append((s, _score_folder(s, row, ctx)))
    planned = {s.folder_id for s in seen}
    by_hand = {p.tour_id for p in plans.values() if p.tour_id}
    by_hand |= {h["tour_id"] for h in ctx.held if h["state"] == fs.HAND and h["drive_folder_id"] not in planned}
    elsewhere = {h["tour_id"] for h in ctx.held if h["state"] != fs.HAND and h["drive_folder_id"] not in planned}
    answers = fs.decide([f for _s, f in scored], ctx.tours, ctx.skus, ctx.policy, name_match=ctx.name_match,
                        taken_by_hand=by_hand, wanted_elsewhere=elsewhere)
    for (s, _f), answer in zip(scored, answers):
        plans[s.folder_id] = _auto_plan(s, links.get(s.folder_id), fs.settle(answer, ctx.policy), ctx)
    for p in plans.values():
        p.photos = len(p.seen.files)
    return [plans[s.folder_id] for s in seen]


# ── writes ────────────────────────────────────────────────────────────────────────────────────────────────────────
def photo_values(state: str, tour_id: Optional[str], rule: Optional[str]) -> tuple[Optional[str], str, Optional[str]]:
    """(tour, match_source, tour_match_rule) the photos of a folder with this link carry. A hand link is 'manual' on the
    photos too, so a rollback of this code keeps it; every scored rule is stored as 'name' (CHECK of CIS 528)."""
    if not tour_id:
        return None, "auto", None
    if state == fs.HAND:
        return tour_id, "manual", None
    return tour_id, "auto", SKU if rule == fs.RULE_SKU else NAME


async def move_photos(conn, folder_id: str, state: str, tour_id: Optional[str], rule: Optional[str], *,
                      was_hand: bool, previous_tour: Optional[str]) -> int:
    """Photos changed."""
    tour, source, match_rule = photo_values(state, tour_id, rule)
    return len(await conn.fetch(MOVE_PHOTOS_SQL, folder_id, tour, source, match_rule, was_hand, previous_tour))


async def save_plan(conn, plan: Plan) -> Optional[int]:
    """The row's version, or None when somebody changed it since it was read (then nothing was written)."""
    s = plan.seen
    return await conn.fetchval(
        SAVE_SQL, s.folder_id, s.source.source_id, PATH_SEP.join(s.path), s.name, plan.photos, plan.state, plan.tour_id,
        plan.source_key, plan.rule, plan.score, plan.read_version, plan.reason, json.dumps(plan.candidates),
        fs.SCORER_VERSION, plan.decided_by, plan.decided_name, plan.changed, plan.decided_now)


async def save_plans(conn, plans: Iterable[Plan]) -> list[Plan]:
    """Write every plan's row; the plans whose row was changed meanwhile come back (their row now is the truth)."""
    return [p for p in plans if await save_plan(conn, p) is None]


async def restore_source(conn, source_id: str) -> int:
    """Give the photos of every folder of a source the link of its row again: a sync that still used the name match
    ended after the source got its links. Returns the photos moved."""
    moved = 0
    for row in (await load_links(conn, [source_id], ())).values():
        moved += await move_photos(conn, row["drive_folder_id"], row["state"], row["tour_id"], row["rule"],
                                   was_hand=linked_by_hand(row), previous_tour=row["tour_id"])
    return moved


async def restore_decided(conn, plans: Iterable[Plan]) -> int:
    """Folders a person decided while this run was writing: their photos get the link the row has now. The photos the
    run wrote carry the plan's tour, as 'manual' when the plan was a hand link, so that is the tour they are moved from.
    Returns the photos moved."""
    plans = list(plans)
    rows = await load_links(conn, (), [p.seen.folder_id for p in plans]) if plans else {}
    moved = 0
    for p in plans:
        row = rows[p.seen.folder_id]
        moved += await move_photos(conn, p.seen.folder_id, row["state"], row["tour_id"], row["rule"],
                                   was_hand=p.hand and bool(p.tour_id), previous_tour=p.tour_id)
    return moved


async def move_plans(conn, plans: Iterable[Plan]) -> int:
    moved = 0
    for p in plans:
        moved += await move_photos(conn, p.seen.folder_id, p.state, p.tour_id, p.rule, was_hand=p.previous_hand,
                                   previous_tour=p.previous_tour)
    return moved


# ── the sync of one source ────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class SyncLinks:
    """The links of one photo_sync run: what each folder of the walk gets, and the rows read before it."""
    ctx: Context
    plans: dict[str, Plan]
    rows: dict[str, dict]

    def followed_folder(self, old: Mapping) -> bool:
        """A photo set by hand only because its folder was: it follows the folder (and a new version of its tour). One a
        person set alone has another tour than its folder's link."""
        row = self.rows.get(old.get("drive_folder_id") or "")
        tour = str(old["tour_id"]) if old.get("tour_id") else None
        return bool(row) and linked_by_hand(row) and tour == row["tour_id"]


async def plan_sync(conn, source_id: str, photos, existing: Mapping[str, Mapping],
                    name_match: Optional[bool]) -> Optional[SyncLinks]:
    """The links for the folders of a walk, or None while the source has no row (the bootstrap gate)."""
    if not await source_open(conn, source_id):
        return None
    files: dict[str, list] = {}
    paths: dict[str, tuple] = {}
    for w in photos:
        if w.folder_id:
            files.setdefault(w.folder_id, []).append(w.file.name)
            paths[w.folder_id] = tuple(w.path)
    source = await _one_source(conn, source_id)
    rows = await load_links(conn, [source_id], [*files, *(o.get("drive_folder_id") for o in existing.values())])
    ctx = await load_context(conn, name_match=name_match)
    seen = [SeenFolder(f, source, paths[f], tuple(names)) for f, names in files.items()]
    plans = await asyncio.to_thread(plan_folders, seen, rows, ctx)
    return SyncLinks(ctx, {p.seen.folder_id: p for p in plans}, rows)


async def save_sync(conn, source_id: str, links: Optional[SyncLinks], complete: bool) -> dict:
    """After the photos of a run are written: the link rows, and the photos the run did not write (deferred, too large)
    of a folder whose tour changed. A folder somebody decided during the run keeps that decision."""
    if links is None:
        # a photo_match apply may have opened the source while this run still used the name match
        restored = await restore_source(conn, source_id) if await source_open(conn, source_id) else 0
        return {"restored": restored}
    async with conn.transaction():
        meanwhile = await save_plans(conn, links.plans.values())
        left = {p.seen.folder_id for p in meanwhile}
        await move_plans(conn, [p for p in links.plans.values() if p.changed and p.seen.folder_id not in left])
        restored = await restore_decided(conn, meanwhile)
        if complete:
            await conn.execute(EMPTY_SQL, source_id, sorted(links.plans))
    return {"restored": restored, "decided_meanwhile": len(meanwhile)}


# ── what a run reports ────────────────────────────────────────────────────────────────────────────────────────────
def _tour_item(tours: fs.TourIndex, tour_id: Optional[str]) -> Optional[dict]:
    t = tours.tours.get(tour_id or "")
    if t:
        return {"tour_id": tour_id, "name": t.name, "days": t.days}
    return {"tour_id": tour_id} if tour_id else None


def describe(plan: Plan, ctx: Context) -> dict:
    """One folder of a job result: what it had, what it gets and why."""
    return {"drive_folder_id": plan.seen.folder_id, "country": plan.seen.source.country,
            "folder": PATH_SEP.join(plan.seen.path), "photos": plan.photos, "action": plan.action, "state": plan.state,
            "rule": plan.rule, "score": plan.score, "reason": plan.reason,
            "from": _tour_item(ctx.tours, plan.previous_tour),
            "to": _tour_item(ctx.tours, plan.tour_id), "candidates": plan.candidates}


def is_change(plan: Plan) -> bool:
    """A folder to look at after a run: its tour changed, it is new in the review list, or its hand link changed."""
    if plan.hand:
        return plan.changed and plan.read_version > 0
    return plan.action in ("link", "switch", "remove") or (plan.changed and plan.state in (fs.REVIEW, fs.CONFIRM))


# ── a person's decision ───────────────────────────────────────────────────────────────────────────────────────────
ACTIONS = ("link", "library", "no_tour", "reject_candidate", "reopen")


async def _one_source(conn, source_id: str) -> Source:
    r = await conn.fetchrow(SOURCE_OF_FOLDER_SQL, source_id)
    return Source(r["source_id"], r["kind"], r["country_iso2"].strip(), r["country"], r["supplier_hint"])


async def _hand_decision(conn, row: dict, action: str, tour_id: Optional[str], actor: str) -> Plan:
    tour = None
    if action == "link":
        tour = await conn.fetchrow(TOUR_SQL, tour_id)
        if tour is None:
            raise LinkError(422, "This tour is not active in CIS")
    seen = SeenFolder(row["drive_folder_id"], await _one_source(conn, row["drive_source_id"]),
                      tuple(p for p in row["folder_path"].split(PATH_SEP) if p), ())
    reason = None if tour else fs.LIBRARY if action == "library" else R_NO_TOUR
    return Plan(seen, fs.HAND, tour["tour_id"] if tour else None, tour["source_key"] if tour else None,
                fs.RULE_HAND if tour else None, None, reason, [], "hand", row["tour_id"], linked_by_hand(row),
                row["version"], True, actor, row["folder_name"], decided_now=True)


async def _ask_matcher(conn, row: dict) -> Plan:
    """Score one folder again, with what a person ruled out and the link it has."""
    seen = SeenFolder(row["drive_folder_id"], await _one_source(conn, row["drive_source_id"]),
                      tuple(p for p in row["folder_path"].split(PATH_SEP) if p),
                      tuple(r["file_name"] for r in await conn.fetch(FILES_SQL, row["drive_folder_id"])))
    ctx = await load_context(conn)
    asked = {**row, "state": fs.REVIEW} if row["state"] == fs.HAND else row
    plan = (await asyncio.to_thread(plan_folders, [seen], {seen.folder_id: asked}, ctx))[0]
    plan.previous_hand, plan.changed, plan.photos = linked_by_hand(row), True, None
    return plan


SET_REJECTED_SQL = "UPDATE shared.photo_folder_link SET rejected_tours = $2::uuid[] WHERE drive_folder_id = $1"


def _against_old_tour(action: str, tour_id: Optional[str], old_tour: Optional[str]) -> bool:
    """A person says the folder does not belong to the tour it had: the photos set to that tour by hand leave it too.
    (When the matcher moves a folder on its own, they stay: the last person to look chose that tour.)"""
    if action == "reject_candidate":
        return bool(old_tour) and str(tour_id) == old_tour
    return action in ("link", "library", "no_tour")


async def lock_folder(conn, folder_id: Optional[str]) -> None:
    """Take the folder's link row before any photo of it is written: every writer locks the link first, then the photos
    (the assign route wrote its photo first and could deadlock with a decision on the same folder)."""
    if folder_id:
        await conn.fetch("SELECT 1 FROM shared.photo_folder_link WHERE drive_folder_id = $1 FOR UPDATE", folder_id)


async def decide_folder(conn, folder_id: str, action: str, *, actor: str, tour_id: Optional[str] = None,
                        version: Optional[int] = None) -> dict:
    """Apply one decision in the caller's transaction: the link row and the folder's photos together. ``version``: the
    row the person saw (None: the caller has no row to compare, e.g. a photo assigned with its whole folder). Returns
    {before, after, photos_moved, photos_kept} (kept: photos set to another tour by hand, alone)."""
    found = await conn.fetchrow(LINK_FOR_UPDATE_SQL, folder_id)
    if found is None:
        raise LinkError(404, "This folder has no link row yet: run the folder match first")
    row = link_row(found)
    if version is not None and version != row["version"]:
        raise LinkError(409, "This folder was changed by somebody else: look at it again", row)
    if action in ("link", "reject_candidate") and not tour_id:
        raise LinkError(422, "Give the tour")
    rejected = set(row["rejected_tours"])
    keys = await _source_keys(conn, rejected | ({str(tour_id)} if tour_id else set()))
    if action == "link":        # with every older version of this tour
        rejected = {t for t in rejected if keys[t] != keys[str(tour_id)]}
    elif action == "reject_candidate":
        if row["state"] == fs.HAND:
            raise LinkError(422, "A person decided this folder: reopen it first")
        rejected.add(str(tour_id))
    row["rejected_tours"], row["rejected_keys"] = sorted(rejected), sorted({keys[t] for t in rejected})
    if action in ("link", "library", "no_tour"):
        plan = await _hand_decision(conn, row, action, tour_id, actor)
    else:
        plan = await _ask_matcher(conn, row)
    await conn.execute(SET_REJECTED_SQL, folder_id, row["rejected_tours"])
    await save_plan(conn, plan)
    moved = await move_photos(conn, folder_id, plan.state, plan.tour_id, plan.rule,
                              was_hand=plan.previous_hand or _against_old_tour(action, tour_id, row["tour_id"]),
                              previous_tour=plan.previous_tour)
    kept = await conn.fetchval(KEPT_PHOTOS_SQL, folder_id, plan.tour_id)
    after = link_row(await conn.fetchrow(LINK_FOR_UPDATE_SQL, folder_id))
    return {"before": link_row(found), "after": after, "photos_moved": moved, "photos_kept": int(kept or 0)}


def _short(row: dict) -> dict:
    return {k: row[k] for k in ("state", "tour_id", "rule", "reason", "rejected_tours", "version")}


async def audit_decision(conn, folder_id: str, action: str, done: dict, actor: str) -> None:
    """One acp_shared.audit_log row for a decision (the result of :func:`decide_folder`). The caller writes it last in
    its transaction: the audit trigger holds a transaction lock (QRY-4)."""
    from services.acp_shared.audit_log import PlatformAuditAction, write_audit_log

    await write_audit_log(conn, tenant_id=None, actor=actor, action=PlatformAuditAction.PHOTO_FOLDER_DECIDED,
                          resource_type="photo_folder", resource_id=folder_id,
                          details={"decision": action, "before": _short(done["before"]), "after": _short(done["after"]),
                                   "photos_moved": done["photos_moved"], "photos_kept": done["photos_kept"]})
