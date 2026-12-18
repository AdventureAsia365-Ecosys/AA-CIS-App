"""AA-1428 — the answers of /admin/tour-sync (api/routers/admin_tour_sync.py)."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class TourSyncRun(BaseModel):
    run_id: str
    trigger: str
    job_id: Optional[str] = None
    requested_by: Optional[str] = None
    started_at: datetime
    finished_at: datetime
    status: str                # passed | failed | not_ready
    queue_open: int
    failing: int


class TourSyncExample(BaseModel):
    id: str
    name: Optional[str] = None  # a tour's title


class TourSyncRepair(BaseModel):
    kind: str                  # route | job | script | person
    how: str
    en: str
    vi: str


class TourSyncCheck(BaseModel):
    id: str
    dataset: str
    severity: str              # must_be_zero | information
    en: str
    vi: str
    state: str                 # ok | differs | skipped | error | not_run
    n: Optional[int] = None
    older: Optional[int] = None  # the same difference on tours with an older text (information)
    example_kind: str
    examples: list[TourSyncExample]
    repair: TourSyncRepair


class WaveClosedWithReason(BaseModel):
    name: str
    closed_at: datetime
    reason: str
    failing: int


class TourSyncAnswer(BaseModel):
    run: Optional[TourSyncRun] = None
    active_job_id: Optional[str] = None
    checks: list[TourSyncCheck]
    closed_with_reason: list[WaveClosedWithReason] = []   # the last waves closed without a passing run


class TourSyncQueued(BaseModel):
    job_id: str
    created: bool
