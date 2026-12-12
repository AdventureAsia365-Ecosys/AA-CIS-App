"""AA-1273 (S312) — the non-code red rate (flaky budget) on Platform › Delivery: GET /admin/platform/delivery serves
each app's `non_code_red` block of the published summary typed (known keys only, numbers checked, null when the
summary has none) and coloured against the setting cis.delivery.non_code_red_target_pct (CIS 540, compiled defaults:
no database here). The summary is invented: this repo is public and ships no delivery data.
"""
from __future__ import annotations

import io
import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from api import main
from api.routers import admin
from api.services import delivery_metrics as dmx
from api.services import docs_reader
from services.reports import delivery_settings as ds
from shared import settings

SECRET = "the-real-secret"
PATH = "/admin/platform/delivery"
ADMIN = {"X-Admin-Secret": SECRET, "x-admin-role": "admin"}
KEY = "docs-reader/delivery/summary.json"


def _block(**over) -> dict:
    b = {
        "days": 30, "from": "2026-10-03T00:00:00Z", "to": "2026-11-02T00:00:00Z",
        "n": 50, "unread": 1, "green": 46, "red": 4, "non_code": 2, "code": 2,
        "by_cause": {"rerun_green": 1, "later_green": 0, "infra_step": 1},
        "value": 0.04, "red_rate": 0.08, "target": 0.5, "met": True, "extra": "dropped",
        "workflows": [{"workflow": "Deploy Lantern Dev", "runs": 50, "red": 4, "non_code": 2, "value": 0.04,
                       "extra": 1},
                      {"runs": 3}],
        "recent": [{"at": "2026-11-01T09:00:00Z", "workflow": "Deploy Lantern Dev", "cause": "rerun_green",
                    "sha": "a" * 40, "url": "https://github.com/example-org/lantern-repo/actions/runs/5"},
                   {"at": "2026-10-30T09:00:00Z", "workflow": "Deploy Lantern Dev", "cause": "made_up"}],
    }
    b.update(over)
    return b


def _app(app_id: str = "lantern", **over) -> dict:
    a = {"id": app_id, "name": app_id.title(), "repo": f"{app_id}-repo", "environment": "dev",
         "window": {"start": "2026-10-05T00:00:00Z", "end": "2026-11-02T00:00:00Z", "days": 28},
         "complete_since": "2026-08-01", "dora": {}, "ci": {}, "non_code_red": _block()}
    a.update(over)
    return a


def _summary(apps: list[dict]) -> dict:
    return {"format": 1, "generated_at": "2026-11-02T00:23:00Z", "environment": "dev",
            "source": {"repo": "AA-Ecosys", "sha": "b" * 40, "run_id": "77"},
            "definitions": {"non_code_red": {"days": 30, "target": 0.5}}, "collection": {}, "apps": apps}


class FakeS3:
    def __init__(self, objects):
        self.objects = objects

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            err = Exception("NoSuchKey")
            err.response = {"Error": {"Code": "NoSuchKey"}}
            raise err
        body = json.dumps(self.objects[Key]).encode()
        return {"Body": io.BytesIO(body), "ContentLength": len(body)}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("DOCS_READER_S3_PREFIX", raising=False)
    dmx.reset_cache()
    with patch.object(admin, "ADMIN_SECRET", SECRET), patch.object(docs_reader, "_bucket", lambda: "bucket"):
        yield
    dmx.reset_cache()


def _get(apps: list[dict], query: str = "") -> dict:
    with patch.object(docs_reader, "_s3_client", lambda: FakeS3({KEY: _summary(apps)})):
        res = TestClient(main.app).get(PATH + query, headers=ADMIN)
    assert res.status_code == 200, res.text
    return res.json()


# ── the route ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_block_is_served_typed_with_its_status_and_the_target_in_force():
    body = _get([_app(), _app("harbour", non_code_red=_block(value=0.06, non_code=3))])
    assert body["thresholds"]["non_code_red_target_pct"] == 5                 # the CIS 540 compiled default
    lantern, harbour = body["apps"]
    b = lantern["non_code_red"]
    assert b == {
        "days": 30, "from": "2026-10-03T00:00:00Z", "to": "2026-11-02T00:00:00Z",
        "n": 50, "unread": 1, "green": 46, "red": 4, "non_code": 2, "code": 2,
        "by_cause": {"rerun_green": 1, "later_green": 0, "infra_step": 1},
        "value": 0.04, "red_rate": 0.08,
        "workflows": [{"workflow": "Deploy Lantern Dev", "runs": 50, "red": 4, "non_code": 2, "value": 0.04}],
        "recent": [{"at": "2026-11-01T09:00:00Z", "workflow": "Deploy Lantern Dev", "cause": "rerun_green",
                    "sha": "a" * 40, "url": "https://github.com/example-org/lantern-repo/actions/runs/5"},
                   {"at": "2026-10-30T09:00:00Z", "workflow": "Deploy Lantern Dev", "cause": None, "sha": None,
                    "url": None}],
        "status": "green",                                                     # 4 % under 5 %
    }
    # the collector's own target and verdict are never served: the colour follows the CIS setting
    assert "target" not in b and "met" not in b
    assert harbour["non_code_red"]["status"] == "red"                         # 6 % over 5 %


def test_an_app_without_the_block_serves_null():
    body = _get([_app(non_code_red=None), {k: v for k, v in _app("harbour").items() if k != "non_code_red"}])
    assert [a["non_code_red"] for a in body["apps"]] == [None, None]


def test_the_status_follows_the_setting():
    real = settings.aget

    async def fake_aget(key, tenant_id=None):
        return 3 if key == ds.NON_CODE_RED_TARGET_PCT else await real(key, tenant_id)

    with patch.object(dmx.settings, "aget", fake_aget):
        body = _get([_app()])
    assert body["thresholds"]["non_code_red_target_pct"] == 3
    assert body["apps"][0]["non_code_red"]["status"] == "red"                  # 4 % is not under 3 %


def test_the_queue_and_git_sections_leave_it_out():
    for section in ("queue", "git"):
        body = _get([_app(queue={"wait": {}}, git={"daily": []})], f"?section={section}")
        assert all("non_code_red" not in a for a in body["apps"]), section


# ── the block and its colour ───────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("raw", [None, "4 %", 0.04, [], True])
def test_anything_but_an_object_is_no_block(raw):
    assert dmx.non_code_red_block(raw) is None


def test_broken_numbers_become_null_never_a_rate():
    b = dmx.non_code_red_block(_block(value=1.7, red_rate="8 %", n=-1, unread=True, green=2.5, days="30",
                                      by_cause="many", workflows="all", recent={"at": "x"}))
    assert b["value"] is None and b["red_rate"] is None
    assert (b["n"], b["unread"], b["green"], b["days"]) == (None, None, None, None)
    assert b["by_cause"] == {"rerun_green": None, "later_green": None, "infra_step": None}
    assert b["workflows"] == [] and b["recent"] == []
    assert dmx.non_code_red_block(_block(value=float("nan")))["value"] is None


def test_status_bands():
    def status(**over):
        return dmx.non_code_red_status(dmx.non_code_red_block(_block(**over)), 5, 5)

    assert status(value=0.0) == "green"
    assert status(value=0.0499) == "green"
    assert status(value=0.05) == "red"                                         # at the target is over target
    assert status(value=0.2) == "red"
    assert status(value=0.2, n=4) == "few"                                     # under cis.delivery.min_sample
    assert status(value=None) == "none"
    assert dmx.non_code_red_status(None, 5, 5) == "none"


def test_the_setting_is_a_compiled_delivery_key():
    d = settings.definition(ds.NON_CODE_RED_TARGET_PCT)
    assert d.default_value == 5 and d.area == "delivery" and d.value_type == "pct"
    assert ds.NON_CODE_RED_ALL == (ds.NON_CODE_RED_TARGET_PCT,)
    assert not set(ds.NON_CODE_RED_ALL) & (set(ds.ALL) | set(ds.QUEUE_ALL) | set(ds.RANGE_ALL))
