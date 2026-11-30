"""AA-1181 (S299) slice (b) — "Preview on TripPlanner", without a database: the signed preview token (issue, verify,
expiry, tampering, the sub-key kept apart from the purge signature), the draft version, the preview document built from
the facts and the wording, the issue / redeem refusals, the staff capability of the issue route and the public read
route's answers (no-store, noindex, no referrer). Invented names only."""
import asyncio
import base64
import hashlib
import hmac
import io
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import structlog
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.core.staff_authz import POLICY, denial_reason, principal_from_role
from api.routers import admin_content_workspace as R
from api.middleware.request_id import RequestIdMiddleware
from api.routers import content_tour_preview as PUB
from shared import log_config
from services.content_workspace import policy
from services.content_workspace import preview as PV

SECRET = "vector-secret-aa1181"
TOUR = "11111111-1111-4111-8111-111111111111"
PHOTO_A = "aa118100-0000-4000-8000-0000000000a1"
PHOTO_B = "aa118100-0000-4000-8000-0000000000b2"
PHOTO_GONE = "aa118100-0000-4000-8000-0000000000c3"
NOW = 1_999_998_200
# The cross-language vector: lib/tourPreview.test.ts in AA-TripPlanner-Web verifies this exact token.
VECTOR = ("tp1.eyJlIjoyMDAwMDAwMDAwLCJpIjoxOTk5OTk4MjAwLCJuIjoiQUFBQUFBQUFBQUFBIiwidCI6IjExMTExMTExLTExMTEtNDExMS04MTEx"
          "LTExMTExMTExMTExMSIsInYiOiIwMTIzNDU2Nzg5YWJjZGVmIn0.MREHh7BHPVGSHZVW55kDDTnNv_qqnt5wjXSzT9vCySM")
ROUTE = "/admin/content-workspace/tours/{tour_id}/tripplanner-preview"


def _facts(**over):
    facts = {"v": 1, "name": "Quiet Valley Loop", "summary": "Facts summary", "nights": 1, "saved_at": "2026-11-30T09:00:00",
             "days": [{"title": "Arrive", "places": ["Hoi An", "Quiet Bay"], "meals": [], "overnight": "Hoi An",
                       "description": "Walk the old town.", "photos": [PHOTO_B, PHOTO_GONE]},
                      {"title": "Leave", "places": ["Da Nang"], "meals": ["breakfast"], "overnight": "",
                       "description": "Fly home."}],
             "inclusions": ["Guide"], "exclusions": ["Flights"], "group_min": 2, "group_max": 8, "tour_type": None,
             "tour_type_label": None, "guide_languages": [], "best_time_to_go": "Feb to Apr", "cover_photo": PHOTO_A}
    facts.update(over)
    return facts


def _row(**over):
    row = {"tour_id": TOUR, "src_name": "Quiet Valley Loop", "src_summary": "Facts summary", "src_description": None,
           "src_itineraries": "Day 1 — Arrive", "duration": "2 days 1 night", "group_size": "2-8 travellers",
           "inclusions": "Guide", "exclusions": "Flights", "best_time_to_go": "Feb to Apr", "country": "Vietnam",
           "country_iso2": "VN", "provider": "Invented Supplier", "supplier_id": None, "entry_origin": "manual",
           "manual_facts": json.dumps(_facts()), "source_status": "active", "deleted_at": None,
           "ingest_at": datetime(2026, 11, 29, tzinfo=timezone.utc), "catalog_key": TOUR, "master_status": None,
           "master_deleted_at": None, "published_at": None, "human_lock_at": None}
    row.update(over)
    return row


WORDING = {"id": "aa118100-0000-4000-8000-00000000d001", "version_num": 1, "status": "draft",
           "aa_name": "Quiet Valley Loop", "aa_subtitle": "Two easy days", "aa_summary": "Wording summary",
           "aa_description": None, "aa_highlights": json.dumps(["Lantern streets", {"text": "Sea breeze"}]),
           "aa_itineraries": "Day 1 — Arrive in Hoi An\nLanterns at dusk.\n\nDay 2 — Leave\nFly home."}
PLACES = [{"key": "hoi an", "id": "aa118100-0000-4000-8000-0000000000e1", "name": "Hoi An", "lat": 15.88, "lng": 108.33,
           "located_by": "geoapify", "geo_precision": "point"},
          {"key": "da nang", "id": "aa118100-0000-4000-8000-0000000000e2", "name": "Da Nang", "lat": 16.05,
           "lng": 108.2, "located_by": "mapbox", "geo_precision": "point"}]
DESCRIBE = [{"id": PHOTO_A, "available": True, "place_label": "Old town", "country": "Vietnam", "credit": "AA",
             "width": 1600, "height": 900, "place": "Hoi An"},
            {"id": PHOTO_B, "available": True, "place_label": None, "country": "Vietnam", "credit": "AA",
             "width": 1600, "height": 1067, "place": "Quiet Bay"},
            {"id": PHOTO_GONE, "available": False, "place_label": "Rejected", "country": "Vietnam", "credit": None,
             "width": None, "height": None, "place": None}]


class _Pool:
    """Answers each SQL by a marker found in it; records audit INSERTs."""

    def __init__(self, *, row=None, wording=None, places=PLACES, describe=DESCRIBE, draft=None):
        self.row, self.wording, self.places, self.describe, self.draft = row, wording, places, describe, draft
        self.executed = []

    def _answer(self, sql):
        if "FROM silver_aa_internal.raw_tour_fact_draft" in sql:
            return self.draft
        if "FROM silver_aa_internal.raw_tours rt" in sql:
            return self.row
        if "silver_aa_internal.generated_content gc" in sql:
            return self.wording
        if "FROM shared.destinations d" in sql:
            return self.places
        if "FROM shared.place_photo p" in sql:
            return self.describe
        raise AssertionError(f"unexpected SQL: {sql[:80]}")

    def acquire(self):
        pool = self

        class _Conn:
            def transaction(self):
                @asynccontextmanager
                async def _tx():
                    yield
                return _tx()

            async def fetchrow(self, sql, *args):
                return pool._answer(sql)

            async def fetch(self, sql, *args):
                return pool._answer(sql)

            async def execute(self, sql, *args):
                pool.executed.append((sql, args))

        @asynccontextmanager
        async def _cm():
            yield _Conn()
        return _cm()


async def _secret():
    return SECRET


async def _no_secret():
    return None


def _ttl(minutes=30):
    async def ttl():
        return minutes
    return patch.object(policy, "preview_ttl_minutes", ttl)


def _issue(pool, **kw):
    with _ttl(kw.pop("ttl", 30)):
        return asyncio.run(PV.issue(pool, TOUR, actor="writer@example.test", now=NOW, secret_reader=kw.pop(
            "secret_reader", _secret), **kw))


def _redeem(pool, token, *, now=NOW + 60, secret_reader=_secret):
    return asyncio.run(PV.redeem(pool, token, now=now, secret_reader=secret_reader))


# ── the token ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_cross_language_vector_verifies():
    claims = PV.verify(SECRET, VECTOR, now=1_999_999_000)
    assert claims == PV.Claims(tour_id=TOUR, version="0123456789abcdef", expires_at=2_000_000_000,
                               issued_at=1_999_998_200, nonce="AAAAAAAAAAAA")
    assert PV.encode(SECRET, tour_id=TOUR, version="0123456789abcdef", issued_at=1_999_998_200,
                     expires_at=2_000_000_000, nonce="AAAAAAAAAAAA") == VECTOR


def test_the_signing_key_is_a_sub_key_of_the_shared_secret():
    assert PV.subkey(SECRET) == hmac.new(SECRET.encode(), b"aa.tour-preview.v1", hashlib.sha256).digest()
    assert PV.subkey(SECRET) != SECRET.encode()


def test_a_token_signed_with_the_raw_secret_is_refused():
    head = VECTOR.rsplit(".", 1)[0]
    raw = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), head.encode(), hashlib.sha256).digest()).rstrip(b"=")
    with pytest.raises(PV.PreviewError) as e:
        PV.verify(SECRET, f"{head}.{raw.decode()}", now=NOW)
    assert (e.value.status, e.value.code) == (404, "preview_not_found")


def test_each_issue_gets_its_own_nonce():
    a = PV.encode(SECRET, tour_id=TOUR, version="0123456789abcdef", issued_at=NOW, expires_at=NOW + 60)
    b = PV.encode(SECRET, tour_id=TOUR, version="0123456789abcdef", issued_at=NOW, expires_at=NOW + 60)
    assert a != b


def _tamper_payload(token: str, **change) -> str:
    _, payload, sig = token.split(".")
    data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    data.update(change)
    body = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).rstrip(b"=").decode()
    return f"tp1.{body}.{sig}"


@pytest.mark.parametrize("token", [
    None, "", "tp1", "tp1..", "x" * 600, VECTOR.replace("tp1.", "tp2."), VECTOR[:-1] + ("A" if VECTOR[-1] != "A" else "B"),
    _tamper_payload(VECTOR, e=2_100_000_000), _tamper_payload(VECTOR, t="22222222-2222-4222-8222-222222222222"),
    VECTOR + "=", VECTOR.replace(".", "/", 1),
])
def test_a_malformed_or_tampered_token_is_not_found(token):
    with pytest.raises(PV.PreviewError) as e:
        PV.verify(SECRET, token, now=NOW)
    assert (e.value.status, e.value.code) == (404, "preview_not_found")


def test_a_token_of_another_secret_is_not_found():
    with pytest.raises(PV.PreviewError) as e:
        PV.verify("another-secret", VECTOR, now=NOW)
    assert e.value.code == "preview_not_found"


@pytest.mark.parametrize("now", [2_000_000_000, 2_000_000_001])
def test_a_token_at_or_past_its_expiry_is_expired(now):
    with pytest.raises(PV.PreviewError) as e:
        PV.verify(SECRET, VECTOR, now=now)
    assert (e.value.status, e.value.code) == (410, "preview_expired")


def test_a_signed_token_with_a_malformed_version_is_not_found():
    token = PV.encode(SECRET, tour_id=TOUR, version="NOT-HEX", issued_at=NOW, expires_at=NOW + 60)
    with pytest.raises(PV.PreviewError) as e:
        PV.verify(SECRET, token, now=NOW)
    assert e.value.code == "preview_not_found"


# ── the draft version ──────────────────────────────────────────────────────────────────────────────────────────────

def test_the_version_ignores_the_save_time_and_follows_every_shown_change():
    row, facts = _row(), _facts()
    v = PV.draft_version(row, facts, WORDING)
    assert len(v) == 16 and v == PV.draft_version(row, _facts(saved_at="2026-12-01T00:00:00"), WORDING)
    assert v != PV.draft_version(row, _facts(name="Other"), WORDING)
    assert v != PV.draft_version(row, _facts(cover_photo=PHOTO_B), WORDING)
    assert v != PV.draft_version(row, facts, {**WORDING, "aa_summary": "Changed"})
    assert v != PV.draft_version(row, facts, {**WORDING, "id": "aa118100-0000-4000-8000-00000000d002"})
    assert v != PV.draft_version(_row(country="Laos", country_iso2="LA"), facts, WORDING)


@pytest.mark.parametrize("col,value", [("duration", "3 days 2 nights"), ("group_size", "2-4 travellers"),
                                       ("inclusions", "Guide\nLunch"), ("exclusions", "Tips"),
                                       ("best_time_to_go", "All year")])
def test_the_version_covers_every_served_column_the_page_renders(col, value):
    assert PV.draft_version(_row(), _facts(), WORDING) != PV.draft_version(_row(**{col: value}), _facts(), WORDING)


def test_a_change_of_a_rendered_column_after_the_issue_makes_the_link_stale():
    pool = _Pool(row=_row(), wording=WORDING)
    token = _token(pool)
    pool.row = _row(group_size="2-4 travellers")
    with pytest.raises(PV.PreviewError) as e:
        _redeem(pool, token)
    assert e.value.code == "preview_stale"


def test_the_lifetime_bound_is_the_setting_max():
    seed = json.loads((Path(__file__).resolve().parents[2] / "shared/settings/compiled_defaults.json").read_text())
    entry = next(d for d in seed["definitions"] if d["key"] == policy.PREVIEW_TTL_KEY)
    assert PV.MAX_LIFETIME_S == int(entry["max_value"]) * 60


@pytest.mark.parametrize("issued,expires", [
    (NOW, NOW + 240 * 60 + 1),          # longer than the setting allows, even with a valid signature
    (NOW + 61, NOW + 600),              # issued in the future (beyond the clock skew)
])
def test_a_signed_token_with_an_impossible_lifetime_is_not_found(issued, expires):
    token = PV.encode(SECRET, tour_id=TOUR, version="0123456789abcdef", issued_at=issued, expires_at=expires)
    with pytest.raises(PV.PreviewError) as e:
        PV.verify(SECRET, token, now=NOW)
    assert e.value.code == "preview_not_found"


def test_the_longest_allowed_lifetime_and_a_small_skew_pass():
    for issued, expires in ((NOW, NOW + 240 * 60), (NOW + 60, NOW + 600)):
        token = PV.encode(SECRET, tour_id=TOUR, version="0123456789abcdef", issued_at=issued, expires_at=expires)
        assert PV.verify(SECRET, token, now=NOW).expires_at == expires


# ── issue ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_issue_signs_a_link_for_the_setting_lifetime_and_audits_it_without_the_token(monkeypatch):
    monkeypatch.setenv("TRIPPLANNER_REVALIDATE_URL", "https://planner.example.test/api/revalidate/catalog")
    pool = _Pool(row=_row(), wording=WORDING)
    out = _issue(pool, ttl=45)
    assert out["url"] == f"https://planner.example.test/preview/tours/{out['token']}"
    assert out["ttl_minutes"] == 45 and out["state"] == "draft"
    assert out["expires_at"] == datetime.fromtimestamp(NOW + 45 * 60, tz=timezone.utc).isoformat()
    claims = PV.verify(SECRET, out["token"], now=NOW)
    assert (claims.tour_id, claims.expires_at, claims.issued_at) == (TOUR, NOW + 45 * 60, NOW)
    assert claims.version == out["draft_version"] == PV.draft_version(_row(), _facts(), WORDING)
    assert len(pool.executed) == 1
    sql, args = pool.executed[0]
    assert "audit_log" in sql and "raw_tour.tripplanner_preview_issued" in args
    assert not any(out["token"] in str(a) for a in args)


@pytest.mark.parametrize("pool,secret_reader,status,code", [
    (_Pool(row=_row()), _no_secret, 503, "preview_unavailable"),
    (_Pool(row=None), _secret, 404, "preview_not_found"),
    (_Pool(row=_row(entry_origin="excel")), _secret, 409, "preview_hand_made_only"),
    (_Pool(row=_row(source_status="inactive")), _secret, 409, "preview_retired"),
    (_Pool(row=_row(deleted_at=datetime(2026, 11, 1, tzinfo=timezone.utc))), _secret, 409, "preview_retired"),
])
def test_issue_refusals(pool, secret_reader, status, code):
    with pytest.raises(PV.PreviewError) as e:
        _issue(pool, secret_reader=secret_reader)
    assert (e.value.status, e.value.code) == (status, code)
    assert pool.executed == []


# ── redeem and the document ────────────────────────────────────────────────────────────────────────────────────────

def _token(pool):
    return _issue(pool)["token"]


def test_redeem_answers_the_tour_page_fields_from_the_draft():
    pool = _Pool(row=_row(), wording=WORDING)
    doc = _redeem(pool, _token(pool))
    assert (doc["contract"], doc["version"]) == ("catalog.tour.preview", 1)
    assert doc["preview"]["state"] == "draft" and doc["preview"]["expires_at"].startswith("2033-05-18")
    assert (doc["title"], doc["subtitle"], doc["summary"]) == ("Quiet Valley Loop", "Two easy days", "Wording summary")
    assert doc["highlights"] == ["Lantern streets", "Sea breeze"]
    assert (doc["country"], doc["country_iso2"], doc["duration_days"], doc["duration_raw"]) == (
        "Vietnam", "VN", 2, "2 days 1 night")
    assert doc["from_price"] is None and doc["lifecycle_stage"] is None
    assert doc["days"] == [
        {"day_number": 1, "title": "Arrive in Hoi An", "body": "Lanterns at dusk.", "places": ["Hoi An", "Quiet Bay"]},
        {"day_number": 2, "title": "Leave", "body": "Fly home.", "places": ["Da Nang"]}]
    hoi, bay, dan = doc["places"]
    assert (hoi["lat"], hoi["lng"], hoi["destination_name"], hoi["precision"]) == (15.88, 108.33, "Hoi An", "point")
    assert (bay["lat"], bay["destination_id"]) == (None, None)        # a typed place: no pin
    assert (dan["day_number"], dan["position"]) == (2, 1)
    # cover first, then the day photos; a photo the library no longer serves is left out
    assert [p["photo_id"] for p in doc["photos"]] == [PHOTO_A, PHOTO_B]
    assert [p["position"] for p in doc["photos"]] == [1, 2]
    assert doc["photos"][0]["path"] == f"/content/photos/{PHOTO_A}"
    assert doc["photos"][0]["url"].endswith(f"/content/photos/{PHOTO_A}?size=large")
    assert doc["photos"][1]["place_label"] == "Quiet Bay"
    assert doc["cover_url"] == doc["photos"][0]["url"] and doc["photo_count"] == 2


def _fact_draft(**facts):
    form = _facts(**facts)
    return {"id": 7, "tour_id": TOUR, "staging_id": None, "fields": ["src_summary", "group_size"],
            "before": json.dumps({}), "author": "writer@example.test", "reason": "r", "created_at": None,
            "after": json.dumps({"manual_facts": form, "src_summary": form["summary"],
                                 "group_size": "2-4 travellers"})}


def test_a_live_tour_with_an_open_facts_draft_previews_the_draft():
    pool = _Pool(row=_row(master_status="active", published_at=datetime(2026, 11, 1, tzinfo=timezone.utc)),
                 wording=None, draft=_fact_draft(summary="Draft summary"))
    doc = _redeem(pool, _token(pool))
    assert doc["summary"] == "Draft summary" and doc["group_size"] == "2-4 travellers"
    assert doc["preview"]["state"] == "live"
    token = _token(pool)
    pool.draft = _fact_draft(summary="Saved again")          # a later save of the draft makes the link stale
    with pytest.raises(PV.PreviewError) as e:
        _redeem(pool, token)
    assert e.value.code == "preview_stale"


def test_without_a_wording_draft_the_days_come_from_the_facts():
    pool = _Pool(row=_row(), wording=None)
    doc = _redeem(pool, _token(pool))
    assert doc["title"] == "Quiet Valley Loop" and doc["summary"] == "Facts summary"
    assert [(d["day_number"], d["title"], d["body"]) for d in doc["days"]] == [
        (1, "Arrive", "Walk the old town."), (2, "Leave", "Fly home.")]


def test_a_change_of_the_facts_after_the_issue_makes_the_link_stale():
    pool = _Pool(row=_row(), wording=WORDING)
    token = _token(pool)
    pool.row = _row(manual_facts=json.dumps(_facts(summary="Changed")))
    with pytest.raises(PV.PreviewError) as e:
        _redeem(pool, token)
    assert (e.value.status, e.value.code) == (410, "preview_stale")


def test_a_change_of_the_wording_after_the_issue_makes_the_link_stale():
    pool = _Pool(row=_row(), wording=WORDING)
    token = _token(pool)
    pool.wording = {**WORDING, "aa_itineraries": WORDING["aa_itineraries"] + " Changed."}
    with pytest.raises(PV.PreviewError) as e:
        _redeem(pool, token)
    assert e.value.code == "preview_stale"


def test_a_plain_save_without_change_keeps_the_link():
    pool = _Pool(row=_row(), wording=WORDING)
    token = _token(pool)
    pool.row = _row(manual_facts=json.dumps(_facts(saved_at="2026-11-30T10:00:00")))
    assert _redeem(pool, token)["tour_id"] == TOUR


@pytest.mark.parametrize("row", [None, _row(entry_origin="excel"), _row(source_status="inactive")])
def test_a_tour_that_left_the_workspace_is_not_found(row):
    pool = _Pool(row=_row(), wording=WORDING)
    token = _token(pool)
    pool.row = row
    with pytest.raises(PV.PreviewError) as e:
        _redeem(pool, token)
    assert (e.value.status, e.value.code) == (404, "preview_not_found")


def test_an_expired_link_is_refused_before_any_read():
    pool = _Pool(row=_row(), wording=WORDING)
    token = _token(pool)
    pool.row = None   # would be a 404 if read
    with pytest.raises(PV.PreviewError) as e:
        _redeem(pool, token, now=NOW + 31 * 60)
    assert e.value.code == "preview_expired"


def test_redeem_without_the_secret_is_unavailable():
    with pytest.raises(PV.PreviewError) as e:
        _redeem(_Pool(row=_row()), VECTOR, secret_reader=_no_secret)
    assert (e.value.status, e.value.code) == (503, "preview_unavailable")


def test_places_unreadable_still_serve_the_preview_without_pins():
    class _Broken(_Pool):
        def _answer(self, sql):
            if "FROM shared.destinations d" in sql:
                raise RuntimeError("no grant")
            return super()._answer(sql)
    pool = _Broken(row=_row(), wording=WORDING)
    doc = _redeem(pool, _token(pool))
    assert all(p["lat"] is None for p in doc["places"])


# ── routes ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_issue_route_is_a_content_write():
    assert ("POST", ROUTE) in POLICY
    for role in ("admin", "content_lead", "content"):
        assert denial_reason(principal_from_role(role), "POST", ROUTE) is None, role
    for role in ("viewer", "finance", "support"):
        assert denial_reason(principal_from_role(role), "POST", ROUTE) is not None, role


def _req(pool=None):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool or _Pool())),
                           headers={}, state=SimpleNamespace())


def test_the_issue_route_answers_the_link_and_maps_refusals():
    async def ok(pool, tour_id, *, actor):
        return {"tour_id": tour_id, "url": "u"}

    async def refused(pool, tour_id, *, actor):
        raise PV.PreviewError(409, "preview_hand_made_only", "no")
    with patch.object(R, "request_actor", lambda r: "writer"), patch.object(PV, "issue", ok):
        assert asyncio.run(R.tripplanner_preview(TOUR, _req()))["url"] == "u"
    with patch.object(R, "request_actor", lambda r: "writer"), patch.object(PV, "issue", refused):
        with pytest.raises(HTTPException) as e:
            asyncio.run(R.tripplanner_preview(TOUR, _req()))
    assert e.value.status_code == 409 and e.value.headers["X-Error-Code"] == "preview_hand_made_only"
    with pytest.raises(HTTPException) as e:
        asyncio.run(R.tripplanner_preview("not-a-uuid", _req()))
    assert e.value.status_code == 404


def test_the_document_matches_the_contract_model():
    pool = _Pool(row=_row(), wording=WORDING)
    doc = _redeem(pool, _token(pool))
    assert PUB.TourPreview.model_validate(doc).model_dump(mode="json") == doc


def test_the_public_route_answers_no_store_noindex_and_no_referrer():
    pool = _Pool(row=_row(), wording=WORDING)
    doc = _redeem(pool, _token(pool))

    async def ok(pool, token):
        return doc

    async def stale(pool, token):
        raise PV.PreviewError(410, "preview_stale", "changed")
    with patch.object(PV, "redeem", ok):
        res = asyncio.run(PUB.tour_preview(_req(), VECTOR))
    assert res.status_code == 200 and json.loads(res.body)["tour_id"] == TOUR
    for r in (res,):
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-robots-tag"] == "noindex, nofollow"
        assert r.headers["referrer-policy"] == "no-referrer"
    with patch.object(PV, "redeem", stale):
        res = asyncio.run(PUB.tour_preview(_req(), VECTOR))
    assert res.status_code == 410 and res.headers["x-error-code"] == "preview_stale"
    assert res.headers["cache-control"] == "no-store"
    assert json.loads(res.body) == {"detail": {"code": "preview_stale", "message": "changed"}}


def test_the_public_route_reads_nothing_for_a_bad_token(monkeypatch):
    monkeypatch.setenv("TRIPPLANNER_REVALIDATE_SECRET", SECRET)    # the purge job's local override of the secret
    pool = _Pool()   # any SQL would raise "unexpected SQL"
    for token in ("tp1.bad.token", PV.encode("another-secret", tour_id=TOUR, version="0123456789abcdef",
                                              issued_at=NOW, expires_at=NOW + 60)):
        res = asyncio.run(PUB.tour_preview(_req(pool), token))
        assert res.status_code == 404 and res.headers["x-error-code"] == "preview_not_found"


# ── logs never hold the token ──────────────────────────────────────────────────────────────────────────────────────

def test_no_log_line_holds_the_token(monkeypatch):
    """The request_completed line, any structlog line and uvicorn's access log keep at most a 12-character prefix."""
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    saved_structlog = structlog.get_config()
    access = logging.getLogger("uvicorn.access")
    saved_access = (list(access.handlers), access.propagate, access.disabled, list(access.filters))
    buf = io.StringIO()
    log_config.configure_logging("cis-api", stream=buf)
    try:
        app = FastAPI()
        app.include_router(PUB.public_router)
        app.state.pool = _Pool()

        async def redeem(pool, token):
            structlog.get_logger("probe").warning("probe", path=f"/content/tour-previews/{token}", raw=token)
            raise PV.PreviewError(410, "preview_expired", "expired")
        app.add_middleware(RequestIdMiddleware)
        monkeypatch.setattr(PV, "redeem", redeem)
        with TestClient(app) as client:
            assert client.get(f"/content/tour-previews/{VECTOR}").status_code == 410
        # uvicorn's access log (disabled by configure_logging) is filtered too, in case it is switched back on
        record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                                   ("1.2.3.4:5", "GET", f"/content/tour-previews/{VECTOR}", "1.1", 200), None)
        assert all(f.filter(record) for f in access.filters)
        assert VECTOR not in record.getMessage() and VECTOR[:12] in record.getMessage()
        lines = [json.loads(x) for x in buf.getvalue().splitlines() if x.strip()]
    finally:
        for h in list(root.handlers):
            if h.get_name() == log_config.HANDLER_NAME:
                root.removeHandler(h)
        for h in saved_handlers:
            if h not in root.handlers:
                root.addHandler(h)
        root.setLevel(saved_level)
        access.handlers[:] = saved_access[0]
        access.propagate, access.disabled = saved_access[1], saved_access[2]
        access.filters[:] = saved_access[3]
        structlog.configure(**saved_structlog)
        structlog.contextvars.clear_contextvars()
    completed = [x for x in lines if x.get("event") == "request_completed"]
    assert completed and completed[0]["path"] == f"/content/tour-previews/{VECTOR[:12]}~redacted"
    assert completed[0]["route"] == "/content/tour-previews/{token}"
    assert any(x.get("event") == "probe" for x in lines)
    assert not any(VECTOR in json.dumps(x) for x in lines)
    head, sig = VECTOR.rsplit(".", 1)
    assert not any(sig in json.dumps(x) or head in json.dumps(x) for x in lines)
