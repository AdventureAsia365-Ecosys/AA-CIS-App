"""AA-1189 D2: the per-agency assortment, read from AA-Booking (contract booking.assortment.v1).

Which AA tours one agency sees and sells is AA-Booking's data (it owns the agency's commercial terms; root ADR 0019
b15 as amended S299). Booking publishes the rules in force of every restricted agency in the contract view
``booking.v_tenant_assortment_v1`` (bk-079, SELECT to ``cis_app``); CIS reads it as ``cis_app`` (the tenant pool
``aa_app_user`` holds nothing on schema booking) and the Content studio applies it:

- the pool (``GET /v1/tours/pool``, rows, total and country list: :func:`narrow`, :func:`with_offered`) and "In my
  catalog" (``GET /v1/marketplace``) leave a tour out;
- new work on such a tour is refused with 409 ``tour_not_offered``
  (:class:`shared.tour_liveness.TourNotOfferedError`, the same path as a tour AA no longer serves): adding it
  (``POST /v1/tours/pool/{id}/rewrite``, :func:`refuse_unless_offered`), retrying a rewrite, choosing a goal (T8),
  writing (T9), publishing a new post and putting a page back online (``shared.tour_liveness.ensure_served`` with
  ``tenant_id`` / ``offer``).

**Rule** (the contract's, the same as Booking's ``app.b2b.assortment``): a tour rule (by catalog key) beats a country
rule (by ISO-2), a country rule beats the mode (``all``: every tour not denied; ``allow_list``: only allowed countries
and tours). A tour without a known country is not offered while any country is denied (fail closed). A tenant with no
row sees every tour. The tour key is the catalog key ``COALESCE(raw_tours.source_group_id, raw_tours.tour_id)::text``
(= Booking ``trip_plans.source_id``), the country ``raw_tours.country_iso2`` (CIS 279).

**Failure**: the view missing (42P01) or not granted (42501) = no restriction, so CIS can ship before bk-079. Once
Booking registered ``bk-079`` (``shared.schema_versions``) that is a fault: the log event
``aa1189_assortment_view_unavailable`` raises the ops check ``booking_assortment_unavailable`` (admin bell + alert
e-mail, ``shared/ops_checks.py``); before it, ``aa1189_assortment_view_not_deployed`` (info, no alert). Any other read
error is raised (an entitlement read never fails open silently).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

import asyncpg
import structlog

logger = structlog.get_logger()

MODE_ALL = "all"
MODE_ALLOW_LIST = "allow_list"
TOUR_NOT_OFFERED = "tour_not_offered"  # the 409 code of new work on a tour outside the assortment
BOOKING_KEY = "bk-079"  # the Booking migration that creates the view (after it, a missing view is a fault)
UNAVAILABLE_EVENT = "aa1189_assortment_view_unavailable"  # an ops check (shared/ops_checks.py EVENT_CHECKS)

VIEW_SQL = """
    SELECT mode, scope, country_code, source_id, effect
      FROM booking.v_tenant_assortment_v1
     WHERE tenant_id = $1::uuid
"""
REQUIRED_SQL = "SELECT EXISTS (SELECT 1 FROM shared.schema_versions WHERE version = $1)"


@dataclass(frozen=True)
class Assortment:
    """The rules in force of one tenant. ``countries`` / ``tours``: ``{iso2 | catalog key: 'allow' | 'deny'}``."""

    mode: str = MODE_ALL
    countries: Mapping[str, str] = field(default_factory=dict)
    tours: Mapping[str, str] = field(default_factory=dict)

    @property
    def restricted(self) -> bool:
        return self.mode != MODE_ALL or bool(self.countries) or bool(self.tours)

    def offers(self, source_key: Optional[str], country_iso2: Optional[str]) -> bool:
        tour = self.tours.get(source_key) if source_key else None
        if tour is not None:
            return tour == "allow"
        if not country_iso2 and "deny" in self.countries.values():
            return False  # a country deny cannot be checked on a tour without a known country (fail closed)
        place = self.countries.get(country_iso2.strip().upper()) if country_iso2 else None
        if place is not None:
            return place == "allow"
        return self.mode == MODE_ALL

    def sql_condition(self, params: list, key_expr: str, iso2_expr: str) -> str:
        """A WHERE fragment with the same rule, appending its parameters to ``params`` (positional ``$n``).
        ``key_expr`` / ``iso2_expr`` are fixed SQL expressions chosen by the caller (never user input)."""
        if not self.restricted:
            return "TRUE"

        def add(value: Any) -> str:
            params.append(value)
            return f"${len(params)}"

        allow_t = add(sorted(k for k, v in self.tours.items() if v == "allow"))
        deny_t = add(sorted(k for k, v in self.tours.items() if v == "deny"))
        allow_c = add(sorted(k for k, v in self.countries.items() if v == "allow"))
        deny_c = add(sorted(k for k, v in self.countries.items() if v == "deny"))
        default = "TRUE" if self.mode == MODE_ALL else "FALSE"
        return (
            f"(CASE WHEN ({key_expr}) = ANY({deny_t}::text[]) THEN FALSE"
            f" WHEN ({key_expr}) = ANY({allow_t}::text[]) THEN TRUE"
            f" WHEN ({iso2_expr}) IS NULL AND cardinality({deny_c}::text[]) > 0 THEN FALSE"
            f" WHEN upper(({iso2_expr})::text) = ANY({deny_c}::text[]) THEN FALSE"
            f" WHEN upper(({iso2_expr})::text) = ANY({allow_c}::text[]) THEN TRUE"
            f" ELSE {default} END)"
        )


OPEN = Assortment()


def from_rows(rows: Iterable[Mapping[str, Any]]) -> Assortment:
    mode, countries, tours = MODE_ALL, {}, {}
    for r in rows:
        mode = r["mode"] or MODE_ALL
        if r["scope"] == "country" and r["country_code"]:
            countries[str(r["country_code"]).strip().upper()] = r["effect"]
        elif r["scope"] == "trip_plan" and r["source_id"]:
            tours[str(r["source_id"])] = r["effect"]
    return Assortment(mode=mode, countries=countries, tours=tours)


async def _unavailable(conn, exc: Exception) -> None:
    """The view cannot be read: a fault (ops check) once Booking registered bk-079, else not deployed yet."""
    try:
        async with conn.transaction():
            required = bool(await conn.fetchval(REQUIRED_SQL, BOOKING_KEY))
    except asyncpg.PostgresError:
        required = True  # cannot tell: alert rather than stay silent
    if required:
        logger.error(UNAVAILABLE_EVENT, error=type(exc).__name__, required=BOOKING_KEY)
    else:
        logger.info("aa1189_assortment_view_not_deployed", error=type(exc).__name__)


async def load_on(conn, tenant_id) -> Assortment:
    """The tenant's assortment read on ``conn`` (a ``cis_app`` connection; a savepoint, so a failed read leaves the
    caller's transaction usable). A tenant id that is not a UUID reads nothing (the route refuses it itself)."""
    try:
        uuid.UUID(str(tenant_id))
    except ValueError:
        return OPEN
    try:
        async with conn.transaction():
            rows = await conn.fetch(VIEW_SQL, str(tenant_id))
    except (asyncpg.UndefinedTableError, asyncpg.InsufficientPrivilegeError) as exc:
        await _unavailable(conn, exc)
        return OPEN
    return from_rows(rows)


async def load(pool, tenant_id) -> Assortment:
    """The tenant's assortment from Booking's contract view on the MAIN pool."""
    try:
        uuid.UUID(str(tenant_id))
    except ValueError:
        return OPEN
    async with pool.acquire() as conn:
        return await load_on(conn, tenant_id)


# The catalog key and country of a master tour (published_tours.id or tour_id), for the new-work checks.
TOUR_KEY_SQL = """
    SELECT (COALESCE(rt.source_group_id, rt.tour_id))::text AS source_key, rt.country_iso2::text AS country_iso2
      FROM gold_aa_internal.published_tours pt
      LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
     WHERE pt.id = $1::uuid OR pt.tour_id = $1::uuid
     LIMIT 1
"""


async def offers_tour_on(conn, offer: Assortment, tour_ref) -> bool:
    """Whether ``offer`` lets the tenant work on the master tour ``tour_ref`` (a published_tours.id or a tour_id), read
    on ``conn`` (main or tenant pool: both read the AA master rows). An unknown tour is left to the route's 404."""
    if not offer.restricted or not tour_ref:
        return True
    row = await conn.fetchrow(TOUR_KEY_SQL, str(tour_ref))
    return row is None or offer.offers(row["source_key"], row["country_iso2"])


async def offers_tour(pool, offer: Assortment, tour_ref) -> bool:
    if not offer.restricted:
        return True
    async with pool.acquire() as conn:
        return await offers_tour_on(conn, offer, tour_ref)


# ── The Content studio routes (api/routers/v1_tours.py) ─────────────────────────────────────────────────────────

POOL_KEY_SQL = "(COALESCE(rt.source_group_id, rt.tour_id))::text"  # the pool row's catalog key (alias rt = raw_tours)
POOL_ISO2_SQL = "rt.country_iso2"


async def narrow(pool, tenant_id, conditions: list, params: list) -> Assortment:
    """``GET /v1/tours/pool``: load the tenant's assortment (MAIN, before the tenant block) and, when it restricts, add
    its SQL condition to ``conditions`` (parameters appended to ``params``). Returns the assortment for the country
    list (:func:`with_offered`)."""
    offer = await load(pool, tenant_id)
    if offer.restricted:
        conditions.append(offer.sql_condition(params, POOL_KEY_SQL, POOL_ISO2_SQL))
    return offer


def with_offered(sql_template: str, offer: Assortment) -> tuple:
    """``(sql, *params)`` of a query whose ``{offered}`` placeholder takes the assortment condition (``TRUE`` when it
    does not restrict), for ``conn.fetch(*with_offered(...))``."""
    params: list = []
    return (sql_template.format(offered=offer.sql_condition(params, POOL_KEY_SQL, POOL_ISO2_SQL)), *params)


async def refuse_unless_offered(pool, tenant_id, tour_ref) -> None:
    """``POST /v1/tours/pool/{id}/rewrite``: 409 ``tour_not_offered`` (``shared.tour_liveness.TourNotOfferedError``,
    answered by the app's handler) when the tenant's assortment does not offer the master tour; checked before the
    tour row is read and before any quota is charged."""
    from shared.tour_liveness import not_offered  # local: tour_liveness imports this module lazily too

    if not await offers_tour(pool, await load(pool, tenant_id), tour_ref):
        raise not_offered("add this tour")
