"""AA-1367 (S308) — the policy values of the photo sync and the photo import sheet, read from the platform settings
registry (CIS 528, Platform › Settings; tech lead S279: a threshold or limit is a setting, never a code literal or an
env var alone).

    cis.content.photo_sync.name_fallback         a folder that starts with no known tour SKU may still match a tour by
                                                 its name (the rule before D7, kept while the folders are renamed)
    cis.content.photo_import.max_rows            the most photo rows one import sheet may hold
    cis.content.photo_import.min_cover_width_px  the narrowest country / tour cover (original width, pixels)
    cis.content.photo_import.min_body_width_px   the narrowest in-article photo (original width, pixels)

:func:`sync_policy` and :func:`import_policy` read them (the reader's cache; the compiled defaults when the database
cannot be read).
"""
from __future__ import annotations

from dataclasses import dataclass

NAME_FALLBACK_KEY = "cis.content.photo_sync.name_fallback"
MAX_ROWS_KEY = "cis.content.photo_import.max_rows"
MIN_COVER_WIDTH_KEY = "cis.content.photo_import.min_cover_width_px"
MIN_BODY_WIDTH_KEY = "cis.content.photo_import.min_body_width_px"
KEYS: tuple[str, ...] = (NAME_FALLBACK_KEY, MAX_ROWS_KEY, MIN_COVER_WIDTH_KEY, MIN_BODY_WIDTH_KEY)


@dataclass(frozen=True)
class ImportPolicy:
    max_rows: int
    min_cover_width: int
    min_body_width: int

    def as_dict(self) -> dict:
        return {"max_rows": self.max_rows, "min_cover_width_px": self.min_cover_width,
                "min_body_width_px": self.min_body_width}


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
