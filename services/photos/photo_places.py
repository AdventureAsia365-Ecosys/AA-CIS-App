"""AA-1414 (CIS 548, 551) — the place of every photo of a Drive source, and the photos of another country: the one place
that plans and writes them (shared.place_photo.destination_id, shared.photo_place_review).

    load_world       the usable places of every country (and, AA-1458, the unlocated place names of the tours' days, to
                     tell another country only), what people decided per label, the tours' places and routes
    plan_photos      what each photo gets. Pure. In this order: a place set by hand is never touched; the places of the
                     photo's own tour (match.resolve_destination, unchanged); the places of its country
                     (services/photos/place_match.py); another country (a flag); a question; nothing
    apply_plans      writes them in one transaction
    settle_photos    what a decision does to its photos (services/photos/place_decisions.py and a later photo that
                     follows one)

Two callers: the photo_match job (parts ``places`` and ``flags``, DRY RUN by default) and the photo_sync of a source,
once the setting cis.photos.place_match_on_sync is on. Both work on the stored photos of a source whose folders are
linked: which photos belong to a tour must be known first.

A flag (kind ``wrong_country``) hides the photo: its status becomes ``unmatched`` (the tour is kept), which takes it out
of both photo views, the photo picker and every cover, until a person decides. The photo_sync and the folder links keep
it hidden (folder_links.open_flag).
"""
from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

from services.photos import folder_score as fs
from services.photos import place_match as pm
from services.photos.folder_links import PATH_SEP, source_open
from services.photos.match import MATCHED, place_label, resolve_destination
from services.places.names import name_norm

WRONG_COUNTRY, PLACE, NO_PLACE = "wrong_country", "place", "no_place"
OPEN, ACCEPTED, SET, DISMISSED = "open", "accepted", "set", "dismissed"
PLACES, FLAGS = "places", "flags"                       # the parts of a run
PLACE_LIBRARY_SOURCE = "place_library"                  # shared.drive_source.kind of a flat folder of places
KINDS_OF = {PLACES: (PLACE, NO_PLACE), FLAGS: (WRONG_COUNTRY,)}

SYSTEM = "system:"
MATCHER = SYSTEM + "photo_match"          # decided_by of a question that answered itself (a renamed file, a new place)
R_RESOLVED = "resolved"
R_ONE_PHOTO = "one_photo"                 # decided for this photo alone (the assign route): later ones are asked
R_REJECTED = "rejected"                   # these photos were rejected: a later one with the label is asked again
R_TOUR_PLACE = "tour_place"               # rule: a place of the photo's own tour

# what a photo gets
AUTO, ASK, FOLLOW, CLOSE, KEEP = "auto", "ask", "follow", "close", "keep"

LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('shared.photo_place_review'))"
# The usable places with their other names: itinerary spellings, and the names of the places merged into them.
PLACES_SQL = """
    WITH spelled AS (
        SELECT tp.destination_id AS id, tp.name FROM geo.tour_place tp WHERE tp.destination_id IS NOT NULL
        UNION SELECT m.duplicate_of, m.name FROM shared.destinations m WHERE m.duplicate_of IS NOT NULL
    ), aliases AS (SELECT s.id, array_agg(DISTINCT s.name) AS names FROM spelled s GROUP BY s.id)
    SELECT d.id::text AS id, d.name, d.country_iso2, a.names AS aliases
      FROM shared.destinations d LEFT JOIN aliases a ON a.id = d.id
     WHERE d.duplicate_of IS NULL AND d.geo_status <> 'suspect' AND d.country_iso2 IS NOT NULL"""
# AA-1458: the place names of the tours' days that have no located place (a region the geocoder refuses, a town never
# located), with the country the tour source gives each. They only tell another country in a photo name.
UNLOCATED_SQL = """
    SELECT DISTINCT tp.name, tp.country FROM geo.tour_place tp
     WHERE tp.destination_id IS NULL AND btrim(tp.name) <> '' AND btrim(tp.country) <> ''"""
# The latest decision of each label. Not inherited: what was decided for one photo alone, a rejection, the
# matcher's own.
DECIDED_SQL = f"""
    SELECT DISTINCT ON (r.source_country_iso2, r.kind, r.label_key)
           r.source_country_iso2 AS iso2, r.kind, r.label_key, r.state, r.reason, r.decided_by, r.decided_at,
           r.found_country_iso2 AS found_iso2, coalesce(d.duplicate_of, d.id)::text AS destination_id
      FROM shared.photo_place_review r LEFT JOIN shared.destinations d ON d.id = r.suggested_destination_id
     WHERE r.source_country_iso2 = ANY($1::text[]) AND r.state <> 'open' AND NOT starts_with(r.decided_by, '{SYSTEM}')
       AND coalesce(r.reason, '') NOT IN ('{R_ONE_PHOTO}', '{R_REJECTED}')
     ORDER BY r.source_country_iso2, r.kind, r.label_key, r.decided_at DESC, r.photo_id"""
ROUTES_SQL = """
    SELECT rt.tour_id::text AS tour_id, rt.country_iso2, rt.src_name,
           (SELECT array_agg(DISTINCT gc.aa_name::text) FROM silver_aa_internal.generated_content gc
             WHERE gc.tour_id = rt.tour_id) AS titles,
           (SELECT jsonb_agg(DISTINCT jsonb_build_object('destination_id', tp.destination_id, 'name', tp.name,
                                                         'country_iso2', d.country_iso2, 'country', tp.country))
              FROM geo.tour_place tp LEFT JOIN shared.destinations d ON d.id = tp.destination_id
             WHERE tp.source_id = COALESCE(rt.source_group_id, rt.tour_id)::text)::text AS places
      FROM silver_aa_internal.raw_tours rt WHERE rt.tour_id = ANY($1::uuid[])"""
PHOTOS_SQL = """
    SELECT p.id::text AS id, p.drive_source_id::text AS source_id, s.country_iso2 AS iso2, s.kind AS source_kind,
           p.drive_folder_id,
           p.folder_path, p.file_name, p.tour_id::text AS tour_id, p.destination_id::text AS destination_id, p.status,
           p.match_source, p.destination_match_source,
           l.state AS folder_state, l.reason AS folder_reason, l.tour_id::text AS folder_tour,
           r.kind AS review_kind, r.state AS review_state,
           r.label_key AS review_label, r.decided_by AS review_by, r.reason AS review_reason,
           r.suggested_destination_id::text AS review_place, r.found_country_iso2 AS review_found
      FROM shared.place_photo p
      JOIN shared.drive_source s ON s.id = p.drive_source_id
      LEFT JOIN shared.photo_folder_link l ON l.drive_folder_id = p.drive_folder_id
      LEFT JOIN shared.photo_place_review r ON r.photo_id = p.id
     WHERE p.drive_source_id = ANY($1::uuid[]) AND p.status IN ('matched', 'unmatched')
     ORDER BY p.drive_source_id, p.folder_path, p.file_name, p.id"""
# The places part of an administrator's photo_match may run on a source: a place library always (it has no tour to know
# first; the dry run is read before the apply), any other source once a reviewed photo_match apply wrote its
# folder links (folder_links.source_open). The night photo_sync keeps to source_open alone (sync_source).
PLACES_OPEN_SQL = """
    SELECT s.kind = 'place_library'
           OR EXISTS (SELECT 1 FROM shared.photo_folder_link l WHERE l.drive_source_id = s.id) AS open
      FROM shared.drive_source s WHERE s.id = $1::uuid"""

# One question or followed decision per photo. A person's decision on the same label is never overwritten; a photo that
# changed since it was read (another tour, a tour given by hand, a place, rejected) is left to the next run.
SAVE_REVIEW_SQL = f"""
    INSERT INTO shared.photo_place_review AS r (photo_id, kind, label_key, source_country_iso2, found_country_iso2,
        suggested_destination_id, candidates, score, reason, state, decided_by, decided_at)
    SELECT x.id, x.kind, x.label_key, x.iso2, x.found, x.place, x.candidates::jsonb, x.score::numeric(4,3), x.reason,
           x.state, x.decided_by, x.decided_at
      FROM unnest($1::uuid[], $2::text[], $3::text[], $4::text[], $5::text[], $6::uuid[], $7::text[], $8::float8[],
                  $9::text[], $10::text[], $11::text[], $12::timestamptz[], $13::uuid[], $14::text[])
           AS x(id, kind, label_key, iso2, found, place, candidates, score, reason, state, decided_by, decided_at,
                tour_id, match_source)
      JOIN shared.place_photo p ON p.id = x.id
     WHERE p.tour_id IS NOT DISTINCT FROM x.tour_id AND p.match_source IS NOT DISTINCT FROM x.match_source
       AND p.destination_id IS NULL
       AND p.status IN ('matched', 'unmatched')
     ORDER BY x.id
    ON CONFLICT (photo_id) DO UPDATE SET
        kind = EXCLUDED.kind, label_key = EXCLUDED.label_key, source_country_iso2 = EXCLUDED.source_country_iso2,
        found_country_iso2 = EXCLUDED.found_country_iso2, suggested_destination_id = EXCLUDED.suggested_destination_id,
        candidates = EXCLUDED.candidates, score = EXCLUDED.score, reason = EXCLUDED.reason, state = EXCLUDED.state,
        decided_by = EXCLUDED.decided_by, decided_at = EXCLUDED.decided_at, updated_at = now()
     WHERE r.state = 'open' OR starts_with(r.decided_by, '{SYSTEM}') OR r.label_key <> EXCLUDED.label_key
    RETURNING r.photo_id::text AS id"""
CLOSE_SQL = f"""
    UPDATE shared.photo_place_review SET state = 'dismissed', decided_by = '{MATCHER}', decided_at = now(),
           reason = '{R_RESOLVED}', updated_at = now()
     WHERE photo_id = ANY($1::uuid[]) AND state = 'open' RETURNING photo_id::text AS id"""
PLACE_PHOTOS_SQL = """
    UPDATE shared.place_photo p SET destination_id = x.place, destination_match_source = 'auto', status = 'matched',
           updated_at = now()
      FROM unnest($1::uuid[], $2::uuid[], $3::uuid[]) AS x(id, place, tour_id)
     WHERE p.id = x.id AND p.destination_id IS NULL AND p.tour_id IS NOT DISTINCT FROM x.tour_id
       AND p.status IN ('matched', 'unmatched')
       AND EXISTS (SELECT 1 FROM shared.destinations d WHERE d.id = x.place AND d.duplicate_of IS NULL)
    RETURNING p.id"""
HIDE_SQL = """UPDATE shared.place_photo SET status = 'unmatched', updated_at = now()
               WHERE id = ANY($1::uuid[]) AND status = 'matched' RETURNING id"""
# The flag is gone and nothing else changed: the photo shows again where it was.
RELEASE_SQL = """UPDATE shared.place_photo SET status = 'matched', updated_at = now()
                  WHERE id = ANY($1::uuid[]) AND status = 'unmatched'
                    AND (tour_id IS NOT NULL OR destination_id IS NOT NULL) RETURNING id"""
# A person gave the photos a place ($2; NULL: only the country is known). $3: the photos that leave their tour with it;
# $4: the place is in another country, so the photo is no country cover of this one.
SETTLE_SQL = """
    UPDATE shared.place_photo p
       SET destination_id = $2::uuid, destination_match_source = CASE WHEN $2::uuid IS NULL THEN NULL ELSE 'manual' END,
           tour_id = CASE WHEN p.id = ANY($3::uuid[]) THEN NULL ELSE p.tour_id END,
           match_source = CASE WHEN p.id = ANY($3::uuid[]) THEN 'manual' ELSE p.match_source END,
           tour_match_rule = CASE WHEN p.id = ANY($3::uuid[]) THEN NULL ELSE p.tour_match_rule END,
           sort_order = CASE WHEN p.id = ANY($3::uuid[]) AND p.photo_kind IN ('tour_cover', 'body')
                             THEN NULL ELSE p.sort_order END,
           photo_kind = CASE WHEN p.id = ANY($3::uuid[]) AND p.photo_kind IN ('tour_cover', 'body') THEN NULL
                             WHEN $4::boolean AND p.photo_kind = 'country_cover' THEN NULL ELSE p.photo_kind END,
           status = CASE WHEN $2::uuid IS NOT NULL OR (p.tour_id IS NOT NULL AND NOT p.id = ANY($3::uuid[]))
                         THEN 'matched' ELSE 'unmatched' END,
           updated_at = now()
     WHERE p.id = ANY($1::uuid[]) AND p.status IN ('matched', 'unmatched') RETURNING p.id"""


@dataclass
class World:
    """What every photo of a run is compared with."""
    policy: pm.PlacePolicy
    places: dict[str, pm.CatalogPlace]
    abroad: pm.WorldIndex
    decided: dict[tuple[str, str, str], dict] = field(default_factory=dict)
    tour_places: dict[str, list] = field(default_factory=dict)
    routes: dict[str, pm.Route] = field(default_factory=dict)
    _countries: dict[str, pm.PlaceIndex] = field(default_factory=dict)
    _folders: dict[tuple, Optional[pm.CatalogPlace]] = field(default_factory=dict)
    _answers: dict[tuple, pm.PlaceAnswer] = field(default_factory=dict)

    def country(self, iso2: str) -> pm.PlaceIndex:
        if iso2 not in self._countries:
            self._countries[iso2] = pm.PlaceIndex(p for p in self.places.values() if p.country_iso2 == iso2)
        return self._countries[iso2]

    def folder(self, iso2: str, path: str) -> Optional[pm.CatalogPlace]:
        if (iso2, path) not in self._folders:
            names = [n for n in path.split(PATH_SEP) if n]
            self._folders[iso2, path] = pm.folder_place(names, self.country(iso2), self.policy)
        return self._folders[iso2, path]

    def answer(self, iso2: str, file_name: str, folder: Optional[pm.CatalogPlace]) -> pm.PlaceAnswer:
        key = (iso2, pm.clean_label(file_name), folder)
        if key not in self._answers:
            self._answers[key] = pm.resolve(file_name, self.country(iso2), self.policy, folder)
        return self._answers[key]


@dataclass
class PhotoPlan:
    """What one photo gets. ``note`` says why nothing is done: has_place, decided, asked (the question is open
    already), on_route (the tour goes to that country), by_hand (a person gave this photo its tour alone), waiting (the
    folder's tour or the tour's places are not known yet), abroad / other_part (for the part that does not run now),
    nothing (a tour photo that names no place)."""
    photo: Mapping[str, Any]
    action: str
    note: Optional[str] = None
    kind: Optional[str] = None
    label_key: str = ""
    label: str = ""
    place: Optional[pm.CatalogPlace] = None
    rule: Optional[str] = None
    score: Optional[float] = None
    reason: Optional[str] = None
    found_iso2: Optional[str] = None
    candidates: tuple[pm.CatalogPlace, ...] = ()
    decision: Optional[dict] = None


# ── reads ─────────────────────────────────────────────────────────────────────────────────────────────────────────
async def load_routes(conn, tour_ids: Iterable[Optional[str]]) -> dict[str, pm.Route]:
    """tour id -> where it goes. A tour whose places are not known yet is left out: its photos are not judged."""
    from services.places.store import _catalog_fetch
    from shared import countries

    ids = sorted({str(t) for t in tour_ids if t})
    out = {}
    for r in await _catalog_fetch(conn, ROUTES_SQL, ids) if ids else []:
        places = json.loads(r["places"] or "[]")
        for p in places:
            named = countries.resolve(p["country"])
            p["country_iso2"] = p["country_iso2"] or (named.iso2 if named else None)
        if places:
            out[r["tour_id"]] = pm.route_of(places, [r["src_name"], *(r["titles"] or [])], r["country_iso2"])
    return out


async def load_places(conn) -> dict[str, pm.CatalogPlace]:
    return {r["id"]: pm.CatalogPlace(r["id"], r["name"], r["country_iso2"].strip(),
                                     tuple(sorted(a for a in (r["aliases"] or []) if a and a != r["name"])))
            for r in await conn.fetch(PLACES_SQL)}


async def load_unlocated(conn, places: Iterable[pm.CatalogPlace]) -> list[pm.CatalogPlace]:
    """The names of UNLOCATED_SQL that are places (services/places/name_filter.py: no route leg, lodging, activity,
    region word or description), keeping their source name and country, and that are not already the name of a usable
    place of that country."""
    from services.places import name_filter
    from shared import countries

    known = {(name_norm(p.name), p.country_iso2) for p in places}
    out: dict[tuple[str, str], pm.CatalogPlace] = {}
    for r in await conn.fetch(UNLOCATED_SQL):
        country = countries.resolve(r["country"])
        key = (name_norm(r["name"]), country.iso2 if country else "")
        if not country or key in known or key in out or not name_filter.classify(r["name"]).is_place:
            continue
        out[key] = pm.CatalogPlace("", r["name"].strip(), country.iso2)
    return [out[k] for k in sorted(out)]


async def load_world(conn, photos: Iterable[Mapping]) -> World:
    from services.photos.destinations import tour_candidates
    from services.photos.policy import place_policy

    photos = list(photos)
    places = await load_places(conn)
    tours = {p["tour_id"] for p in photos if p["tour_id"]}
    decided = {(r["iso2"].strip(), r["kind"], r["label_key"]): dict(r)
               for r in await conn.fetch(DECIDED_SQL, sorted({p["iso2"].strip() for p in photos}))}
    named = await load_unlocated(conn, places.values())
    return World(await place_policy(), places, pm.WorldIndex(places.values(), named), decided,
                 await tour_candidates(conn, tours), await load_routes(conn, tours))


# ── planning (pure) ───────────────────────────────────────────────────────────────────────────────────────────────
def is_library(photo: Mapping) -> bool:
    """The photo sits in a folder of places (by the matcher or by a person), not in a tour folder. A photo of a place
    library source without a folder link (stored before the links existed, or never linked) is one too."""
    if photo["folder_state"] is None:
        return photo.get("source_kind") == PLACE_LIBRARY_SOURCE
    return photo["folder_state"] == fs.LIBRARY or (photo["folder_state"] == fs.HAND
                                                   and photo["folder_reason"] == fs.LIBRARY)


def folder_of(photo: Mapping) -> Optional[str]:
    """The folder a label that names no place is answered in; a photo stored without its Drive folder: its source."""
    return photo["drive_folder_id"] or (f"source:{photo['source_id']}" if photo.get("source_id") else None)


def set_alone(photo: Mapping) -> bool:
    """A person gave this photo its tour, not with its folder: that person saw the photo. Only a person's own answer
    takes it off the tour, never a flag or the answer somebody gave for other photos of the label."""
    return bool(photo["tour_id"]) and photo["match_source"] == "manual" and (
        photo["folder_state"], photo["folder_tour"]) != (fs.HAND, photo["tour_id"])


def _judge_abroad(photo: Mapping, found: pm.Foreign, world: World) -> Optional[str]:
    """None: flag it. Else why not: its tour goes there, a person gave this photo its tour, or it is not known yet where
    the photo belongs."""
    if photo["folder_state"] == fs.REVIEW:
        return "waiting"                           # a person is asked for the folder's tour first
    if not photo["tour_id"]:
        return None
    if set_alone(photo):
        return "by_hand"
    route = world.routes.get(photo["tour_id"])
    if route is None:
        return "waiting"
    return "on_route" if route.covers(found) else None


def _wanted(photo: Mapping, world: World, parts: Iterable[str]) -> PhotoPlan:
    """What the photo should get, whatever was asked before."""
    iso2, name = photo["iso2"].strip(), photo["file_name"]
    key = pm.label_key(name, folder_of(photo), iso2)
    own = world.tour_places.get(photo["tour_id"] or "", ())
    hit = resolve_destination(place_label(name), own) if own else None
    if hit and hit.outcome == MATCHED:
        place = world.places.get(hit.destination_id) or pm.CatalogPlace(
            hit.destination_id, next(n for d, n in own if d == hit.destination_id), iso2)
        return PhotoPlan(photo, AUTO, None, None, key, place_label(name), place, R_TOUR_PLACE)
    folder = world.folder(iso2, photo["folder_path"] or "") if is_library(photo) else None
    answer = world.answer(iso2, name, folder)
    if pm.names_no_place(answer):
        found = pm.foreign(name, iso2, world.abroad, world.country(iso2), world.policy)
        if found:
            why_not = _judge_abroad(photo, found, world) if FLAGS in parts else "abroad"
            if why_not:
                return PhotoPlan(photo, KEEP, why_not, label_key=key, found_iso2=found.country_iso2)
            return PhotoPlan(photo, ASK, None, WRONG_COUNTRY, key, answer.label, found.place, None, None, found.reason,
                             found.country_iso2, found.candidates)
        answer = pm.with_folder(answer, folder)
    if answer.band == pm.AUTO:
        return PhotoPlan(photo, AUTO, None, None, key, answer.label, answer.place, answer.rule, answer.score)
    if answer.band == pm.REVIEW:
        return PhotoPlan(photo, ASK, None, PLACE, key, answer.label, answer.place, answer.rule, answer.score,
                         answer.reason, None, answer.candidates)
    if is_library(photo):
        here = pm.folder_key(answer.label, folder_of(photo))
        return PhotoPlan(photo, ASK, None, NO_PLACE, here, answer.label, reason=answer.reason)
    return PhotoPlan(photo, KEEP, "nothing", label_key=key)       # a tour photo belongs to its tour already


def _decided_by_person(photo: Mapping) -> bool:
    return photo["review_state"] not in (None, OPEN) and not (photo["review_by"] or "").startswith(SYSTEM)


def _followed(plan: PhotoPlan, world: World) -> Optional[dict]:
    """The decision a person made for this label, when it can still be carried out (its place exists) and was about the
    same country."""
    found = world.decided.get((plan.photo["iso2"].strip(), plan.kind or "", plan.label_key))
    if found and plan.kind == WRONG_COUNTRY and (found["found_iso2"] or "").strip() != plan.found_iso2:
        return None                           # the name is a place of another country now: not what was answered
    if not found or found["state"] == DISMISSED:
        return found
    if not found["destination_id"]:           # a country without a place, or a place that was deleted since
        return found if found["kind"] == WRONG_COUNTRY and found["state"] == ACCEPTED else None
    return found if found["destination_id"] in world.places else None


def _loses_its_own_tour(photo: Mapping, decision: Mapping, world: World) -> bool:
    """Following the decision would take a photo off the tour a person gave it alone."""
    return decision["state"] != DISMISSED and set_alone(photo) and leaves_tour(
        photo, world.places.get(decision["destination_id"] or ""), world.routes)


def _same_question(plan: PhotoPlan) -> bool:
    p = plan.photo
    return (p["review_state"] == OPEN and (p["review_kind"], p["review_label"], p["review_place"], p["review_reason"])
            == (plan.kind, plan.label_key, plan.place.destination_id if plan.place else None, plan.reason)
            and (p["review_found"] or "").strip() == (plan.found_iso2 or ""))


def plan_photo(photo: Mapping, world: World, parts: Iterable[str]) -> PhotoPlan:
    asked = photo["review_state"] == OPEN
    if photo["destination_id"]:
        return PhotoPlan(photo, CLOSE if asked else KEEP, "has_place")
    plan = _wanted(photo, world, parts)
    if _decided_by_person(photo) and photo["review_label"] == plan.label_key:
        return PhotoPlan(photo, KEEP, "decided")
    kinds = {k for part in parts for k in KINDS_OF[part]}
    if asked and photo["review_kind"] not in kinds:
        return PhotoPlan(photo, KEEP, "asked")                    # a question of the part that does not run now
    if plan.action == AUTO and PLACES in parts:
        return plan
    if plan.action == ASK and plan.kind in kinds:
        plan.decision = _followed(plan, world)
        if plan.decision and _loses_its_own_tour(photo, plan.decision, world):
            return PhotoPlan(photo, CLOSE if asked else KEEP, "by_hand", label_key=plan.label_key)
        if plan.decision:
            plan.action = FOLLOW
        elif _same_question(plan):
            plan.action, plan.note = KEEP, "asked"
        return plan
    note = plan.note or "other_part"
    if asked and note not in ("waiting", "abroad"):
        return PhotoPlan(photo, CLOSE, note, label_key=plan.label_key)
    return PhotoPlan(photo, KEEP, note, label_key=plan.label_key, found_iso2=plan.found_iso2)


def plan_photos(photos: Iterable[Mapping], world: World, parts: Iterable[str]) -> list[PhotoPlan]:
    parts = tuple(parts)
    return [plan_photo(p, world, parts) for p in photos]


# ── writes ────────────────────────────────────────────────────────────────────────────────────────────────────────
def leaves_tour(photo: Mapping, place: Optional[pm.CatalogPlace], world_routes: Mapping[str, pm.Route]) -> bool:
    """A photo of another country does not belong on its tour, unless the tour goes there. ``place`` None: a person
    agreed that it shows another country, without a place."""
    if not photo["tour_id"]:
        return False
    if place is None:
        return True
    if place.country_iso2 == photo["iso2"].strip():
        return False
    route = world_routes.get(photo["tour_id"])
    return not (route and route.covers(pm.Foreign(place.country_iso2, pm.R_PLACE_ABROAD, place)))


async def settle_photos(conn, photos: list[Mapping], kind: str, state: str, place: Optional[pm.CatalogPlace],
                        routes: Mapping[str, pm.Route]) -> dict:
    """What a decision does to its photos: {changed, left_tour}."""
    ids = [p["id"] for p in photos]
    if state == DISMISSED:
        changed = await conn.fetch(RELEASE_SQL, ids) if kind == WRONG_COUNTRY else []
        return {"changed": len(changed), "left_tour": 0}
    leaving = [p["id"] for p in photos if leaves_tour(p, place, routes)]
    abroad = place is None or place.country_iso2 != photos[0]["iso2"].strip()
    changed = await conn.fetch(SETTLE_SQL, ids, place.destination_id if place else None, leaving, abroad)
    return {"changed": len(changed), "left_tour": len(leaving)}


def _review_args(plans: list[PhotoPlan]) -> list[list]:
    """The columns of SAVE_REVIEW_SQL."""
    rows = []
    for p in plans:
        d = p.decision
        place = (d["destination_id"] if d["state"] != DISMISSED else None) if d else (
            p.place.destination_id if p.place else None)
        rows.append((p.photo["id"], p.kind, p.label_key, p.photo["iso2"].strip(), p.found_iso2, place,
                     json.dumps([candidate(c) for c in p.candidates], ensure_ascii=False), p.score, p.reason,
                     d["state"] if d else OPEN, d["decided_by"] if d else None, d["decided_at"] if d else None,
                     p.photo["tour_id"], p.photo["match_source"]))
    return [list(c) for c in zip(*rows)]


def candidate(place: pm.CatalogPlace) -> dict:
    return {"destination_id": place.destination_id, "name": place.name, "country_iso2": place.country_iso2}


async def _follow(conn, plans: list[PhotoPlan], world: World) -> int:
    changed = 0
    groups: dict[tuple, list[PhotoPlan]] = {}
    for p in plans:
        d = p.decision or {}
        groups.setdefault((p.kind, d["state"], d["destination_id"]), []).append(p)
    for (kind, state, destination_id), group in groups.items():
        done = await settle_photos(conn, [p.photo for p in group], kind, state,
                                   world.places.get(destination_id or ""), world.routes)
        changed += done["changed"]
    return changed


async def apply_plans(conn, plans: Iterable[PhotoPlan], world: World) -> dict:
    """Write the plans in one transaction: the questions first, then the photos. The advisory lock keeps a person's
    decision (place_decisions.py) and another run out until it ends."""
    by: dict[str, list[PhotoPlan]] = {}
    for p in plans:
        by.setdefault(p.action, []).append(p)
    asked, closing, placed = by.get(ASK, []) + by.get(FOLLOW, []), by.get(CLOSE, []), by.get(AUTO, [])
    async with conn.transaction():
        await conn.execute(LOCK_SQL)
        saved = {r["id"] for r in await conn.fetch(SAVE_REVIEW_SQL, *_review_args(asked))} if asked else set()
        answered = [p for p in closing + placed if p.photo["review_state"] == OPEN]
        closed = {r["id"] for r in await conn.fetch(CLOSE_SQL, [p.photo["id"] for p in answered])}
        written = await conn.fetch(PLACE_PHOTOS_SQL, [p.photo["id"] for p in placed],
                                   [p.place.destination_id for p in placed],
                                   [p.photo["tour_id"] for p in placed]) if placed else []
        hidden = await conn.fetch(HIDE_SQL, [p.photo["id"] for p in by.get(ASK, [])
                                             if p.kind == WRONG_COUNTRY and p.photo["id"] in saved])
        await conn.fetch(RELEASE_SQL, [p.photo["id"] for p in answered + asked
                                       if p.photo["review_kind"] == WRONG_COUNTRY and p.photo["id"] in closed | saved
                                       and p.kind != WRONG_COUNTRY])
        followed = await _follow(conn, [p for p in by.get(FOLLOW, []) if p.photo["id"] in saved], world)
    return {"placed": len(written), "asked": sum(1 for p in by.get(ASK, []) if p.photo["id"] in saved),
            "hidden": len(hidden), "closed": len(closed), "followed": followed}


# ── one run ───────────────────────────────────────────────────────────────────────────────────────────────────────
async def places_open(conn, source_id: Optional[str]) -> bool:
    """The places part may run on this source (PLACES_OPEN_SQL)."""
    if not source_id:
        return False
    return bool(await conn.fetchval(PLACES_OPEN_SQL, source_id))


async def plan_sources(conn, source_ids: Iterable[str], parts: Iterable[str]) -> tuple[list[PhotoPlan], World]:
    photos = [dict(r) for r in await conn.fetch(PHOTOS_SQL, list(source_ids))]
    world = await load_world(conn, photos)
    # CPU work (a few seconds for every source): off the worker's event loop
    return await asyncio.to_thread(plan_photos, photos, world, tuple(parts)), world


def count(plans: Iterable[PhotoPlan]) -> dict:
    """The photos of a run per answer: placed (per rule), asked (per kind), followed, closed, and why nothing
    is done."""
    plans = list(plans)
    return {"photos": len(plans),
            "placed": dict(sorted(Counter(p.rule for p in plans if p.action == AUTO).items())),
            "asked": dict(sorted(Counter(p.kind for p in plans if p.action == ASK).items())),
            "followed": sum(1 for p in plans if p.action == FOLLOW),
            "closed": sum(1 for p in plans if p.action == CLOSE),
            "unchanged": dict(sorted(Counter(p.note for p in plans if p.action == KEEP).items()))}


async def sync_source(conn, source_id: Optional[str]) -> Optional[dict]:
    """The place part of one photo_sync: None while the setting is off or the source has no folder links. A place
    library without links is left to the administrator's photo_match (dry run, then apply): a night run never writes
    places or flags nobody read first (the setting's promise, CIS 551)."""
    from services.photos.policy import place_match_on_sync

    if not source_id or not await place_match_on_sync() or not await source_open(conn, source_id):
        return None
    plans, world = await plan_sources(conn, [source_id], (PLACES, FLAGS))
    return {**count(plans), "written": await apply_plans(conn, plans, world)}
