"""AA-1367 (S308) — the policy values of the photo sync and the photo import sheet, read from the platform settings
registry (CIS 528, Platform › Settings; tech lead S279: a threshold or limit is a setting, never a code literal or an
env var alone).

    cis.content.photo_sync.name_fallback         a folder that starts with no known tour SKU may still match a tour by
                                                 its name (the rule before D7, kept while the folders are renamed)
    cis.content.photo_import.max_rows            the most photo rows one import sheet may hold
    cis.content.photo_import.min_cover_width_px  the narrowest country / tour cover (original width, pixels)
    cis.content.photo_import.min_body_width_px   the narrowest in-article photo (original width, pixels)

AA-1413 (CIS 541), the scale values of the source-by-source sync:

    cis.photos.sync_max_parallel_sources         photo_sync jobs (one per Drive source) the worker runs at once
    cis.photos.sync_max_new_per_run              new files one source run downloads; the rest waits for the next run
    cis.photos.sync_walk_max_depth               folder levels a walk descends below a source (deeper = counted)

:func:`name_fallback`, :func:`import_policy`, :func:`scale_policy` and :func:`max_parallel_sources` read them (the
reader's cache; the compiled defaults when the database cannot be read).
"""
from __future__ import annotations

from dataclasses import dataclass

NAME_FALLBACK_KEY = "cis.content.photo_sync.name_fallback"
MAX_ROWS_KEY = "cis.content.photo_import.max_rows"
MIN_COVER_WIDTH_KEY = "cis.content.photo_import.min_cover_width_px"
MIN_BODY_WIDTH_KEY = "cis.content.photo_import.min_body_width_px"
MAX_PARALLEL_SOURCES_KEY = "cis.photos.sync_max_parallel_sources"
MAX_NEW_PER_RUN_KEY = "cis.photos.sync_max_new_per_run"
WALK_MAX_DEPTH_KEY = "cis.photos.sync_walk_max_depth"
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


def max_parallel_sources(seeded: int = 2) -> int:
    """photo_sync jobs the worker may run at once (AA-1413). Synchronous: the worker's claim loop reads it on every
    claim from the reader's snapshot; it never raises there (the seeded default when the value cannot be read)."""
    from shared import settings

    try:
        return max(1, int(settings.get(MAX_PARALLEL_SOURCES_KEY)))
    except Exception:  # noqa: BLE001 — a cap read never stops the claim loop (shared/jobs/lanes.py rule)
        return seeded
