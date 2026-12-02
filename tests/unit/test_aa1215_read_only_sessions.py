"""AA-1215 — a read-only staff session is never offered a write, and the API refuses the write.

Read-only sessions: an owner's "view as a lower role" session (AA-1157), a read-only role (viewer) and the Dev-only
E2E identity (``e2e_read_only``). The list routes' ``viewer`` / ``can_*`` hints fold in the one rule
(staff_read_only.session_read_only), so the admin pages hide Add / Send test / Refresh (alert recipients), the staff
writes and Assign; and every write of such a session is 403 (staff_policy), whatever the page shows.

The read-only identities are injected where the staff bearer middleware would put them (request_staff_identity), on
the real app with the in-memory alert recipients DB of AA-913.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.core import staff_authz, staff_read_only
from api.routers import admin_alert_recipients, admin_platform, admin_session
from tests.unit.test_aa913_admin_alert_recipients import (  # noqa: F401 — pytest fixtures of the AA-913 suite
    BASE, _env, _h, client, db, issuer, sns,
)

ALL_ADMIN_CAPS = staff_authz.ROLE_PERMS["admin"]


def _identity(kind: str, admin_id: str):
    """A verified Cognito identity as the staff bearer middleware leaves it."""
    base = dict(auth="cognito", admin_id=admin_id, is_owner=True, display_name="Owner", role="admin",
                e2e_read_only=False, e2e_allowlisted_writes=False, view_as=None)
    if kind == "e2e":
        base.update(is_owner=False, e2e_read_only=True, e2e_allowlisted_writes=True)
    elif kind == "view_as":
        # The swapped identity of a view: the view role and its capabilities (here every admin capability, to show
        # the session alone refuses the write, not a missing capability).
        base.update(view_as=SimpleNamespace(session_id="11111111-2222-4333-8444-555555555555"),
                    capabilities=frozenset(ALL_ADMIN_CAPS))
    return SimpleNamespace(**base)


@pytest.fixture
def as_session(monkeypatch, db):  # noqa: F811
    """Make every request of the test run as `kind` (the identity the bearer middleware would have verified)."""
    def use(kind: str):
        ident = _identity(kind, db.admin_id)
        for mod in (staff_authz, staff_read_only, admin_alert_recipients, admin_platform):
            monkeypatch.setattr(mod, "request_staff_identity", lambda request, _i=ident: _i)
        return ident
    return use


# ── the one rule ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["e2e", "view_as"])
def test_session_read_only_matches_the_shell_hint(kind):
    principal = staff_authz.principal_from_role("admin", _identity(kind, "a1"))
    assert staff_read_only.session_read_only(principal) is True
    assert admin_session.session_hint(principal).read_only is True


def test_viewer_role_and_a_writing_admin():
    assert staff_read_only.session_read_only(staff_authz.principal_from_role("viewer")) is True
    owner = staff_authz.principal_from_role("admin", _identity("owner", "a1"))
    assert staff_read_only.session_read_only(owner) is False
    assert staff_read_only.session_read_only(staff_authz.MACHINE) is False


# ── alert recipients: the GET says read-only, every write is 403 ─────────────────────────────────────────────────

WRITES = [("post", BASE, {"email": "x@adventure.asia"}), ("post", BASE + "/test-email", None),
          ("post", BASE + "/refresh", None),
          ("delete", BASE + "/11111111-1111-1111-1111-111111111111", None),
          ("post", BASE + "/11111111-1111-1111-1111-111111111111/resend", None)]


@pytest.mark.parametrize("kind", ["e2e", "view_as"])
def test_alert_recipients_viewer_block_is_read_only(client, sns, as_session, kind):  # noqa: F811
    as_session(kind)
    resp = client.get(BASE, headers=_h())
    assert resp.status_code == 200, resp.text
    assert resp.json()["viewer"] == {"auth": "cognito", "can_write": False, "read_only": True}


@pytest.mark.parametrize("kind,detail", [("e2e", "e2e_read_only"), ("view_as", staff_authz.VIEW_AS_READ_ONLY)])
@pytest.mark.parametrize("method,path,body", WRITES)
def test_alert_recipients_refuse_read_only_writes(client, db, sns, as_session, kind, detail,  # noqa: F811
                                                  method, path, body):
    as_session(kind)
    resp = getattr(client, method)(path, headers=_h(), **({"json": body} if body else {}))
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == detail
    assert sns.subscribed == [] and sns.unsubscribed == [] and sns.list_calls == 0
    assert db.recipients == [] and db.jobs == []


@pytest.mark.parametrize("kind", ["e2e", "view_as"])
def test_alert_recipients_get_refresh_is_refused_too(client, sns, as_session, kind):  # noqa: F811
    as_session(kind)
    assert client.get(BASE + "?refresh=true", headers=_h()).status_code == 403
    assert sns.list_calls == 0


def test_viewer_role_is_refused_the_writes(client, sns):  # noqa: F811
    for method, path, body in WRITES:
        resp = getattr(client, method)(path, headers=_h(role="viewer"), **({"json": body} if body else {}))
        assert resp.status_code == 403, (method, path)


def test_a_writing_owner_keeps_the_writes(client, sns, as_session):  # noqa: F811
    as_session("owner")
    body = client.get(BASE, headers=_h()).json()
    assert body["viewer"] == {"auth": "cognito", "can_write": True, "read_only": False}
    assert client.get(BASE + "?refresh=true", headers=_h()).status_code == 200


# ── staff directory viewer block ─────────────────────────────────────────────────────────────────────────────────

def _staff_viewer(ident) -> dict:
    request = SimpleNamespace(headers={"x-admin-role": ident.role}, scope={"state": {"staff_identity": ident}})
    return admin_platform._viewer(request)


def test_staff_viewer_block_folds_in_the_view_as_session():
    owner = _staff_viewer(_identity("owner", "a1"))
    assert owner["can_write"] is True and owner["is_owner"] is True
    view = _staff_viewer(_identity("view_as", "a1"))
    assert view["can_write"] is False
