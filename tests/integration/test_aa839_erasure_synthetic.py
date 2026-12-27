"""AA-839 — outside prod the data_erasure job touches synthetic data only, on real Postgres (handler as cis_app).

A tenant that is not synthetic, or a traveller with one row outside the synthetic tenants, is refused before the DRY
RUN is claimed and nothing is written; the DRY RUN says it beforehand; ``ENVIRONMENT=prod`` behaves as before.
Reuses the fixtures and helpers of test_aa839_erasure_job. Invented names only.
"""
from __future__ import annotations

import hashlib
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from test_aa839_erasure_job import ON, _run, _tenant, dev_shape, ej, pool, queue  # noqa: E402,F401 (fixtures)
from shared.jobs.registry import NonRetryable  # noqa: E402

PROD_ON = {**ON, "ENVIRONMENT": "prod"}


def _apply_of(subject: dict, dry_id: str, dry: dict) -> dict:
    return {**subject, "mode": "apply", "dry_run_job_id": dry_id, "approved_fingerprint": dry["fingerprint"],
            "approved_by": "N", "snapshot_id": "s"}


async def _notify(admin, tid, address: str):
    return await admin.fetchval(
        """INSERT INTO shared.notifications (tenant_id, actor_type, event_type, payload, target_roles)
           VALUES ($1::uuid, 'system', 'aa839.test', jsonb_build_object('from', $2::text), ARRAY['admin'])
           RETURNING id""", tid, address)


async def _unused(admin, dry_id: str) -> bool:
    return not await admin.fetchval("SELECT result ? 'used_by_apply' FROM shared.job WHERE id = $1::uuid", dry_id)


def _traveller() -> tuple[str, dict]:
    address = f"guest.{uuid.uuid4().hex[:8]}@example.com"
    return address, {"subject": "traveller", "email_sha256": hashlib.sha256(address.encode()).hexdigest()}


@pytest.mark.asyncio
async def test_a_tenant_that_is_not_synthetic_is_refused_outside_prod(pool):
    admin, _ = pool
    tid = await _tenant(pool, offboarded_days=40, canary=False)
    subject = {"subject": "tenant", "tenant": tid}
    dry_id, dry = await _run(pool, subject)
    assert dry["apply"]["synthetic_only"] == {"required": True, "refused": True, "code": "not_synthetic",
                                              "reason": "tenant", "rows": None}
    for env in (ON, {**ON, "ENVIRONMENT": "dev"}, {**ON, "ENVIRONMENT": "production"}):
        with pytest.raises(NonRetryable, match="^not_synthetic: "):
            await _run(pool, _apply_of(subject, dry_id, dry), env=env)
    assert await _unused(admin, dry_id)
    assert await admin.fetchval("SELECT count(*) FROM shared.tenants WHERE tenant_id = $1::uuid", tid) == 1
    # prod is unchanged, and the plan has the same fingerprint there
    prod_id, prod = await _run(pool, subject, env=PROD_ON)
    assert prod["fingerprint"] == dry["fingerprint"] and prod["apply"]["synthetic_only"]["refused"] is False
    _, res = await _run(pool, _apply_of(subject, prod_id, prod), env=PROD_ON)
    assert res["verified"] is True
    # nothing is left to write: the verification DRY RUN is not a refusal
    _, again = await _run(pool, subject)
    assert again["apply"]["synthetic_only"]["refused"] is False


@pytest.mark.asyncio
async def test_a_tenant_that_stops_being_synthetic_is_refused_inside_the_transaction(pool, monkeypatch):
    admin, _ = pool
    tid = await _tenant(pool, offboarded_days=40, canary=False)
    subject = {"subject": "tenant", "tenant": tid}
    dry_id, dry = await _run(pool, subject)
    real, locked = ej.synthetic.verdict, []

    async def stale_first(*a, lock=False, **k):
        locked.append(lock)
        v = await real(*a, lock=lock, **k)
        return v if lock else {**v, "refused": False}
    monkeypatch.setattr(ej.synthetic, "verdict", stale_first)
    with pytest.raises(NonRetryable, match="^not_synthetic: "):
        await _run(pool, _apply_of(subject, dry_id, dry), env=ON)
    assert locked == [False, True]
    assert await admin.fetchval("SELECT count(*) FROM shared.tenants WHERE tenant_id = $1::uuid", tid) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["real_tenant", "job_without_tenant", "job_bad_tenant"])
async def test_a_traveller_row_outside_the_synthetic_tenants_refuses_the_whole_apply(pool, case):
    admin, _ = pool
    address, subject = _traveller()
    mine = await _notify(admin, await _tenant(pool), address)
    if case == "real_tenant":
        await _notify(admin, await _tenant(pool, canary=False), address)
    else:
        extra = {"tenant_id": "not-a-uuid"} if case == "job_bad_tenant" else {}
        await queue.enqueue(admin, "t9_write", {"note": address, **extra})
    dry_id, dry = await _run(pool, subject)
    v = dry["apply"]["synthetic_only"]
    none = 1 if case == "job_without_tenant" else 0
    assert v == {"required": True, "refused": True, "code": "not_synthetic", "reason": "rows",
                 "rows": {"synthetic": 1, "not_synthetic": 1 - none, "no_tenant": none}}
    with pytest.raises(NonRetryable, match="^not_synthetic: "):
        await _run(pool, _apply_of(subject, dry_id, dry), env=ON)
    assert await _unused(admin, dry_id)
    assert await admin.fetchval("SELECT count(*) FROM shared.notifications WHERE id = $1", mine) == 1
    # prod is unchanged: the same rows are erased there
    prod_id, prod = await _run(pool, subject, env=PROD_ON)
    _, res = await _run(pool, _apply_of(subject, prod_id, prod), env=PROD_ON)
    assert res["verified"] is True and res["totals"] == {k: n for k, n in prod["totals"].items() if k != "manual"}


@pytest.mark.asyncio
async def test_a_traveller_with_no_row_is_not_refused(pool):
    _, subject = _traveller()
    dry_id, dry = await _run(pool, subject)
    assert dry["apply"]["synthetic_only"] == {"required": True, "refused": False, "code": None, "reason": None,
                                              "rows": None}
    _, res = await _run(pool, _apply_of(subject, dry_id, dry), env=ON)
    assert res["verified"] is True


@pytest.mark.asyncio
async def test_a_traveller_with_rows_only_in_synthetic_tenants_is_erased(pool):
    admin, _ = pool
    address, subject = _traveller()
    for tid in (await _tenant(pool), await _tenant(pool)):
        await _notify(admin, tid, address)
    await queue.enqueue(admin, "t9_write", {"tenant_id": tid, "note": address})
    dry_id, dry = await _run(pool, subject)
    assert dry["apply"]["synthetic_only"] == {"required": True, "refused": False, "code": None, "reason": None,
                                              "rows": {"synthetic": 3, "not_synthetic": 0, "no_tenant": 0}}
    _, res = await _run(pool, _apply_of(subject, dry_id, dry), env=ON)
    assert res["verified"] is True and sum(r["rows"] for r in res["applied"]) == 3
