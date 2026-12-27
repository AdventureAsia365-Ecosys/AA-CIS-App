"""AA-1304: who sent the version of a tour that waits for review (api/services/tour_workspace_waiting.py)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from api.services import tour_workspace_waiting as WT
from api.services.data_coverage.defs import MASTER_TENANT
from services.content_generation import tour_draft as td
from services.quality import human_attest

TOUR = "6b0f4c1e-1304-4a00-9000-00000000aa01"
LAN = "6b0f4c1e-1304-4a00-9000-0000000000a1"
AT = datetime(2026, 12, 20, 3, 0, tzinfo=timezone.utc)


def _draft(**mark):
    row = {**{f: None for f in td.DRAFT_FIELDS}, "aa_name": "Velmora Lakes Trek", "version_num": 5,
           "parent_version_num": 4, "edited_at": AT}
    row["metadata"] = {"sent_for_approval": {"by": f"admin:{LAN}", "at": AT.isoformat(), "edited_at": AT.isoformat(),
                                             "text_sha": human_attest.text_sha(row), **mark}}
    return row


class _Conn:
    def __init__(self, pending=(), draft=None):
        self.pending, self.draft = pending, draft

    async def fetch(self, sql, *args):
        if sql is WT.PENDING_SQL:
            assert args == (TOUR, MASTER_TENANT)
            return self.pending
        return [{"id": i, "username": "lan", "email": None, "display_name": "Lan Vo"} for i in args[0] if i == LAN]

    async def fetchrow(self, sql, *args):
        assert sql is WT.DRAFT_SQL and args == (TOUR, MASTER_TENANT)
        return self.draft


@pytest.mark.parametrize("actor,want", [(f"admin:{LAN}", LAN), ("admin:", None), ("admin", None), ("job:wave", None),
                                        (None, None)])
def test_staff_id(actor, want):
    assert WT.staff_id(actor) == want


@pytest.mark.asyncio
async def test_nothing_waits():
    assert await WT.read(_Conn(), TOUR) == {"reviews": [], "draft": None}


@pytest.mark.asyncio
async def test_the_person_who_started_the_rewrite_or_nobody():
    out = await WT.read(_Conn([{"id": "r2", "created_at": AT, "started_by": f"admin:{LAN}"},
                               {"id": "r1", "created_at": AT, "started_by": None}]), TOUR)
    assert out["reviews"] == [{"id": "r2", "sent_at": AT.isoformat(), "sent_by": "Lan Vo"},
                              {"id": "r1", "sent_at": AT.isoformat(), "sent_by": None}]


@pytest.mark.asyncio
async def test_a_draft_counts_only_once_it_was_sent():
    out = await WT.read(_Conn(draft=_draft()), TOUR)
    assert out["draft"] == {"version_num": 5, "base_version_num": 4, "sent_at": AT.isoformat(), "sent_by": "Lan Vo",
                            "current": True}
    changed = await WT.read(_Conn(draft=_draft(changed=True)), TOUR)
    assert changed["draft"]["current"] is False
    never = {**_draft(), "metadata": {}}
    assert (await WT.read(_Conn(draft=never), TOUR))["draft"] is None
