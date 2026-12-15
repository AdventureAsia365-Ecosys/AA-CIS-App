"""AA-1415 (S314) — GET /admin/sheet-reconcile (api/routers/admin_sheet_reconcile.py, api/services/sheet_reconcile_view.py):
the answer built from the stored sheet records and the CIS rows, no sheet data yet (200, a status), unreadable data (503),
the keys that never pass (file id, supplier, text), the score limits from the settings, the short cache, who may read it
and that nothing is written. Invented tours; a fake S3 and a fake pool."""
from __future__ import annotations

import io
import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from api import main
from api.routers import admin
from api.services import sheet_reconcile_view as view
from services.ingestion import policy
from shared import settings

SECRET = "the-real-secret"
PATH = "/admin/sheet-reconcile"


def _sheet(key, title, **over):
    return {"key": key, "country": "Bhutan", "countries": ["Bhutan"], "title": title, "aliases": [], "days": 5,
            "itinerary_day_count": 5, "fields": {"inclusions": True}, "removal": False,
            "source": {"file": "KAVORA (new template)", "tab": "Tour Data", "row": 7}, **over}


SHEETS = {"schema": "aa1415.sheets.v1", "read_at": "2026-12-12", "tours": [
    # what a richer file would hold next to the known keys: none of it may come back
    _sheet("BT-1", "Misty Ridge Walk", supplier="Zz Supplier Person", itinerary_text="Zz secret text",
           source={"file": "KAVORA (new template)", "file_id": "zz-file-id", "tab": "Tour Data", "row": 7}),
    _sheet("BT-2", "Cloud Pass Trek"),
]}
CIS_ROW = {"tour_id": "11111111-1111-4111-8111-111111111111", "country": "Bhutan", "country_iso2": "BT",
           "title": "Misty Ridge Walk", "duration": "5 days", "itinerary": "Day 1: Zz itinerary text.\nDay 2: Walk.",
           "has_highlights": False, "has_inclusions": False, "has_exclusions": False, "has_best_time": False,
           "has_price": False, "source_status": "active", "lifecycle_stage": "active", "deleted": False,
           "master_status": "active", "published": True}


class _ClientError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeS3:
    def __init__(self, value):
        self.value, self.calls = value, []

    def get_object(self, Bucket, Key):
        self.calls.append(Key)
        if isinstance(self.value, Exception):
            raise self.value
        body = self.value if isinstance(self.value, bytes) else json.dumps(self.value).encode()
        return {"Body": io.BytesIO(body)}


class FakePool:
    """A pool whose connection only answers ``fetch`` (a write would be an AttributeError)."""

    def __init__(self, rows):
        self.rows, self.queries = rows, []

    def acquire(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def fetch(self, sql, *args):
        self.queries.append((sql, args))
        return self.rows


@pytest.fixture(autouse=True)
def _env():
    view.reset_cache()
    with patch.object(admin, "ADMIN_SECRET", SECRET):
        yield
    view.reset_cache()


@pytest.fixture
def get(monkeypatch):
    """get(s3 value, rows=..., headers=...) -> (response, s3, pool)."""
    def call(value, rows=(CIS_ROW,), role="content"):
        s3, pool = FakeS3(value), FakePool(list(rows))
        monkeypatch.setattr(view, "_s3_client", lambda: s3)
        monkeypatch.setattr(main.app.state, "pool", pool, raising=False)
        headers = {"X-Admin-Secret": SECRET, "x-admin-role": role} if role else {}
        return TestClient(main.app).get(PATH, headers=headers), s3, pool
    return call


def test_the_answer_counts_and_explains_every_tour(get):
    res, s3, pool = get(SHEETS)
    assert res.status_code == 200 and s3.calls == ["content-sheets/latest.json"]
    assert res.headers["cache-control"] == "private, no-store"
    body = res.json()
    assert body["status"] == "ready" and body["sheets"] == {"read_at": "2026-12-12", "files": 1} and body["as_of"]
    (bt,) = body["per_country"]
    assert (bt["country"], bt["in_sheets"], bt["matched"], bt["missing"], bt["removal_active"]) == ("Bhutan", 2, 1, 1, 0)
    rows = {r["id"]: r for r in body["rows"]}
    assert rows["BT-1"]["reason"] == "fields_differ"
    assert {d["field"] for d in rows["BT-1"]["diffs"]} == {"itinerary_days", "inclusions"}
    assert rows["BT-2"]["status"] == "missing"
    assert (rows["BT-2"]["file"], rows["BT-2"]["tab"], rows["BT-2"]["row"]) == ("KAVORA (new template)", "Tour Data", 7)
    (sql, args), = pool.queries
    assert sql.lstrip().startswith("SELECT") and args == (view.AA_TENANT,)


def test_nothing_but_the_known_keys_comes_back(get):
    text = get(SHEETS)[0].text
    for leaked in ("zz-file-id", "Zz Supplier Person", "Zz secret text", "Zz itinerary text"):
        assert leaked not in text


def test_no_sheet_data_yet_is_a_normal_answer(get):
    res, _s3, pool = get(_ClientError("NoSuchKey"))
    assert res.status_code == 200 and res.json()["status"] == "no_sheet_data"
    assert pool.queries == [], "CIS is not read when there is nothing to compare"


@pytest.mark.parametrize("value", [
    _ClientError("AccessDenied"), b"not json", b"[]", {"schema": "other", "tours": []},
    {"schema": "aa1415.sheets.v1", "tours": [{"key": "K", "country": "Bhutan"}]},
    {"schema": "aa1415.sheets.v1", "tours": ["a tour"]},
], ids=["denied", "not-json", "a-list", "other-schema", "no-title", "tour-not-an-object"])
def test_unreadable_sheet_data_is_a_503_and_is_not_cached(get, value):
    res, _s3, _pool = get(value)
    assert res.status_code == 503 and "sheet data" in res.json()["detail"]
    assert get(SHEETS)[0].status_code == 200


def test_the_limits_come_from_the_settings(get, monkeypatch):
    real = settings.get
    values = {policy.RECONCILE_MIN_SCORE_KEY: 0.5, policy.BACKFILL_MIN_SCORE_KEY: 1.0}
    monkeypatch.setattr(settings, "get", lambda key, *a, **kw: values[key] if key in values else real(key, *a, **kw))
    body = get(SHEETS)[0].json()
    assert (body["min_score"], body["high_score"]) == (0.5, 1.0)


def test_the_answer_is_kept_for_a_short_time(get, monkeypatch):
    first = get(SHEETS)[0].json()
    res, s3, _pool = get(_ClientError("AccessDenied"))
    assert res.json() == first and s3.calls == []
    monkeypatch.setattr(view, "CACHE_TTL_S", -1)
    assert get({**SHEETS, "read_at": "2026-12-15"})[0].json()["sheets"]["read_at"] == "2026-12-15"


def test_who_may_read_it(get):
    from api.core import staff_authz

    assert ("GET", PATH) not in staff_authz.POLICY, "a content read, like the Upload page's own lists"
    for role in ("admin", "content_lead", "content"):
        assert get(SHEETS, role=role)[0].status_code == 200, role
    for role in ("finance", "support"):
        assert get(SHEETS, role=role)[0].status_code == 403, role
    assert get(SHEETS, role=None)[0].status_code in (401, 403)
