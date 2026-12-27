"""The Place cards list filter (AA-772 page, AA-1039 R6: AA Catalogue › Place cards) and its My work tile (AA-1156).

One filter text for GET /admin/content-quality/place-cards (api/routers/admin_content_quality.py list_place_cards) and
the My work tile, so the tile counts exactly the cards the page lists for the same ``status`` (the page reads
``?status=`` from its URL). acp_shared.place_card.status: auto_checked (drafted and checked by the models, not yet
reviewed by a person), verified, rejected.
"""
from __future__ import annotations

from typing import Any, Optional

TO_REVIEW = "auto_checked"


def list_filter(status: Optional[str] = None, q: Optional[str] = None) -> tuple[str, list]:
    """The WHERE text (alias ``pc``) and its parameters ($1.. in order) for an optional status and search text."""
    where, params = ["true"], []
    if status:
        params.append(status)
        where.append(f"pc.status = ${len(params)}")
    if q:
        params.append(f"%{q}%")
        where.append(f"(pc.display_name ILIKE ${len(params)} OR pc.locality ILIKE ${len(params)} "
                     f"OR pc.country ILIKE ${len(params)})")
    return " AND ".join(where), params


async def summary(conn: Any, *, status: Optional[str] = TO_REVIEW) -> dict:
    """How many cards the list shows for ``status`` and when the oldest of them was created."""
    where, params = list_filter(status)
    row = await conn.fetchrow(
        f"SELECT count(*) AS n, min(pc.created_at) AS oldest FROM acp_shared.place_card pc WHERE {where}", *params)
    return {"count": int(row["n"] or 0), "oldest_at": row["oldest"]}


async def page(conn: Any, status: Optional[str], q: Optional[str], limit: int, offset: int) -> tuple[int, list]:
    """The list page of GET /place-cards: the total for the filter and one page of cards with their atom count."""
    w, params = list_filter(status, q)
    total = await conn.fetchval(f"SELECT count(*) FROM acp_shared.place_card pc WHERE {w}", *params)
    rows = await conn.fetch(
        f"""
        SELECT pc.card_id, pc.display_name, pc.locality, pc.region, pc.country, pc.naming_note, pc.facts,
               pc.status, pc.cost_usd, pc.verified_by, pc.verified_at, pc.created_at,
               (SELECT count(*) FROM acp_shared.atom_place_card a WHERE a.card_id = pc.card_id) AS atoms
        FROM acp_shared.place_card pc
        WHERE {w}
        ORDER BY pc.created_at DESC, pc.card_id
        LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
        """, *params, limit, offset)
    return total, rows


async def duplicate_inputs(conn: Any) -> tuple[list, list]:
    """Every card (with its atom count) and every alias, the inputs of place_cards.duplicate_clusters."""
    cards = await conn.fetch(
        """
        SELECT pc.card_id, pc.display_name, pc.locality, pc.region, pc.country, pc.status, pc.facts,
               pc.cost_usd, pc.created_at,
               (SELECT count(*) FROM acp_shared.atom_place_card a WHERE a.card_id = pc.card_id) AS atoms
        FROM acp_shared.place_card pc
        ORDER BY pc.country, pc.display_name, pc.created_at
        """)
    aliases = await conn.fetch("SELECT alias_norm, country_norm, card_id FROM acp_shared.place_card_alias")
    return cards, aliases
