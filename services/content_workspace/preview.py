"""AA-1181 (S299) slice (b) — "Preview on TripPlanner": a short-lived signed link that shows a hand-made tour on
TripPlanner, laid out like its public tour page, before it is published.

Flow. A content writer presses "Preview on TripPlanner" in the content workspace
(``POST /admin/content-workspace/tours/{tour_id}/tripplanner-preview``, content.write): :func:`issue` signs a token
bound to the tour and to the draft as it is now (:func:`draft_version`), valid for the setting
``cis.content.manual_tour.preview_ttl_minutes`` (CIS 508, default 30), and answers the TripPlanner URL
``<TripPlanner origin>/preview/tours/<token>``. TripPlanner's page reads the draft from CIS with that token
(``GET /content/tour-previews/{token}``, public, the token is the credential; :func:`redeem`), as the document
``catalog.tour.preview`` v1: the fields of ``catalog.tour`` v1.2 TripPlanner's tour page reads, built from the facts
(``raw_tours.manual_facts``) and the open wording draft (else the live wording, else the first wording of the facts).

The token. ``tp1.<payload>.<signature>``: payload = base64url of the compact JSON ``{"t": tour id, "v": draft version,
"e": expiry, "i": issued at (unix seconds), "n": random nonce}``; signature = base64url of HMAC-SHA256 over
``"tp1." + payload`` with a sub-key derived from the CIS↔TripPlanner shared secret that already signs the catalogue
purge notices (``aa-cis/<env>/tripplanner-revalidate-hmac`` = TripPlanner's ``CATALOG_REVALIDATE_SECRET``,
services/jobs/tripplanner_purge_job.py): ``HMAC-SHA256(secret, "aa.tour-preview.v1")``. The sub-key keeps the two
uses apart: a purge signature can never be a preview signature, and the reverse. No new secret, no new IAM (the CIS
task role already reads that secret), no table: nothing is stored but the audit row of the issue. TripPlanner checks
the same signature and expiry before it calls CIS (lib/tourPreview.ts), and CIS checks again here (the authority).

What ends a link: its expiry; any change of the facts or the wording (the version no longer matches: 410
``preview_stale``); the tour leaving the workspace (retired, deleted, no longer hand-made: 404); a rotation of the
shared secret. A link cannot be revoked one by one (no store): the short lifetime is the bound.

Logs: this module's lines carry the tour id and the outcome, never the token. The request path that holds the token
is cut to a 12-character prefix in every CIS log line (``shared.log_config.redact_preview_token``: the
``request_completed`` line, the structlog scrubber, a filter on uvicorn's access log). Logs outside the app (API
Gateway, ALB, CloudFront access logs) can hold the full path for its lifetime: an infrastructure concern, see the notes.

Blast radius: whoever holds the shared purge secret can now also mint preview tokens, so read the draft of any
hand-made tour that is not retired (not only trigger cache purges).

A live hand-made tour with an open facts draft (AA-1181 d, services/content_workspace/facts_draft.py) previews the
draft: the same overlay the editor reads.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

import structlog

from services.content_generation.day_parse import canonical_blocks
from services.content_workspace import facts as F
from services.content_workspace import images as IMG
from services.content_workspace import places as P
from services.content_workspace import policy

logger = structlog.get_logger()

CONTRACT = "catalog.tour.preview"
CONTRACT_VERSION = 1
TOKEN_PREFIX = "tp1"
SUBKEY_LABEL = b"aa.tour-preview.v1"
PREVIEW_PATH = "/preview/tours/"
TOKEN_MAX_LEN = 512  # technical-constant: request bound of a token in a URL path (a real one is ~200 characters)
TOKEN_RE = re.compile(r"^tp1\.[A-Za-z0-9_-]{16,400}\.[A-Za-z0-9_-]{43}$")
_VERSION_RE = re.compile(r"^[0-9a-f]{16}$")
# technical-constant: the max_value of cis.content.manual_tour.preview_ttl_minutes (CIS 508), in seconds; a token
# claiming a longer life is refused even with a valid signature (the unit test pins it to the seed)
MAX_LIFETIME_S = 240 * 60
# technical-constant: clock skew allowed between the issuing task and the verifying one
CLOCK_SKEW_S = 60
# The served columns the document renders from raw_tours (they are part of the draft version).
RENDERED_COLS = ("duration", "group_size", "inclusions", "exclusions", "best_time_to_go")

_WORDING_SQL = """
    SELECT gc.id::text AS id, gc.version_num, gc.status::text AS status, gc.aa_name, gc.aa_subtitle, gc.aa_summary,
           gc.aa_description, gc.aa_highlights::text AS aa_highlights, gc.aa_itineraries
      FROM silver_aa_internal.generated_content gc
     WHERE gc.tour_id = $1::uuid AND (gc.status = 'draft' AND gc.origin = 'human'
           OR gc.id = (SELECT p.generated_content_id FROM gold_aa_internal.published_tours p
                        WHERE p.tour_id = $1::uuid))
     ORDER BY (gc.status = 'draft') DESC, gc.version_num DESC LIMIT 1
"""
# The catalog places of the day cards, by their catalog key (places.py rule; merged rows are never used).
_PLACES_SQL = f"""
    SELECT DISTINCT ON ({P._KEY}) {P._KEY} AS key, d.id::text AS id, d.name, d.lat, d.lng, d.located_by,
           d.geo_precision
      FROM shared.destinations d
     WHERE d.duplicate_of IS NULL AND {P._KEY} = ANY($1::text[])
     ORDER BY {P._KEY}, d.id
"""


class PreviewError(Exception):
    """A refusal with its HTTP status and stable code (header ``X-Error-Code``)."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(status, code, message)
        self.status, self.code, self.message = status, code, message

    def detail(self) -> dict:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class Claims:
    tour_id: str
    version: str
    expires_at: int
    issued_at: int
    nonce: str


# ── the token (pure) ───────────────────────────────────────────────────────────────────────────────────────────────

def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def subkey(secret: str) -> bytes:
    """The preview signing key derived from the shared secret (never the secret itself)."""
    return hmac.new(secret.encode("utf-8"), SUBKEY_LABEL, hashlib.sha256).digest()


def _sign(secret: str, signed: str) -> str:
    return _b64e(hmac.new(subkey(secret), signed.encode("ascii"), hashlib.sha256).digest())


def encode(secret: str, *, tour_id: str, version: str, issued_at: int, expires_at: int,
           nonce: Optional[str] = None) -> str:
    payload = json.dumps({"t": tour_id, "v": version, "e": int(expires_at), "i": int(issued_at),
                          "n": nonce or _b64e(secrets.token_bytes(9))}, separators=(",", ":"), sort_keys=True)
    head = f"{TOKEN_PREFIX}.{_b64e(payload.encode('utf-8'))}"
    return f"{head}.{_sign(secret, head)}"


def verify(secret: str, token: Any, *, now: Optional[float] = None) -> Claims:
    """The claims of a well-formed token signed with ``secret`` that has not expired. 404 ``preview_not_found`` for
    anything malformed or signed with another key (one answer, so a probe learns nothing), 410 ``preview_expired`` once
    the signature holds and the expiry is past."""
    bad = PreviewError(404, "preview_not_found", "This preview link is not valid")
    if not isinstance(token, str) or len(token) > TOKEN_MAX_LEN or not TOKEN_RE.match(token):
        raise bad
    head, _, sig = token.rpartition(".")
    if not hmac.compare_digest(_sign(secret, head), sig):
        raise bad
    try:
        data = json.loads(_b64d(head.split(".", 1)[1]))
        claims = Claims(tour_id=str(uuid.UUID(data["t"])), version=data["v"], expires_at=int(data["e"]),
                        issued_at=int(data["i"]), nonce=str(data["n"]))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise bad
    if not isinstance(claims.version, str) or not _VERSION_RE.match(claims.version):
        raise bad
    clock = time.time() if now is None else now
    if claims.expires_at - claims.issued_at > MAX_LIFETIME_S or claims.issued_at > clock + CLOCK_SKEW_S:
        raise bad
    if clock >= claims.expires_at:
        raise PreviewError(410, "preview_expired", "This preview link has expired")
    return claims


# ── the draft (pure) ───────────────────────────────────────────────────────────────────────────────────────────────

def _highlights(value: Any) -> list[str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return [value.strip()] if value.strip() else []
    out: list[str] = []
    for item in value if isinstance(value, list) else []:
        text = item.get("text") if isinstance(item, dict) else item
        if isinstance(text, str) and text.strip():
            out.append(text.strip())
    return out


def wording_or_first(wording: Optional[dict], facts: dict) -> dict:
    """The wording the preview shows: the open draft (else the live version), else the first wording of the facts."""
    if wording:
        return wording
    first = F.first_wording(facts)
    return {"id": None, "aa_name": first["aa_name"], "aa_subtitle": None, "aa_summary": first["aa_summary"],
            "aa_description": None, "aa_highlights": [], "aa_itineraries": first["aa_itineraries"]}


def draft_version(row: Any, facts: dict, wording: dict) -> str:
    """16 hex characters that change whenever what the preview shows changes: the facts (not their save time), the
    country, the served columns the document renders from raw_tours, and the wording (its row and its text)."""
    body = {
        "facts": {k: v for k, v in facts.items() if k != "saved_at"},
        "country": [row["country"], row["country_iso2"]],
        "served": {c: row[c] for c in RENDERED_COLS},
        "wording": {k: wording.get(k) for k in ("id", "aa_name", "aa_subtitle", "aa_summary", "aa_description",
                                                 "aa_itineraries")} | {"aa_highlights": _highlights(
                                                     wording.get("aa_highlights"))},
    }
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _num(v: Any) -> Optional[float]:
    return None if v is None else float(v)


def _days(facts: dict, wording: dict) -> list[dict]:
    """The day blocks of the wording ("Day N — Title"), each with the places of its day card."""
    cards = facts.get("days") or []

    def places_of(n: int) -> list[str]:
        return list(cards[n - 1].get("places") or []) if 1 <= n <= len(cards) else []

    return [{"day_number": b.first, "title": b.title, "body": b.body,
             "places": [p for n in b.days for p in places_of(n)]}
            for b in canonical_blocks(wording.get("aa_itineraries") or "")]


def _places(facts: dict, catalog: dict[str, Any]) -> list[dict]:
    out = []
    for i, d in enumerate(facts.get("days") or []):
        for j, name in enumerate(d.get("places") or []):
            c = catalog.get(P.key(name))
            out.append({"day_number": i + 1, "position": j + 1, "place_name": name, "place_display_name": None,
                        "destination_id": c["id"] if c else None, "destination_name": c["name"] if c else None,
                        "lat": _num(c["lat"]) if c else None, "lng": _num(c["lng"]) if c else None,
                        "activity_types": [], "located_by": c["located_by"] if c else None,
                        "precision": c["geo_precision"] if c else None})
    return out


def _photos(facts: dict, described: Optional[dict[str, dict]]) -> list[dict]:
    """The picks the library still serves, cover first, in the order the catalog view lists them."""
    out = []
    for pid in IMG.picked(facts):
        info = (described or {}).get(pid)
        if not info or not info.get("available"):
            continue
        out.append({"photo_id": pid, "path": info["path"], "place_label": info.get("place_label") or info.get("place"),
                    "width": info.get("width"), "height": info.get("height"), "position": len(out) + 1,
                    "url": info["url_large"], "url_small": info["url_small"]})
    return out


def _iso(v: Any) -> Any:
    return v.isoformat() if hasattr(v, "isoformat") else v


def document(row: Any, facts: dict, wording: dict, *, catalog: dict[str, Any], described: Optional[dict],
             claims: Claims, state: str) -> dict:
    """The ``catalog.tour.preview`` v1 document: the catalog.tour v1.2 fields TripPlanner's tour page reads (no price:
    a preview takes no booking), plus ``preview`` (when the link ends, the draft version, the tour state). Pure."""
    days = facts.get("days") or []
    photos = _photos(facts, described)
    title = wording.get("aa_name") or facts.get("name") or "Untitled tour"
    return {
        "contract": CONTRACT, "version": CONTRACT_VERSION,
        "preview": {"expires_at": _iso_ts(claims.expires_at), "issued_at": _iso_ts(claims.issued_at),
                    "draft_version": claims.version, "state": state},
        "source_system": "cis", "source_id": row["catalog_key"], "tour_id": row["tour_id"],
        "title": title, "subtitle": wording.get("aa_subtitle") or None,
        "summary": wording.get("aa_summary") or facts.get("summary") or None,
        "description": wording.get("aa_description") or None,
        "highlights": _highlights(wording.get("aa_highlights")),
        "country": row["country"], "country_iso2": (row["country_iso2"] or "").strip() or None,
        "duration_raw": row["duration"], "duration_days": len(days) or None,
        "activities": [], "inclusions": row["inclusions"], "exclusions": row["exclusions"],
        "best_time_to_go": row["best_time_to_go"], "group_size": row["group_size"], "lifecycle_stage": None,
        "itinerary_text": wording.get("aa_itineraries") or None,
        "cover_photo_path": photos[0]["path"] if photos else None,
        "cover_url": photos[0]["url"] if photos else None, "photo_count": len(photos),
        "published_at": _iso(row["published_at"]), "updated_at": facts.get("saved_at"),
        "from_price": None,
        "days": _days(facts, wording), "places": _places(facts, catalog), "photos": photos,
    }


def _iso_ts(seconds: int) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()


# ── issue and redeem (database) ────────────────────────────────────────────────────────────────────────────────────

async def _secret() -> Optional[str]:
    from services.jobs.tripplanner_purge_job import hmac_secret

    return await hmac_secret()


async def _load(pool, tour_id: str) -> tuple[Any, dict, dict, str]:
    """(row, facts, wording shown, state) of a hand-made tour the workspace still holds; PreviewError otherwise. With an
    open facts draft (a live tour, AA-1181 d) the row and facts are the draft's overlay, as the editor shows them."""
    from services.content_workspace import facts_draft as FD
    from services.content_workspace import store

    async with pool.acquire() as conn:
        row = await conn.fetchrow(store._TOUR_SQL, tour_id)
        wording = await conn.fetchrow(_WORDING_SQL, tour_id) if row is not None else None
        draft = await FD.open_draft(conn, tour_id) if row is not None else None
    if draft is not None:
        row = FD.overlay(row, draft)
    if row is None:
        raise PreviewError(404, "preview_not_found", "Tour not found")
    if row["entry_origin"] != "manual":
        raise PreviewError(409, "preview_hand_made_only", "Only a hand-made tour has a TripPlanner preview")
    state = store._state(row)
    if state == "retired":
        raise PreviewError(409, "preview_retired", "This tour is retired: it has no preview")
    facts = F.facts_from_row(row)
    return row, facts, wording_or_first(dict(wording) if wording else None, facts), state


def preview_url(token: str) -> str:
    from services.tenant_account.planner_site import planner_origin

    return f"{planner_origin()}{PREVIEW_PATH}{token}"


async def issue(pool, tour_id: str, *, actor: str, now: Optional[float] = None,
                secret_reader: Callable[[], Awaitable[Optional[str]]] = _secret) -> dict:
    """Sign a preview link of a hand-made tour as it is now. 503 ``preview_unavailable`` when the shared secret
    cannot be read; 404 / 409 for a tour that has no preview."""
    from services.acp_shared.audit_log import write_audit_log
    from services.content_workspace.store import RESOURCE

    secret = await secret_reader()
    if not secret:
        raise PreviewError(503, "preview_unavailable", "TripPlanner previews are not configured right now")
    row, facts, wording, state = await _load(pool, tour_id)
    ttl = await policy.preview_ttl_minutes()
    issued = int(time.time() if now is None else now)
    expires = issued + ttl * 60
    version = draft_version(row, facts, wording)
    token = encode(secret, tour_id=tour_id, version=version, issued_at=issued, expires_at=expires)
    async with pool.acquire() as conn:
        await write_audit_log(conn, tenant_id=None, actor=actor, action="raw_tour.tripplanner_preview_issued",
                              resource_type=RESOURCE, resource_id=tour_id,
                              details={"tour_id": tour_id, "draft_version": version, "ttl_minutes": ttl,
                                       "expires_at": _iso_ts(expires), "state": state})
    logger.info("tour_preview_issued", tour_id=tour_id, ttl_minutes=ttl, state=state)
    return {"tour_id": tour_id, "url": preview_url(token), "token": token, "expires_at": _iso_ts(expires),
            "ttl_minutes": ttl, "draft_version": version, "state": state}


async def _catalog_places(pool, facts: dict) -> dict[str, Any]:
    keys = sorted({k for k in (P.key(n) for n in P.day_places(facts)) if k})
    if not keys:
        return {}
    try:
        async with pool.acquire() as conn, conn.transaction():
            rows = await conn.fetch(_PLACES_SQL, keys)
    except Exception as exc:  # noqa: BLE001 — the map shows no pins rather than failing the preview
        logger.warning("tour_preview_places_unreadable", error=type(exc).__name__)
        return {}
    return {r["key"]: dict(r) for r in rows}


async def redeem(pool, token: Any, *, now: Optional[float] = None,
                 secret_reader: Callable[[], Awaitable[Optional[str]]] = _secret) -> dict:
    """The preview document of a valid link. 404 ``preview_not_found`` (malformed, foreign signature, the tour gone or
    no longer hand-made), 410 ``preview_expired`` / ``preview_stale`` (the draft changed since the link was made), 503
    ``preview_unavailable`` (the shared secret cannot be read)."""
    secret = await secret_reader()
    if not secret:
        raise PreviewError(503, "preview_unavailable", "TripPlanner previews are not configured right now")
    claims = verify(secret, token, now=now)
    try:
        row, facts, wording, state = await _load(pool, claims.tour_id)
    except PreviewError as e:
        logger.info("tour_preview_refused", tour_id=claims.tour_id, code=e.code)
        raise PreviewError(404, "preview_not_found", "This preview link is not valid")
    if draft_version(row, facts, wording) != claims.version:
        logger.info("tour_preview_refused", tour_id=claims.tour_id, code="preview_stale")
        raise PreviewError(410, "preview_stale", "The tour changed after this preview link was made")
    catalog = await _catalog_places(pool, facts)
    described = await IMG.describe(pool, facts)
    logger.info("tour_preview_served", tour_id=claims.tour_id, state=state)
    return document(row, facts, wording, catalog=catalog, described=described, claims=claims, state=state)


__all__ = ["CONTRACT", "CONTRACT_VERSION", "Claims", "PREVIEW_PATH", "PreviewError", "SUBKEY_LABEL", "TOKEN_PREFIX",
           "document", "draft_version", "encode", "issue", "preview_url", "redeem", "subkey", "verify",
           "wording_or_first"]
