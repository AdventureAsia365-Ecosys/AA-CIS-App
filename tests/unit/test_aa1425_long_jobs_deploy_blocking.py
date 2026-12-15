"""AA-1425 (S313 lessons guard; lesson "long CIS jobs must not be killed by a deploy; the gate must see them").

S313: a ship wave checked ``shared.job`` when it queued, then the deploy replaced the worker and released two running
``photo_sync`` jobs (Laos, Sri Lanka) mid-walk. The deploy gate (``worker.deploy_gate_status``) only waits for
``deploy_blocking`` kinds. This test makes every long kind (``expected_seconds`` >= ``LONG_SECONDS``) say which it is:
``deploy_blocking=True`` (the gate waits for it), or an entry of ``RESUMABLE_ON_RELEASE`` with the reason a release
mid-run is acceptable (the worker drains on SIGTERM and the new revision re-claims the released row, AA-993 G1-G4).

A new long kind fails here until it picks one. The ``S313 baseline`` entries were long and not blocking when this
guard was written; they are listed so the guard is green on main, and are to be reviewed (a follow-up of AA-1425):
an entry that turns out not to be safe to re-run moves to ``deploy_blocking=True``.
"""
from __future__ import annotations

import pytest

from shared.jobs.registry import JobKind, kinds
from shared.jobs.worker import load_kinds

LONG_SECONDS = 900  # technical-constant: what "long" means for this test (a deploy rolls in ~5 min)

_BASELINE = "S313 baseline: released on a deploy and re-claimed by the new worker (AA-993 G1-G4); not yet reviewed"
RESUMABLE_ON_RELEASE: dict[str, str] = {
    # Designed for a release mid-run (AA-993 G3): release_delay_seconds keeps the old task's thread from overlapping.
    "a3_atomize": "release_delay_seconds=120 (AA-993 G3): the re-claimed run atomizes what is left",
    "recompute": "release_delay_seconds=120 (AA-993 G3): a recompute is idempotent over its scope",
    # One implementation (services/jobs/retention_job.py): batched deletes by age, a re-run deletes what is left.
    "retention_*": "batched deletes by age: the re-claimed run deletes the rows that are still past the window",
    # A deploy-gate-exempt kind cannot be deploy_blocking (registry refuses the pair).
    "ai_usage_rollup": "deploy_gate_exempt rollup: recomputes whole days, a re-run rewrites the same rows",
    "embedding_reembed": _BASELINE,
    "llm_batch": _BASELINE,
    "photo_medium_backfill": _BASELINE,
    "place_dedupe": _BASELINE,
    "place_embed_fill": _BASELINE,
    "place_geocode": _BASELINE,
    "place_relocate": _BASELINE,
    "place_shape": _BASELINE,
    "s1_seo_prefetch": _BASELINE,
    "segment_research": _BASELINE,
    "tenant_backup": _BASELINE,
    "tour_paa_backfill": _BASELINE,
    "writing_memory_kpi_weekly": _BASELINE,
    "writing_memory_mine": _BASELINE,
    "writing_memory_r0": _BASELINE,
    "writing_signal_backfill": _BASELINE,
}


def _allowed(name: str, allow: dict[str, str]) -> bool:
    return name in allow or any(k.endswith("*") and name.startswith(k[:-1]) for k in allow)


def violations(all_kinds: dict[str, JobKind], allow: dict[str, str]) -> list[str]:
    return sorted(
        f"{k.name} (expected_seconds={k.expected_seconds}): set deploy_blocking=True, or add it to "
        "RESUMABLE_ON_RELEASE with the reason a deploy may release it mid-run"
        for k in all_kinds.values()
        if k.expected_seconds >= LONG_SECONDS and not k.deploy_blocking and not _allowed(k.name, allow))


def test_every_long_kind_blocks_the_deploy_or_says_why_a_release_is_fine():
    load_kinds()
    assert not violations(kinds(), RESUMABLE_ON_RELEASE), "\n".join(violations(kinds(), RESUMABLE_ON_RELEASE))


def test_photo_sync_and_the_known_blocking_kinds_block_the_deploy():
    load_kinds()
    k = kinds()
    for name in ("photo_sync", "s1_batch_ingest", "data_erasure", "writing_memory_r2", "writing_memory_shadow"):
        assert k[name].deploy_blocking, name
        assert not _allowed(name, RESUMABLE_ON_RELEASE), f"{name} is blocking: drop its allowlist entry"


def test_allowlist_has_no_stale_entry():
    """An entry must name a registered long, non-blocking kind (or a prefix that matches one)."""
    load_kinds()
    long_open = [n for n, k in kinds().items() if k.expected_seconds >= LONG_SECONDS and not k.deploy_blocking]
    for entry, reason in RESUMABLE_ON_RELEASE.items():
        assert reason.strip(), entry
        assert any(_allowed(n, {entry: reason}) for n in long_open), f"stale RESUMABLE_ON_RELEASE entry: {entry}"


def _kind(name: str, seconds: int, blocking: bool = False) -> JobKind:
    async def handler(ctx):
        return None
    return JobKind(name, handler, expected_seconds=seconds, deploy_blocking=blocking)


@pytest.mark.parametrize("kind, allow, refused", [
    (_kind("photo_sync", 1800), {}, True),                                  # the S313 kind as it was
    (_kind("photo_sync", 1800, blocking=True), {}, False),
    (_kind("s1_batch_ingest", 7200, blocking=True), {}, False),
    (_kind("retention_new_table", 1800), {"retention_*": "batched"}, False),
    (_kind("short_kind", 600), {}, False),
])
def test_violations_refuse_a_long_unlisted_non_blocking_kind(kind, allow, refused):
    assert bool(violations({kind.name: kind}, allow)) is refused
