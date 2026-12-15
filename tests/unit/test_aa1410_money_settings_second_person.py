"""AA-1410 — a money limit of the custom-role S1 runs needs a second administrator to raise it, even on Dev.

api/services/settings_registry.py ``_own_refused``: the proposer's own approval of a change that loosens one of the four
keys (a higher tours / USD / auto-publish count, the switch toward 'on') is refused (409 second_person_required)
whatever cis.settings.two_person_approval says; lowering stays a recorded self-approval. The same predicate hides the
proposer's own loosening from their My work count. Bounds: a value above the migration ceiling is refused.

No DB: fake connections; invented ids only."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest

from api.services import settings_registry as reg
from services.content_generation import s1_custom_role_settings as keys
from shared import settings

ME = "admin:71410000-0000-4000-8000-0000000000f1"
OTHER = "admin:71410000-0000-4000-8000-0000000000f2"


class _Conn:
    """The value in force (``in_force``: None = never approved) read in a savepoint; records UPDATEs."""

    def __init__(self, in_force=None, error=None):
        self.in_force, self.error, self.updates = in_force, error, []

    def transaction(self):
        class _Tx:
            async def __aenter__(self_inner):
                return None

            async def __aexit__(self_inner, *exc):
                return False
        return _Tx()

    async def fetchrow(self, sql, *args):
        if "UPDATE shared.setting_value" in sql:
            self.updates.append(args)
            return None    # stops _decide right after the self-approval rule (already_decided)
        if self.error:
            raise self.error
        return None if self.in_force is None else {"value_text": json.dumps(self.in_force)}


@pytest.fixture(autouse=True)
def two_person_off(monkeypatch):
    async def off(_conn):
        return False

    monkeypatch.setattr(reg, "two_person_on", off)
    monkeypatch.setattr(reg, "_content_switch_on", off)


def _proposal(key, value, by=ME):
    return {"id": "71410000-0000-4000-8000-0000000000aa", "key": key, "value": value, "proposed_by": by}


def _decide(conn, key, value, actor=ME):
    return asyncio.run(reg._decide(conn, settings.definition(key), _proposal(key, value), actor=actor, approve=True,
                                   note=None))


def test_the_four_keys_are_maker_checker_with_their_ceilings():
    expect = {keys.MAX_TOURS: (10, 0, 25), keys.DAILY_USD: (10, 0, 30), keys.AUTO_PUBLISH_DAILY_MAX: (5, 0, 25)}
    for key, (default, lo, hi) in expect.items():
        d = settings.definition(key)
        assert (d.default_value, d.min_value, d.max_value, d.approval, d.enforced) == (default, lo, hi,
                                                                                       "maker_checker", True), key
    assert keys.SECOND_PERSON_TO_LOOSEN == frozenset(keys.ALL)


@pytest.mark.parametrize("key,value", [(keys.MAX_TOURS, 11), (keys.DAILY_USD, 12.5),
                                       (keys.AUTO_PUBLISH_DAILY_MAX, 6), (keys.AUTO_PUBLISH, "shadow")])
def test_raising_a_cap_self_approval_refused_with_two_person_off(key, value):
    """Negative / permission: one administrator alone never raises company spend."""
    conn = _Conn(in_force="off" if key == keys.AUTO_PUBLISH else None)
    with pytest.raises(reg.SettingsError) as e:
        _decide(conn, key, value)
    assert (e.value.status, e.value.code) == (409, "second_person_required")
    assert "second administrator" in e.value.detail
    assert conn.updates == []     # refused before any write


@pytest.mark.parametrize("key,value,in_force", [(keys.MAX_TOURS, 3, None), (keys.DAILY_USD, 5, 10),
                                                (keys.AUTO_PUBLISH, "off", "shadow")])
def test_lowering_a_cap_self_approval_allowed_and_recorded(key, value, in_force):
    conn = _Conn(in_force=in_force)
    assert asyncio.run(reg._own_refused(conn, settings.definition(key), {}, value=value)) is False
    with pytest.raises(reg.SettingsError) as e:   # the fake UPDATE finds nothing: the rule let it through
        _decide(conn, key, value)
    assert e.value.code == "already_decided"
    assert conn.updates and conn.updates[0][4] is True      # self_approved recorded


def test_a_second_administrator_approves_a_raise():
    conn = _Conn()
    with pytest.raises(reg.SettingsError) as e:
        _decide(conn, keys.MAX_TOURS, 12, actor=OTHER)
    assert e.value.code == "already_decided" and conn.updates[0][4] is False


def test_switch_toward_on_needs_second_person():
    assert keys.loosens(keys.AUTO_PUBLISH, "off", "shadow") and keys.loosens(keys.AUTO_PUBLISH, "shadow", "on")
    assert not keys.loosens(keys.AUTO_PUBLISH, "on", "shadow") and not keys.loosens(keys.AUTO_PUBLISH, "shadow", "off")
    assert keys.loosens(keys.AUTO_PUBLISH, "shadow", "weird")       # unknown counts as the loosest
    assert keys.loosens(keys.MAX_TOURS, 10, "x")                    # unreadable: fail closed
    assert not keys.loosens("cis.content.review.expire_live_days", 1, 9)


def test_an_unreadable_value_in_force_counts_as_a_raise():
    conn = _Conn(error=RuntimeError("down"))
    assert asyncio.run(reg._own_refused(conn, settings.definition(keys.MAX_TOURS), {}, value=3)) is True
    assert asyncio.run(reg._own_refused(None, settings.definition(keys.MAX_TOURS), {})) is True   # value unknown


@pytest.mark.parametrize("key,value", [(keys.MAX_TOURS, 26), (keys.DAILY_USD, 30.01),
                                       (keys.AUTO_PUBLISH_DAILY_MAX, 99), (keys.MAX_TOURS, -1)])
def test_value_above_ceiling_422(key, value):
    with pytest.raises(reg.SettingsError) as e:
        reg._check_value(settings.definition(key), value)
    assert (e.value.status, e.value.code) == (422, "out_of_bounds")


class _Rows:
    def __init__(self, rows, in_force=None):
        self.rows, self.in_force = rows, in_force

    async def fetch(self, sql, *args):
        return self.rows

    def transaction(self):
        return _Conn().transaction()

    async def fetchrow(self, sql, *args):
        return None if self.in_force is None else {"value_text": json.dumps(self.in_force)}


def _open(key, by, value, minute):
    return {"key": key, "proposed_by": by, "proposed_at": datetime(2026, 12, 12, 9, minute, tzinfo=timezone.utc),
            "value_text": json.dumps(value)}


def test_my_work_hides_own_loosening_proposal():
    assert "v.value::text AS value_text" in reg.OPEN_SUMMARY_SQL
    rows = [_open(keys.MAX_TOURS, ME, 15, 1),          # own raise: refused to approve alone -> hidden
            _open(keys.DAILY_USD, ME, 5, 2),           # own lowering: self-approvable -> counted
            _open(keys.MAX_TOURS, OTHER, 15, 3)]       # someone else's raise: counted
    got = asyncio.run(reg.open_proposals_summary(_Rows(rows), viewer=ME))
    assert got["count"] == 2


def test_the_registry_tells_the_dialog_which_keys_need_a_second_person_to_raise():
    """S313 live finding: the change dialog offered Save and approve on a raise the API refuses (409
    second_person_required). The definition now says so, with the enum order the server's loosens() uses."""
    for key in keys.ALL:
        out = reg._definition_out(settings.definition(key))
        assert out["second_person_to_loosen"] is True
        assert out["loosen_order"] == (list(keys.MODES) if key == keys.AUTO_PUBLISH else None)
    other = reg._definition_out(settings.definition("cis.today.sla_hours_content_to_publish"))
    assert other["second_person_to_loosen"] is False and other["loosen_order"] is None
