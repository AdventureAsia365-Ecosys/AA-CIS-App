"""AA-1316 — response of GET /admin/tours-missing-data (documented in docs/api/openapi.json)."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MissingItemCount(_Model):
    id: str
    label: str
    group: str
    kind: Literal["must", "backlog", "info"]
    drill: Optional[str]
    missing: Optional[int]   # tours of the scope that miss it; null = not known (its source could not be read)
    expected: int            # tours whose gap is accepted (missing + expected = the Data coverage row)
    unknown: int             # tours of the scope it is not known for
    reason: Optional[str]    # why it is not known


class CountryGaps(_Model):
    country: str
    live: int
    with_gap: int
    gaps: int
    missing: dict[str, Optional[int]]


class TourGaps(_Model):
    catalog_key: str
    tour_id: str
    name: Optional[str]
    country: str
    gaps: int
    items: list[str]
    unknown: list[str]


class TourPage(_Model):
    total: int
    page: int
    page_size: int
    rows: list[TourGaps]


class ToursMissingResponse(_Model):
    as_of: str
    stale: bool
    live: int
    with_gap: int
    items: list[MissingItemCount]
    country_names: list[str]
    countries: list[CountryGaps]
    tours: TourPage
