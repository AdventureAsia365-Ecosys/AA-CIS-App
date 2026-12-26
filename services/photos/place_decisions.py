"""AA-1414 (CIS 548) — the photo place questions a person answers (Content > Photos > Review): one row per label, one
click for every photo that has it.

    label_groups     the open questions, grouped by country, kind and label
    decide_label     accept the suggestion, set another place, dismiss (no place / it is right here) or reject them
    answer_for_photo a person set or rejected ONE photo (the assign route): its own question is answered with it

An answer holds for later photos with the same label (services/photos/photo_places.py follows it), except a rejection:
that is about the photos a person saw, so a new file with the label is asked again.

What an answer does. The place is stored as set by hand, so neither a sync nor a match changes it. A photo of another
country leaves its tour, unless the tour goes there ("Cambodia" on a Laos tour: the photo shows in the Cambodia library
and no longer on the tour). Accepted without a place (only the country is known), it leaves the tour and shows nowhere.
"It is right here" brings the photo back as it was.
"""
from __future__ import annotations

import json
from typing import Optional

from services.photos import photo_places as PP
from services.photos.place_match import CatalogPlace
from shared import tour_liveness as _tl

ACTIONS = ("accept", "set", "dismiss", "reject")
STATE_OF = {"accept": PP.ACCEPTED, "set": PP.SET, "dismiss": PP.DISMISSED, "reject": PP.DISMISSED}

# A question is asked while its photo is in Drive and not rejected.
_OPEN_FROM = """
      FROM shared.photo_place_review r
      JOIN shared.place_photo p ON p.id = r.photo_id AND p.status NOT IN ('rejected', 'gone')
      JOIN shared.countries c ON c.iso2 = r.source_country_iso2
     WHERE r.state = 'open'"""
# The photo is shown on a tour travellers can see: some answers take it off, so the page asks first.
_ON_LIVE_TOUR = f"""p.status = 'matched' AND EXISTS (SELECT 1 FROM gold_aa_internal.published_tours pt
                    WHERE pt.tour_id = p.tour_id AND {_tl.live_master_sql("pt")})"""
# $1 the kinds, $2 the country's name or NULL. The suggestion of a group is the one most of its photos have.
GROUPS_SQL = f"""
    WITH groups AS (
        SELECT c.name AS country, r.source_country_iso2 AS iso2, r.kind, r.label_key, count(*) AS photos,
               mode() WITHIN GROUP (ORDER BY p.place_label) AS label,
               mode() WITHIN GROUP (ORDER BY r.suggested_destination_id) AS suggested,
               mode() WITHIN GROUP (ORDER BY r.found_country_iso2) AS found, min(r.reason) AS reason,
               max(r.score)::float AS score, (array_agg(r.candidates::text ORDER BY r.photo_id))[1] AS candidates,
               (array_agg(p.id::text ORDER BY p.file_name) FILTER (WHERE p.s3_key_small IS NOT NULL))[1:4] AS sample,
               (array_agg(DISTINCT p.folder_path))[1:3] AS folders, count(DISTINCT p.folder_path) AS folder_count,
               (array_agg(DISTINCT p.tour_id::text) FILTER (WHERE p.tour_id IS NOT NULL))[1:3] AS tour_ids,
               count(*) FILTER (WHERE {_ON_LIVE_TOUR}) AS live_photos,
               array_agg(DISTINCT p.tour_id::text) FILTER (WHERE {_ON_LIVE_TOUR}) AS live_ids
          {_OPEN_FROM} AND r.kind = ANY($1::text[]) AND ($2::text IS NULL OR c.name = $2)
         GROUP BY c.name, r.source_country_iso2, r.kind, r.label_key
    )
    SELECT g.*, f.name AS found_country, d.name AS suggested_name, dc.name AS suggested_country,
           d.country_iso2 AS suggested_iso2,
           ARRAY(SELECT rt.src_name::text FROM silver_aa_internal.raw_tours rt
                  WHERE rt.tour_id::text = ANY(g.tour_ids) ORDER BY rt.src_name) AS tours,
           (ARRAY(SELECT rt.src_name::text FROM silver_aa_internal.raw_tours rt
                   WHERE rt.tour_id::text = ANY(g.live_ids) ORDER BY rt.src_name))[1:3] AS live_tours,
           count(*) OVER () AS total
      FROM groups g
      LEFT JOIN shared.destinations d ON d.id = g.suggested
      LEFT JOIN shared.countries dc ON dc.iso2 = d.country_iso2
      LEFT JOIN shared.countries f ON f.iso2 = g.found
     ORDER BY g.country, g.photos DESC, g.kind, g.label_key
     LIMIT $3 OFFSET $4"""
COUNT_SQL = f"""
    SELECT count(DISTINCT (r.source_country_iso2, r.kind, r.label_key)) AS items, count(*) AS photos
      {_OPEN_FROM} AND r.kind = ANY($1::text[]) AND ($2::text IS NULL OR c.name = $2)"""

GROUP_FOR_UPDATE_SQL = """
    SELECT p.id::text AS id, p.tour_id::text AS tour_id, p.status, r.source_country_iso2 AS iso2,
           r.suggested_destination_id::text AS suggested
      FROM shared.photo_place_review r
      JOIN shared.place_photo p ON p.id = r.photo_id AND p.status NOT IN ('rejected', 'gone')
     WHERE r.state = 'open' AND r.source_country_iso2 = $1 AND r.kind = $2 AND r.label_key = $3
     ORDER BY r.photo_id FOR UPDATE OF r"""
# A merged place answers as the one it was merged into.
PLACE_SQL = """
    SELECT k.id::text AS id, k.name, k.country_iso2, c.name AS country
      FROM shared.destinations d JOIN shared.destinations k ON k.id = coalesce(d.duplicate_of, d.id)
      LEFT JOIN shared.countries c ON c.iso2 = k.country_iso2
     WHERE d.id = $1::uuid"""
ANSWER_SQL = """
    UPDATE shared.photo_place_review SET state = $2, suggested_destination_id = $3::uuid, decided_by = $4,
           decided_at = now(), reason = coalesce($5::text, reason), updated_at = now()
     WHERE photo_id = ANY($1::uuid[])"""
# As the assign route rejects one photo: out of its tour and place, and of the cover roles it had.
REJECT_SQL = """
    UPDATE shared.place_photo
       SET status = 'rejected', tour_id = NULL, destination_id = NULL, destination_match_source = NULL,
           match_source = 'manual', tour_match_rule = NULL, photo_kind = NULL, sort_order = NULL,
           cdn_blocked_at = NULL, updated_at = now()
     WHERE id = ANY($1::uuid[]) AND status <> 'gone' RETURNING id"""
PHOTO_QUESTION_SQL = """SELECT kind FROM shared.photo_place_review WHERE photo_id = $1::uuid AND state = 'open'
                         FOR UPDATE"""


class DecisionError(Exception):
    def __init__(self, status: int, detail):
        super().__init__(status, detail)
        self.status, self.detail = status, detail


def _group(row) -> dict:
    suggestion = None
    if row["suggested"]:
        suggestion = {"destination_id": str(row["suggested"]), "name": row["suggested_name"],
                      "country": row["suggested_country"], "country_iso2": row["suggested_iso2"]}
    return {"country": row["country"], "country_iso2": row["iso2"], "kind": row["kind"], "label_key": row["label_key"],
            "label": row["label"], "photos": row["photos"], "suggestion": suggestion,
            "found_country": row["found_country"], "reason": row["reason"], "score": row["score"],
            "candidates": json.loads(row["candidates"] or "[]"),
            "sample": list(row["sample"] or []), "folders": list(row["folders"] or []),
            "folder_count": row["folder_count"], "tours": list(row["tours"] or []),
            "live": {"photos": row["live_photos"], "tours": list(row["live_tours"] or []),
                     "tour_count": len(row["live_ids"] or [])}}


async def label_groups(conn, kinds, country: Optional[str], limit: int, offset: int) -> tuple[list[dict], int]:
    """(the groups of a page with the most photos first per country, the groups in all)."""
    rows = await conn.fetch(GROUPS_SQL, list(kinds), country, limit, offset)
    total = rows[0]["total"] if rows else (await counts(conn, kinds, country))["items"] if offset else 0
    return [_group(r) for r in rows], total


async def counts(conn, kinds, country: Optional[str]) -> dict:
    row = await conn.fetchrow(COUNT_SQL, list(kinds), country)
    return {"items": row["items"], "photos": row["photos"]}


def most_suggested(photos: list) -> Optional[str]:
    """The suggestion the group shows (GROUPS_SQL mode(): the most frequent, the smallest id of a tie, no NULL)."""
    ids = [p["suggested"] for p in photos if p["suggested"]]
    return min(ids, key=lambda i: (-ids.count(i), i)) if ids else None


async def _place(conn, destination_id: Optional[str]) -> Optional[CatalogPlace]:
    if not destination_id:
        return None
    row = await conn.fetchrow(PLACE_SQL, destination_id)
    if row is None:
        raise DecisionError(422, "This place does not exist any more")
    return CatalogPlace(row["id"], row["name"], (row["country_iso2"] or "").strip())


async def _chosen(conn, action: str, kind: str, photos: list, destination_id: Optional[str]) -> Optional[CatalogPlace]:
    """The place an answer gives the photos (None: none)."""
    if action == "set":
        if not destination_id:
            raise DecisionError(422, "Choose the place")
        return await _place(conn, destination_id)
    if action != "accept":
        return None
    suggested = most_suggested(photos)
    if not suggested and kind != PP.WRONG_COUNTRY:
        raise DecisionError(422, "There is no suggestion to accept: choose a place")
    if (destination_id or None) != suggested:
        raise DecisionError(409, {"message": "The suggestion changed: look at it again", "photos": len(photos)})
    return await _place(conn, suggested)


async def decide_label(conn, *, iso2: str, kind: str, label_key: str, action: str, expected: int, actor: str,
                       destination_id: Optional[str] = None) -> dict:
    """Answer one label in the caller's transaction. ``expected``: the photos the person saw (409 when there are more
    now); ``destination_id``: the place (set), or the suggestion the person saw (accept).
    ``rejected_ids`` (reject only) is for the caller's CDN step (reject_tag.py), not for the answer."""
    await conn.execute(PP.LOCK_SQL)                 # no run writes questions meanwhile
    photos = [dict(r) for r in await conn.fetch(GROUP_FOR_UPDATE_SQL, iso2, kind, label_key)]
    if not photos:
        raise DecisionError(404, "Nobody is asked about this label any more")
    if len(photos) > expected:
        raise DecisionError(409, {"message": "More photos have this label now: look at them again",
                                  "photos": len(photos)})
    place = await _chosen(conn, action, kind, photos, destination_id)
    ids = [p["id"] for p in photos]
    await conn.execute(ANSWER_SQL, ids, STATE_OF[action], place.destination_id if place else None, actor,
                       PP.R_REJECTED if action == "reject" else None)
    if action == "reject":
        gone = [str(r["id"]) for r in await conn.fetch(REJECT_SQL, ids)]
        done = {"changed": len(gone), "left_tour": 0, "rejected_ids": gone}
    else:
        routes = await PP.load_routes(conn, {p["tour_id"] for p in photos}) if place else {}
        done = await PP.settle_photos(conn, photos, kind, STATE_OF[action], place, routes)
    return {"photos": len(photos), "state": STATE_OF[action], **done,
            "place": {"destination_id": place.destination_id, "name": place.name} if place else None}


async def answer_for_photo(conn, photo_id: str, *, actor: str, tour_id: Optional[str], destination_id: Optional[str],
                           reject: bool) -> None:
    """Close the question of one photo a person assigned or rejected. A question about its place stays open when only a
    tour was given. Called before the photo is written (the question first, then the photo, like every writer)."""
    question = await conn.fetchrow(PHOTO_QUESTION_SQL, photo_id)
    if question is None or not (reject or destination_id or (tour_id and question["kind"] == PP.WRONG_COUNTRY)):
        return
    await conn.execute(ANSWER_SQL, [photo_id], PP.SET if destination_id else PP.DISMISSED, destination_id, actor,
                       PP.R_REJECTED if reject else PP.R_ONE_PHOTO)


async def audit_label(conn, *, iso2: str, kind: str, label_key: str, action: str, done: dict, actor: str) -> None:
    """One acp_shared.audit_log row per answer, the caller's last write (the audit trigger holds a lock, QRY-4)."""
    from services.acp_shared.audit_log import PlatformAuditAction, write_audit_log

    await write_audit_log(conn, tenant_id=None, actor=actor, action=PlatformAuditAction.PHOTO_PLACE_DECIDED,
                          resource_type="photo_label", resource_id=f"{iso2}:{kind}:{label_key}"[:200],
                          details={"decision": action, **done})
