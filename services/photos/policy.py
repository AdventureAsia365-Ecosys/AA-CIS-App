"""AA-1367 (S308) — the policy values of the photo sync and the photo import sheet, read from the platform settings
registry (CIS 528, Platform › Settings; tech lead S279: a threshold or limit is a setting, never a code literal or an
env var alone).

    cis.content.photo_sync.name_fallback         a folder that starts with no known tour SKU may still match a tour by
                                                 its name (the rule before D7, kept while the folders are renamed)
    cis.content.photo_import.max_rows            the most photo rows one import sheet may hold
    cis.content.photo_import.min_cover_width_px  the narrowest country / tour cover (original width, pixels)
    cis.content.photo_import.min_body_width_px   the narrowest in-article photo (original width, pixels)

AA-1413 (CIS 542), the scale values of the source-by-source sync:

    cis.photos.sync_max_parallel_sources         photo_sync jobs (one per Drive source) the worker runs at once
    cis.photos.sync_max_new_per_run              new files one source run downloads; the rest waits for the next run
    cis.photos.sync_walk_max_depth               folder levels a walk descends below a source (deeper = counted)

AA-1413 follow-up (CIS 544, S313: the worker was OOM-killed twice on the Laos source), the memory bounds of a download:

    cis.photos.sync_max_file_mb                  a photo file larger than this is not downloaded (skipped, too_large)
    cis.photos.sync_decode_budget_mb             image memory the worker decodes at once across every photo_sync job
                                                 (each file's cost estimated from its header); a file whose cost is
                                                 at least this is processed alone

AA-1414 (CIS 549), how a photo folder is linked to a tour on its own (services/photos/folder_score.py):

    cis.photos.match_auto_min                    the lowest score the matcher links a folder at without a person
    cis.photos.match_review_min                  the lowest score that still offers candidates to a person
    cis.photos.match_margin_min                  how far behind the second tour must be
    cis.photos.match_code_name_min               the lowest name value of a folder that starts with a supplier's product
                                                 code (below it: not in the catalogue, nobody is asked)
    cis.photos.match_weights                     what the name, the length, the supplier and the places count (sum 1)
    cis.photos.match_places_full_share           the share of photo labels among the tour's places that counts in full

AA-1414 (CIS 551), when a photo gets a place of its country on its own (services/photos/place_match.py):

    cis.photos.match_place_auto_min              how near a spelling must be to a place name to be accepted
    cis.photos.match_place_review_min            how near it must be to be suggested to a person
    cis.photos.match_place_min_chars             the shortest place name accepted inside a longer file name
    cis.photos.place_match_on_sync               whether the photo_sync does it too (off until the first reviewed apply)

AA-1480 (CIS 566), where the photo URLs handed to the other apps point:

    cis.photos.public_host                       cis_api (the CIS photo route) or cdn (the photos CDN file); the photo
                                                 and catalog views read the same row through
                                                 shared.v_photo_public_host

:func:`name_fallback`, :func:`import_policy`, :func:`scale_policy`, :func:`memory_policy`, :func:`match_policy`,
:func:`place_policy`, :func:`place_match_on_sync`, :func:`public_host` and :func:`max_parallel_sources` read them (the
reader's cache; the compiled defaults when the database cannot be read).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import structlog

from services.photos.folder_score import MatchPolicy
from services.photos.place_match import PlacePolicy

logger = structlog.get_logger()

NAME_FALLBACK_KEY = "cis.content.photo_sync.name_fallback"
MAX_ROWS_KEY = "cis.content.photo_import.max_rows"
MIN_COVER_WIDTH_KEY = "cis.content.photo_import.min_cover_width_px"
MIN_BODY_WIDTH_KEY = "cis.content.photo_import.min_body_width_px"
MAX_PARALLEL_SOURCES_KEY = "cis.photos.sync_max_parallel_sources"
MAX_NEW_PER_RUN_KEY = "cis.photos.sync_max_new_per_run"
WALK_MAX_DEPTH_KEY = "cis.photos.sync_walk_max_depth"
MAX_FILE_MB_KEY = "cis.photos.sync_max_file_mb"
DECODE_BUDGET_MB_KEY = "cis.photos.sync_decode_budget_mb"
MATCH_AUTO_MIN_KEY = "cis.photos.match_auto_min"
MATCH_REVIEW_MIN_KEY = "cis.photos.match_review_min"
MATCH_MARGIN_MIN_KEY = "cis.photos.match_margin_min"
MATCH_CODE_NAME_MIN_KEY = "cis.photos.match_code_name_min"
MATCH_WEIGHTS_KEY = "cis.photos.match_weights"
MATCH_PLACES_FULL_SHARE_KEY = "cis.photos.match_places_full_share"
MATCH_KEYS: tuple[str, ...] = (MATCH_AUTO_MIN_KEY, MATCH_REVIEW_MIN_KEY, MATCH_MARGIN_MIN_KEY,
                               MATCH_CODE_NAME_MIN_KEY, MATCH_WEIGHTS_KEY, MATCH_PLACES_FULL_SHARE_KEY)   # CIS 549
PLACE_AUTO_MIN_KEY = "cis.photos.match_place_auto_min"
PLACE_REVIEW_MIN_KEY = "cis.photos.match_place_review_min"
PLACE_MIN_CHARS_KEY = "cis.photos.match_place_min_chars"
PLACE_MATCH_ON_SYNC_KEY = "cis.photos.place_match_on_sync"
PLACE_KEYS: tuple[str, ...] = (PLACE_AUTO_MIN_KEY, PLACE_REVIEW_MIN_KEY, PLACE_MIN_CHARS_KEY,
                               PLACE_MATCH_ON_SYNC_KEY)   # CIS 551
PUBLIC_HOST_KEY = "cis.photos.public_host"   # CIS 566
WEIGHT_NAMES = ("name", "days", "supplier", "places")
MEMORY_KEYS: tuple[str, ...] = (MAX_FILE_MB_KEY, DECODE_BUDGET_MB_KEY)   # CIS 544
SCALE_KEYS: tuple[str, ...] = (MAX_PARALLEL_SOURCES_KEY, MAX_NEW_PER_RUN_KEY, WALK_MAX_DEPTH_KEY)
KEYS: tuple[str, ...] = (NAME_FALLBACK_KEY, MAX_ROWS_KEY, MIN_COVER_WIDTH_KEY, MIN_BODY_WIDTH_KEY)   # CIS 528


@dataclass(frozen=True)
class ImportPolicy:
    max_rows: int
    min_cover_width: int
    min_body_width: int

    def as_dict(self) -> dict:
        return {"max_rows": self.max_rows, "min_cover_width_px": self.min_cover_width,
                "min_body_width_px": self.min_body_width}


@dataclass(frozen=True)
class ScalePolicy:
    max_new_per_run: int
    walk_max_depth: int

    def as_dict(self) -> dict:
        return {"max_new_per_run": self.max_new_per_run, "walk_max_depth": self.walk_max_depth}


MB = 1024 * 1024


@dataclass(frozen=True)
class MemoryPolicy:
    max_file_bytes: int
    decode_budget_bytes: int

    def as_dict(self) -> dict:
        return {"max_file_mb": self.max_file_bytes // MB, "decode_budget_mb": self.decode_budget_bytes // MB}


async def name_fallback() -> bool:
    """Whether the sync may still match a folder by the tour name (platform scope)."""
    from shared import settings

    return bool(await settings.aget(NAME_FALLBACK_KEY))


async def import_policy() -> ImportPolicy:
    """The values in force for the import sheet (platform scope)."""
    from shared import settings

    return ImportPolicy(
        max_rows=int(await settings.aget(MAX_ROWS_KEY)),
        min_cover_width=int(await settings.aget(MIN_COVER_WIDTH_KEY)),
        min_body_width=int(await settings.aget(MIN_BODY_WIDTH_KEY)),
    )


async def scale_policy() -> ScalePolicy:
    """The per-run download cap and the walk depth in force (platform scope, AA-1413)."""
    from shared import settings

    return ScalePolicy(max_new_per_run=max(1, int(await settings.aget(MAX_NEW_PER_RUN_KEY))),
                       walk_max_depth=max(1, int(await settings.aget(WALK_MAX_DEPTH_KEY))))


async def memory_policy() -> MemoryPolicy:
    """The per-file ceiling and the worker's decode budget in force (platform scope, AA-1413 follow-up, CIS 544)."""
    from shared import settings

    return MemoryPolicy(max_file_bytes=max(1, int(await settings.aget(MAX_FILE_MB_KEY))) * MB,
                        decode_budget_bytes=max(1, int(await settings.aget(DECODE_BUDGET_MB_KEY))) * MB)


def weights_problem(value: Any) -> Optional[str]:
    """Why ``value`` is not a set of match weights (None when it is): exactly the four parts, each 0 to 1, sum 1. The
    Settings page refuses the others (api/services/settings_registry.py shape_problem)."""
    if not isinstance(value, dict) or set(value) != set(WEIGHT_NAMES):
        return "the weights must be exactly: " + ", ".join(WEIGHT_NAMES)
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1 for v in value.values()):
        return "every weight must be a number from 0 to 1"
    total = round(sum(value.values()), 6)
    return None if total == 1 else f"the weights must add up to 1 (they add up to {total:g})"


def _review_at_most(review_min: float, auto_min: float, what: str) -> float:
    """The review limit, at most the automatic one: the two are separate settings, and a higher review limit would leave
    what lies between them without a tour or a place and without a question. Logged."""
    if review_min > auto_min:
        logger.warning("photo_match_review_min_clamped", what=what, review_min=review_min, auto_min=auto_min)
    return min(review_min, auto_min)


async def match_policy() -> MatchPolicy:
    """The thresholds and weights of the folder match in force (platform scope, AA-1414). A stored set of weights that
    breaks the shape is not used: the seeded weights are, and it is logged. A review limit above the automatic one
    counts as the automatic one."""
    from shared import settings

    weights = await settings.aget(MATCH_WEIGHTS_KEY)
    problem = weights_problem(weights)
    if problem:
        logger.warning("photo_match_weights_ignored", problem=problem)
        weights = settings.definition(MATCH_WEIGHTS_KEY).default_value
    auto_min = float(await settings.aget(MATCH_AUTO_MIN_KEY))
    return MatchPolicy(auto_min=auto_min,
                       review_min=_review_at_most(float(await settings.aget(MATCH_REVIEW_MIN_KEY)), auto_min, "folder"),
                       margin_min=float(await settings.aget(MATCH_MARGIN_MIN_KEY)),
                       code_name_min=float(await settings.aget(MATCH_CODE_NAME_MIN_KEY)),
                       w_name=float(weights["name"]), w_days=float(weights["days"]),
                       w_supplier=float(weights["supplier"]), w_places=float(weights["places"]),
                       places_full_share=float(await settings.aget(MATCH_PLACES_FULL_SHARE_KEY)))


async def place_policy() -> PlacePolicy:
    """The thresholds of the country-wide place match in force (platform scope, AA-1414, CIS 551)."""
    from shared import settings

    auto_min = float(await settings.aget(PLACE_AUTO_MIN_KEY))
    return PlacePolicy(auto_min=auto_min,
                       review_min=_review_at_most(float(await settings.aget(PLACE_REVIEW_MIN_KEY)), auto_min, "place"),
                       min_chars=int(await settings.aget(PLACE_MIN_CHARS_KEY)))


async def place_match_on_sync() -> bool:
    """Whether a photo_sync also matches places in the whole country and flags other countries (AA-1414, CIS 551)."""
    from shared import settings

    return bool(await settings.aget(PLACE_MATCH_ON_SYNC_KEY))


async def public_host() -> str:
    """Where the photo URLs handed to the other apps point: ``cis_api`` or ``cdn`` (AA-1480, CIS 566)."""
    from shared import settings

    return str(await settings.aget(PUBLIC_HOST_KEY))


def max_parallel_sources(seeded: int = 2) -> int:
    """photo_sync jobs the worker may run at once (AA-1413). Synchronous: the worker's claim loop reads it on every
    claim from the reader's snapshot; it never raises there (the seeded default when the value cannot be read)."""
    from shared import settings

    try:
        return max(1, int(settings.get(MAX_PARALLEL_SOURCES_KEY)))
    except Exception:  # noqa: BLE001 — a cap read never stops the claim loop (shared/jobs/lanes.py rule)
        return seeded
