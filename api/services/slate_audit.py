"""AA-1309 — the admin view of a tenant's slate (acp_shared.subject), read one page at a time.

GET /admin/dashboard/slate used to answer every proposal of the tenant in one response (two thousand rows, more than a
megabyte). Here the filters, the order and the page are the database's, the state counts come from an aggregate query
over the same filters, and the tour names are aggregated for the rows of the page only.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from fastapi import HTTPException

from api.services.tenant_qa_filters import Where

# What a list row shows of its seed; the rest repeats the row's own topic or belongs to one opened proposal.
_SEED_BRIEF = ("place", "country", "mismatch")
STATES = ("proposed", "picked", "used", "cut")
KINDS = {"segment": "s.segment_id IS NOT NULL", "route": "s.route_id IS NOT NULL"}
_TOPIC = "COALESCE(r.hub_name, concat_ws(' ', asg.canonical_place, asg.canonical_action))"
_SORTS = {"channel": "s.channel", "state": "s.state", "score": "s.score", "topic": _TOPIC, "created": "s.created_at"}
_DEFAULT_ORDER = "s.channel, s.score ASC NULLS LAST, s.created_at DESC, s.subject_id"
_INTERNAL = ("route_tour_name", "route_segment_count", "segment_tour_names", "route_tour_id",
             "route_first_segment_id", "route_first_place", "route_country")

_FROM = """
            FROM acp_shared.subject s
            LEFT JOIN acp_contract.atom_segment asg ON asg.segment_id = s.segment_id
            LEFT JOIN acp_contract.route r ON r.route_id = s.route_id
            LEFT JOIN silver_aa_internal.raw_tours rt_route ON rt_route.tour_id = r.tour_id
"""
# A Segment is usually built from the atoms of several tours, a Route is one tour's days.
_SEGMENT_TOURS = """
                FROM acp_contract.atom_segment_member asm2
                JOIN acp_contract.tour_atoms ta2 ON ta2.atom_id = asm2.atom_id
                LEFT JOIN silver_aa_internal.raw_tours rt2 ON rt2.tour_id = ta2.tour_id
                WHERE asm2.segment_id = {segment} AND NOT ta2.deleted AND NOT ta2.is_empty_marker
"""


def parse_states(state: Optional[str]) -> list[str]:
    """``picked,used`` as a list (no value = every state); 422 for an unknown one."""
    states = [s.strip() for s in (state or "").split(",") if s.strip()]
    unknown = sorted(set(states) - set(STATES))
    if unknown:
        raise HTTPException(status_code=422, detail=f"state must be one or more of {', '.join(STATES)}")
    return states


def filters(tenant_id: str, channel: Optional[str] = None, kind: Optional[str] = None, q: Optional[str] = None,
            subject_id: Optional[str] = None) -> Where:
    """Every filter but the state, so the counts per state answer for the same rows the list pages through."""
    w = Where().eq("s.tenant_id", tenant_id, "::uuid").eq("s.channel", channel).eq("s.subject_id", subject_id, "::uuid")
    if kind:
        if kind not in KINDS:
            raise HTTPException(status_code=422, detail=f"kind must be one of {', '.join(KINDS)}")
        w.conditions.append(KINDS[kind])
    if q and q.strip():
        n = w.bind(f"%{q.strip()}%")
        w.conditions.append(
            f"({_TOPIC} ILIKE {n} OR rt_route.src_name ILIKE {n} OR EXISTS (SELECT 1"
            f"{_SEGMENT_TOURS.format(segment='s.segment_id')} AND rt2.src_name ILIKE {n}))")
    return w


async def count_by_state(conn, w: Where) -> dict[str, int]:
    rows = await conn.fetch(f"SELECT s.state, count(*) AS n {_FROM} WHERE {w.sql} GROUP BY s.state", *w.params)
    return {**dict.fromkeys(STATES, 0), **{r["state"]: int(r["n"]) for r in rows}}


def order_by(sort: Optional[str], sort_dir: Optional[str]) -> str:
    column = _SORTS.get(sort or "")
    if column is None:
        return _DEFAULT_ORDER
    return f"{column} {'DESC' if sort_dir == 'desc' else 'ASC'} NULLS LAST, s.created_at DESC, s.subject_id"


async def fetch_page(conn, w: Where, states: Iterable[str], order: str, limit: Optional[int], offset: int) -> list:
    """One page in ``order`` (``limit`` None = every match: only the seed filter, which the database can not do)."""
    page = Where(*w.conditions)
    page.params = list(w.params)
    if states:
        page.conditions.append(f"s.state = ANY({page.bind(list(states))}::text[])")
    window = f"LIMIT {page.bind(limit)} OFFSET {page.bind(offset)}" if limit is not None else ""
    names = f"SELECT array_agg(DISTINCT rt2.src_name) AS tour_names{_SEGMENT_TOURS.format(segment='p.segment_id')}"
    return await conn.fetch(
        f"""
            WITH p AS (
                SELECT s.*, asg.canonical_place, asg.canonical_action, r.hub_name, r.tour_id AS route_tour_id,
                       r.ordered_segment_ids, rt_route.src_name AS route_tour_name, rt_route.country AS route_country,
                       row_number() OVER (ORDER BY {order}) AS position
                {_FROM}
                WHERE {page.sql}
                ORDER BY {order}
                {window}
            )
            SELECT p.subject_id, p.tenant_id, t.name AS tenant_name, p.channel, p.state, p.score, p.segment_id,
                   p.route_id, p.cleared_bar_reason, p.created_at, p.canonical_place, p.canonical_action, p.hub_name,
                   p.route_tour_name,
                   CASE WHEN p.ordered_segment_ids IS NOT NULL
                        THEN jsonb_array_length(p.ordered_segment_ids) END AS route_segment_count,
                   seg_tours.tour_names AS segment_tour_names,
                   -- AA-863 — what the Route anchor (seed) rule reads: the Route's tour, its first Segment and that
                   -- Segment's place; and the tour's country.
                   p.route_tour_id::text AS route_tour_id, p.ordered_segment_ids->>0 AS route_first_segment_id,
                   asg_first.canonical_place AS route_first_place, p.route_country
            FROM p
            LEFT JOIN shared.tenants t ON t.tenant_id = p.tenant_id
            LEFT JOIN acp_contract.atom_segment asg_first ON asg_first.segment_id = p.ordered_segment_ids->>0
            LEFT JOIN LATERAL ({names}) seg_tours ON p.segment_id IS NOT NULL
            ORDER BY p.position
        """, *page.params)


def live(row: Any, moved: dict[str, tuple]) -> dict:
    """The row with the live id and label of a Segment that was merged into another (AA-857)."""
    out = dict(row)
    if out["segment_id"] in moved:
        out["segment_id"], out["canonical_place"], out["canonical_action"] = moved[out["segment_id"]]
    return out


def compact(row: dict, seed: Optional[dict], *, full: bool) -> dict:
    """The answer's row: the first tour by name with the number of tours; ``full`` (one proposal asked for by id) adds
    every tour name, the reason it cleared the bar and the whole seed (seed_audit)."""
    out = {k: v for k, v in row.items() if k not in _INTERNAL}
    if row["route_id"]:
        names, out["segment_count"] = [row["route_tour_name"]], row["route_segment_count"]
    else:
        names, out["segment_count"] = row["segment_tour_names"] or [], None
    names = [n for n in names if n]
    out["tour_name"], out["tour_count"] = (names[0] if names else ""), len(names)
    if full:
        out["tour_names"] = names
    else:
        out.pop("cleared_bar_reason", None)
    out["seed"] = seed if full or seed is None else {k: seed.get(k) for k in _SEED_BRIEF}
    return out
