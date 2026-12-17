"""AA-1428 (S314 tour sync) — the steps after an A3 atomize, and which of them failed.

After a tour's atoms are written, its Segments, the brand-fit cache, the place-card links and the place job must follow
(services/export/handler._a3_atomize_chain). Each step is tried on its own, so one failure never stops the others, and
its error is written into the outcome. Before this module that was all: the job ended "succeeded" and nobody saw that
the tour's derived data was incomplete. The `a3_atomize` job now asks `failed_steps`: it runs the steps again on its
next attempt (the days already read are skipped, so nothing is paid twice) and, when the last attempt still has a
failed step, ends failed with the steps named.
"""
from __future__ import annotations

from typing import Callable

import structlog

logger = structlog.get_logger()

# outcome key of each step; a step that failed holds "failed: ..." / "enqueue failed: ..."
STEPS = ("segment_score_route", "brand_fit_cache_cleared", "place_cards_relink", "place_extract")
REDO_SEGMENTS = "redo_segment_ids"        # the Segments a repeat of the steps has to cover (dropped once all is well)


class A3StepsIncomplete(RuntimeError):
    """The atoms are written but a later step of the tour failed. Retryable: the next attempt runs the steps again."""

    def __init__(self, steps: list[str], outcome: dict):
        super().__init__(steps, outcome)
        self.steps = steps
        self.outcome = outcome

    def __str__(self) -> str:
        return "after atomize: " + "; ".join(f"{s} {self.outcome.get(s)}" for s in self.steps)


def failed_steps(outcome: dict) -> list[str]:
    """The steps of this outcome that failed, in order."""
    return [s for s in STEPS if isinstance(outcome.get(s), str)
            and outcome[s].startswith(("failed:", "enqueue failed:"))]


def _error(exc: Exception) -> str:
    return f"failed: {type(exc).__name__}: {str(exc)[:200]}"


async def relink_cards(pool, tour_id: str, outcome: dict) -> None:
    """AA-989 — the $0 place-card relink: a card link is keyed on atom_id, so every atom this run replaced lost its
    link. Rule skip + existing card by alias / core name + stored miss only, never a draft (max_places=0). BEFORE
    place_extract: the card fields are in its components_hash, a relink after it would extract the tour twice."""
    try:
        from services.acp_shared.place_cards import relink_tour_place_cards
        outcome["place_cards_relink"] = await relink_tour_place_cards(pool, str(tour_id))
    except Exception as exc:  # noqa: BLE001 — recorded; failed_steps() makes the job repeat it
        outcome["place_cards_relink"] = _error(exc)
        logger.warning("a3_place_cards_relink_failed", tour_id=tour_id, exc_info=True)


async def queue_places(pool, tour_id: str, version_id: str, outcome: dict) -> None:
    """AA-712 — queue the tour's places / day skeleton (`place_extract`, background kind)."""
    try:
        from services.places.enqueue import after_atomize
        from shared.llm_client.call_log import current_job_id
        outcome.update(await after_atomize(pool, tour_id=str(tour_id), version_id=str(version_id),
                                           atomize_job_id=current_job_id()))
    except Exception as exc:  # noqa: BLE001 — recorded; failed_steps() makes the job repeat it
        outcome["place_extract"] = "enqueue " + _error(exc)
        logger.warning("a3_place_extract_enqueue_failed", tour_id=tour_id, exc_info=True)


async def place_steps(pool, tour_id: str, version_id: str, outcome: dict, stop_if_asked: Callable[[str], None]) -> None:
    """The card links, then the place job. ``stop_if_asked`` (AA-993 G3) raises when the job was cancelled."""
    stop_if_asked("place_cards_relink")
    await relink_cards(pool, tour_id, outcome)
    stop_if_asked("place_extract")
    await queue_places(pool, tour_id, version_id, outcome)
    if not failed_steps(outcome):
        outcome.pop(REDO_SEGMENTS, None)


__all__ = ["A3StepsIncomplete", "REDO_SEGMENTS", "STEPS", "failed_steps", "place_steps", "queue_places",
           "relink_cards"]
