"""AA-1243 (S327) — the names of tour ids a page already holds (the chips of the kit TourListPicker).

  GET /admin/tour-options?ids=<uuid>&ids=<uuid>
       {tours: [{id, name, country, duration}]}, ``id`` as asked. An id is a tour id (raw_tours.tour_id: a batch) or a
       catalogue key (raw_tours.source_key: AA content). A tour of any status answers, replaced and trashed ones too, so
       an old id still has a name; of several versions the active one. An unknown id is left out: the page shows the id.
       422: no id, an id that is not a UUID, or more than IDS_MAX of them (the page asks in chunks).

An unlisted GET (content.read), like the search GET /admin/photos/tours the picker itself uses. A separate router
because admin_photos.py is at the code-health line limit.
"""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from api.core.staff_authz import staff_policy

router = APIRouter(prefix="/admin/tour-options", tags=["admin-tours"], dependencies=[Depends(staff_policy)])

# A call through the web ACL holds fewer (a query string of 2,048 bytes is 49 ids), so lib/tourIds.ts asks in chunks of 40.
IDS_MAX = 100   # technical-constant: the most ids of one call
# The catalogue key as the expression of raw_tours.source_key (CIS 258; indexed), like v1_tours.py: the integration
# replay skips the file that stores it.
NAMES_SQL = """
    SELECT DISTINCT ON (w.id) w.id, rt.src_name AS name, rt.country, rt.duration
      FROM unnest($1::text[]) AS w(id)
      JOIN silver_aa_internal.raw_tours rt
        ON rt.tour_id = w.id::uuid OR COALESCE(rt.source_group_id, rt.tour_id)::text = w.id
     ORDER BY w.id, (rt.source_status = 'active' AND rt.deleted_at IS NULL) DESC, rt.source_version DESC, rt.tour_id"""


@router.get("", summary="Names of tours by tour id or catalogue key, any status (picker chips)")
async def tour_options(request: Request, ids: Annotated[list[uuid.UUID], Query(min_length=1, max_length=IDS_MAX)]):
    rows = await request.app.state.pool.fetch(NAMES_SQL, sorted({str(i) for i in ids}))
    return {"tours": [dict(r) for r in rows]}
