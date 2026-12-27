"""AA-925 — the degraded counts of one job run (services/quality/degraded), optional for the worker."""
from __future__ import annotations


def _degraded_collect():
    """AA-925 — the per-job degraded collector (services/quality/degraded.collect); a null context when the
    module cannot load, so the worker never depends on it."""
    try:
        from services.quality import degraded
        return degraded.collect()
    except Exception:  # pragma: no cover
        from contextlib import nullcontext
        return nullcontext({})


def _degraded_result(result, box):
    """The job result with `degraded` counts added (dict / None results; anything else unchanged)."""
    try:
        from services.quality import degraded
        return degraded.merge_job_result(result, box)
    except Exception:  # pragma: no cover
        return result
