"""AA-1393 (S308) — the content role of the "Content + B2B desk" preset.

1. The publish rule of a custom role (api/services/content_publish_gate.py, api/routers/admin_pipeline/_publish.py): a
   custom role publishes tour content only when it holds ``content.publish`` itself, whatever the two-person switch;
   one without it gets 403 ``approval_required`` (the business owner approves tour content). Built-in roles keep their
   rules (the built-in ``content`` role still publishes through ``review.act`` while the switch is off).
2. Photos and Places / Place cards for the content roles (api/core/staff_authz.py): allowed and refused actions per
   route, for the built-in ``content`` role and for a custom role holding only the two new capabilities.

No DB: fake connections and requests; invented ids only."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.core import staff_authz
from api.core.staff_authz import StaffPrincipal, denial_reason, principal_from_role
from api.routers.admin_pipeline import _publish
from api.services import content_publish_gate as gate

WRITER = frozenset({"content.read", "content.write", "review.act"})
LEAD = WRITER | {"content.publish"}


# ── 1. The publish rule ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("switch,perms,custom,expected", [
    (False, WRITER, True, gate.APPROVAL_REQUIRED),      # the Content writer role: never publishes
    (True, WRITER, True, gate.APPROVAL_REQUIRED),
    (False, LEAD, True, None),                          # a custom role that holds content.publish: as before
    (True, LEAD, True, None),
    (False, WRITER, False, None),                       # the built-in content role, switch off: unchanged
    (True, WRITER, False, gate.TWO_PERSON_REQUIRED),
])
def test_refusal_of_a_custom_role(switch, perms, custom, expected):
    assert gate.refusal(switch=switch, perms=perms, actor="admin:zz-1", author=None, custom=custom) == expected


def test_needs_approval_is_custom_and_no_publish():
    assert gate.needs_approval(WRITER, True) is True
    assert gate.needs_approval(LEAD, True) is False
    assert gate.needs_approval(WRITER, False) is False
    assert gate.APPROVAL_REQUIRED in gate.MESSAGES and "approval" in gate.MESSAGES[gate.APPROVAL_REQUIRED]


def _request():
    return SimpleNamespace(headers={"x-admin-role": "content",
                                    "x-admin-user-id": "11111111-1111-4111-8111-111111111393"},
                           state=SimpleNamespace())


def _gate(monkeypatch, *, switch: bool, perms, custom: bool):
    async def switch_on(_conn):
        return switch

    monkeypatch.setattr(gate, "switch_on", switch_on)
    monkeypatch.setattr(_publish, "request_perms", lambda _r: frozenset(perms))
    monkeypatch.setattr(_publish, "request_is_custom", lambda _r: custom)
    monkeypatch.setattr(_publish, "request_actor", lambda _r: "admin:zz-1")


@pytest.mark.parametrize("switch", [False, True])
def test_enforce_refuses_a_custom_role_without_publish_whatever_the_switch(monkeypatch, switch):
    _gate(monkeypatch, switch=switch, perms=WRITER, custom=True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(_publish.enforce_publish_gate(object(), _request()))
    assert e.value.status_code == 403
    assert e.value.headers["X-Error-Code"] == gate.APPROVAL_REQUIRED
    assert e.value.detail["code"] == gate.APPROVAL_REQUIRED


def test_enforce_lets_the_builtin_content_role_publish_while_the_switch_is_off(monkeypatch):
    _gate(monkeypatch, switch=False, perms=WRITER, custom=False)
    assert asyncio.run(_publish.enforce_publish_gate(object(), _request())) is None


def test_enforce_lets_a_custom_role_with_publish_through(monkeypatch):
    _gate(monkeypatch, switch=False, perms=LEAD, custom=True)
    assert asyncio.run(_publish.enforce_publish_gate(object(), _request())) is None


def test_review_approve_gate_runs_the_custom_rule_while_the_switch_is_off(monkeypatch):
    """The Review Queue approve skips its editor reads while the switch is off, but not the custom-role rule."""
    _gate(monkeypatch, switch=False, perms=WRITER, custom=True)

    class _NoRead:
        async def fetchrow(self, *a, **k):
            raise AssertionError("no editor read while the switch is off")

    with pytest.raises(HTTPException) as e:
        asyncio.run(_publish.review_publish_gate(_NoRead(), _request(), "zz-review", "zz-tenant"))
    assert e.value.headers["X-Error-Code"] == gate.APPROVAL_REQUIRED


def test_request_is_custom_reads_the_principal_role(monkeypatch):
    monkeypatch.setattr(_publish, "_principal", lambda _r: StaffPrincipal(kind="staff", role="custom_zz_writer"))
    assert _publish.request_is_custom(object()) is True
    monkeypatch.setattr(_publish, "_principal", lambda _r: principal_from_role("content"))
    assert _publish.request_is_custom(object()) is False
    monkeypatch.setattr(_publish, "_principal", lambda _r: principal_from_role(None))   # the machine
    assert _publish.request_is_custom(object()) is False


def test_supply_content_publish_refuses_a_custom_role_without_publish(monkeypatch):
    """The supply content publish (a Booking hotel's or activity's text) runs the same rule, switch off."""
    from tests.unit.test_aa1151_supply_content_publish_gate import AUTHOR, _client, _post

    c, conn = _client(monkeypatch, switch=False)
    monkeypatch.setattr(_publish, "request_is_custom", lambda _r: True)
    monkeypatch.setattr(_publish, "request_perms", lambda _r: WRITER)
    r = _post(c, "content", AUTHOR)
    assert r.status_code == 403, r.text
    assert r.headers.get("x-error-code") == gate.APPROVAL_REQUIRED
    assert conn.reads == 0   # no author read while the switch is off


# ── 2. Photos and Places / Place cards ──────────────────────────────────────────────────────────────────────────

CARDS = "/admin/content-quality/place-cards"
REVIEW_ONLY = StaffPrincipal(kind="staff", role="custom_zz_places", auth="cognito",   # a verified custom session
                             perms=frozenset({"places.read", "place_cards.review", "docs.read"}))

ALLOWED = [
    ("GET", CARDS), ("GET", CARDS + "/duplicates"), ("GET", CARDS + "/{card_id}"),
    ("PATCH", CARDS + "/{card_id}"),                     # the status only (verified / rejected / auto_checked)
]
REFUSED = [
    ("POST", CARDS + "/build"), ("POST", CARDS + "/rebuild"), ("PATCH", CARDS + "/{card_id}/facts"),
    ("POST", CARDS + "/{keep_id}/merge"),                # merge, build and facts stay quality.write
    ("POST", "/admin/places/validity/fix"), ("POST", "/admin/places/backfill"), ("POST", "/admin/places/relocate"),
    ("POST", "/admin/places/dedupe/run"), ("POST", "/admin/places/merges/{merge_id}/undo"),
    ("PUT", "/admin/places/{destination_id}/shape"),     # place fixes stay ops.write
    ("POST", "/admin/facts"),                            # platform facts stay quality.write
]
PHOTOS = [("POST", "/admin/photos/{photo_id}/assign")]   # one photo / a folder's photos: tour, place or reject
# The bulk photo jobs (Drive sync, its daily schedule, the rendition backfill, the destination match that may rewrite
# the place covers TripPlanner shows, the import sheet) stay with content_lead and admin (photos.bulk).
PHOTO_JOBS = [("POST", "/admin/photos/sync"), ("POST", "/admin/photos/sync/schedule"),
              ("POST", "/admin/photos/medium-backfill"), ("POST", "/admin/photos/destination-match"),
              ("POST", "/admin/photos/import")]


@pytest.mark.parametrize("key", ALLOWED)
@pytest.mark.parametrize("who", ["content", "content_lead", "custom"])
def test_the_content_roles_read_place_cards_and_set_a_status(who, key):
    principal = REVIEW_ONLY if who == "custom" else principal_from_role(who)
    assert denial_reason(principal, *key) is None, (who, key)


@pytest.mark.parametrize("key", REFUSED)
@pytest.mark.parametrize("who", ["content", "custom"])
def test_the_content_roles_never_merge_build_edit_facts_or_fix_places(who, key):
    principal = REVIEW_ONLY if who == "custom" else principal_from_role(who)
    assert denial_reason(principal, *key) is not None, (who, key)


@pytest.mark.parametrize("key", PHOTOS)
def test_the_content_role_works_photos(key):
    assert denial_reason(principal_from_role("content"), *key) is None
    assert denial_reason(REVIEW_ONLY, *key) is not None   # photos.write is its own capability


@pytest.mark.parametrize("key", PHOTO_JOBS)
def test_the_bulk_photo_jobs_stay_with_content_lead_and_admin(key):
    writer = StaffPrincipal(kind="staff", role="custom_zz_writer", auth="cognito",
                            perms=frozenset({"photos.write", "places.read", "place_cards.review", "content.write"}))
    assert denial_reason(principal_from_role("content"), *key) is not None
    assert denial_reason(writer, *key) is not None
    for who in ("content_lead", "admin"):
        assert denial_reason(principal_from_role(who), *key) is None, (who, key)


@pytest.mark.parametrize("key", ALLOWED + PHOTOS + PHOTO_JOBS)
def test_the_read_only_viewer_gains_nothing(key):
    assert denial_reason(principal_from_role("viewer"), *key) is not None


def test_tenant_qa_keeps_place_cards_through_its_own_capabilities():
    for key in ALLOWED + REFUSED[:4]:
        assert denial_reason(principal_from_role("tenant_qa"), *key) is None, key


def test_the_new_capabilities_are_known_and_never_owner_only():
    new = {"places.read", "place_cards.review", "photos.bulk"}
    assert new <= staff_authz.CAPABILITIES
    from api.core import staff_roles
    assert new <= staff_roles.custom_allowed()   # a custom role may hold them
    assert not new & staff_authz.OWNER_PERMS
