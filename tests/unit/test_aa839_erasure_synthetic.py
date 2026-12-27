"""AA-839 — outside prod an erasure apply touches synthetic data only (services/erasure/synthetic.py, no DB).

The job itself (refused before the claim and inside the transaction, prod unchanged) runs on real Postgres in
tests/integration/test_aa839_erasure_synthetic.py.
"""
from __future__ import annotations

import pytest

from services.erasure import plan as pl
from services.erasure import synthetic
from shared.jobs.registry import NonRetryable

TID = "11111111-2222-4333-8444-555555555555"
H = "a" * 64


class _SyntheticConn:
    """Rows per scanned table (their tenants) and the synthetic tenants; ``fail`` makes every read raise."""

    def __init__(self, owners=None, synthetic_ids=(), fail=False):
        self.owners, self.synthetic_ids, self.fail, self.sql = owners or {}, set(synthetic_ids), fail, []

    class _Savepoint:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *a):
            return False

    def transaction(self):
        return self._Savepoint()

    async def fetch(self, sql, *args):
        self.sql.append(sql)
        if self.fail:
            raise RuntimeError("no privilege")
        table = next((t for t in self.owners if pl.qname(t) in sql), None)
        return [{"tenant": t} for t in self.owners.pop(table)] if table else []

    async def fetchval(self, sql, tenant_id):
        if self.fail:
            raise RuntimeError("no privilege")
        return str(tenant_id) in self.synthetic_ids


SCANNED = {"shared.notifications", "shared.job"}
TRAVELLER = {"subject": "traveller", "email_sha256": H}


def _plan_rows(n):
    return [{"table": "shared.notifications:payload", "action": "delete", "rows": n},
            {"table": "shared.admin_users:email", "action": "manual", "rows": 4}]


@pytest.mark.parametrize("value,needed", [(None, True), ("", True), ("dev", True), ("staging", True), ("Prod", True),
                                          ("production", True), ("prod", False)])
def test_only_an_explicit_prod_lifts_the_synthetic_rule(value, needed, monkeypatch):
    assert synthetic.required({} if value is None else {"ENVIRONMENT": value}) is needed
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    if value is not None:
        monkeypatch.setenv("ENVIRONMENT", value)
    assert synthetic.required() is needed


@pytest.mark.asyncio
async def test_synthetic_verdict_of_a_traveller_plan():
    ok = await synthetic.verdict(_SyntheticConn({"shared.notifications": [TID, TID]}, [TID]), TRAVELLER,
                                 _plan_rows(2), SCANNED, env={})
    assert ok["refused"] is False and ok["rows"] == {"synthetic": 2, "not_synthetic": 0, "no_tenant": 0}
    assert synthetic.refusal(ok) is None
    mixed = await synthetic.verdict(_SyntheticConn({"shared.notifications": [TID, None, "other"]}, [TID]), TRAVELLER,
                                    _plan_rows(3), SCANNED, env={})
    assert mixed["code"] == "not_synthetic" and mixed["rows"] == {"synthetic": 1, "not_synthetic": 1, "no_tenant": 1}
    assert synthetic.refusal(mixed).startswith("not_synthetic: ") and TID not in synthetic.refusal(mixed)
    # fewer rows judged than the plan writes: refused, never assumed synthetic
    short = await synthetic.verdict(_SyntheticConn({"shared.notifications": [TID]}, [TID]), TRAVELLER, _plan_rows(2),
                                    SCANNED, env={})
    assert short["refused"] is True


@pytest.mark.asyncio
async def test_synthetic_verdict_fails_closed_and_locks_only_for_an_apply():
    broken = await synthetic.verdict(_SyntheticConn(fail=True), TRAVELLER, _plan_rows(1), SCANNED, env={})
    assert broken["reason"] == "unreadable" and synthetic.refusal(broken).startswith("not_synthetic: ")
    for lock in (False, True):
        conn = _SyntheticConn({"shared.notifications": [TID]}, [TID])
        await synthetic.verdict(conn, TRAVELLER, _plan_rows(1), SCANNED, env={}, lock=lock)
        assert conn.sql and all(s.endswith(" FOR UPDATE") is lock for s in conn.sql)
    # manual rows are not written, so a plan with nothing else reads nothing; prod reads nothing at all
    for rows, env in ((_plan_rows(0), {}), (_plan_rows(1), {"ENVIRONMENT": "prod"})):
        conn = _SyntheticConn(fail=True)
        v = await synthetic.verdict(conn, TRAVELLER, rows, SCANNED, env=env)
        assert v["refused"] is False and conn.sql == []


def test_every_written_traveller_scan_names_its_tenant():
    assert all(s.tenant for s in pl.traveller_scans() if s.action in ("delete", "redact"))


def test_enforce_raises_only_on_a_refusal():
    synthetic.enforce({"refused": False})
    with pytest.raises(NonRetryable, match="^not_synthetic: .*nothing written$"):
        synthetic.enforce({"refused": True, "reason": "tenant", "rows": None})
