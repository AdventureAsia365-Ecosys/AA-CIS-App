import json
import asyncpg
import structlog

logger = structlog.get_logger()


def raw_data_json(value) -> str | None:
    """AA-1415 (CIS 545): raw_tours.raw_data as JSON text of an object (the parser's dict, or the JSON text a staged
    payload carries); None for anything else."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if isinstance(value, dict):
        return json.dumps(value, default=str)
    return None


def list_json(value) -> str:
    """AA-1493: a list field of raw_tours (src_highlights, links, activities) as the JSON text of a list, the one shape
    every insert stores: a sheet's cell text is a list of one, a JSON list (parsed or as text) stays, empty is []."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                if isinstance(json.loads(text), list):
                    return text
            except ValueError:
                pass                        # a cell that only starts with a bracket is plain text
        value = [value] if text else []
    elif value and not isinstance(value, (list, tuple)):
        value = [value]
    return json.dumps(list(value or []), default=str)


def _row_number(value) -> int | None:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n >= 1 else None


def stored_tab(value) -> str | None:
    """A tab name as ``raw_tours.source_tab`` keeps it: no space around it, 1..100 characters."""
    return (value.strip()[:100] or None) if isinstance(value, str) else None


def source_columns(data: dict) -> tuple:
    """(raw_data, source_tab, source_row_from, source_row_to) of a parsed tour, shaped for the CIS 545 checks: a tab
    name of 1..100 characters, a row range only when both ends are known and in order."""
    tab = stored_tab(data.get("source_tab"))
    lo, hi = _row_number(data.get("source_row_from")), _row_number(data.get("source_row_to"))
    if lo is None or hi is None or hi < lo:
        lo = hi = None
    return raw_data_json(data.get("raw_data")), tab, lo, hi


class RawTourRepository:
    """
    Repository for silver_{tenant}.raw_tours table.
    Sets app.tenant_id session var before every query — enforces RLS.
    PRD v4: Multi-tenant isolation via PostgreSQL Row Level Security.
    """

    def __init__(self, conn: asyncpg.Connection, tenant_id: str = "00000000-0000-0000-0000-000000000001"):
        self.conn = conn
        self.tenant_id = tenant_id
        # Schema is fixed to silver_aa_internal for internal platform (S0-S6)
        # B2B multi-schema (silver_{tenant_id}) comes in S7
        self.schema = "silver_aa_internal"

    async def _set_tenant_context(self):
        """Set RLS context — must be called in every public method."""
        await self.conn.execute(
            "SELECT set_config('app.tenant_id', $1, true)",
            self.tenant_id
        )

    async def insert(self, data: dict) -> str:
        await self._set_tenant_context()
        row = await self.conn.fetchrow(f"""
            INSERT INTO {self.schema}.raw_tours (
                tenant_id, batch_id, source_id,
                tour_id_external, sku, provider,
                src_name, src_subtitle, src_summary, src_description,
                src_highlights, src_itineraries,
                country, duration, group_size, period,
                price_raw, inclusions, exclusions, links,
                activities, feature, best_time_to_go,
                pipeline_status,
                source_group_id, source_version, source_status,
                country_raw_unresolved,
                raw_data, source_tab, source_row_from, source_row_to
            ) VALUES (
                $1, $2, $3, $4, $5, $6, $7, $8, $9, $10,
                $11, $12, $13, $14, $15, $16, $17, $18, $19, $20,
                $21, $22, $23, $24,
                $25, $26, $27,
                $28,
                $29::jsonb, $30, $31, $32
            )
            RETURNING tour_id::text
        """,
            self.tenant_id,
            data.get("batch_id"),
            data.get("source_id"),
            data.get("tour_id_external"),
            data.get("sku"),
            data.get("provider"),
            data["src_name"],
            data.get("src_subtitle"),
            data.get("src_summary"),
            data.get("src_description"),
            list_json(data.get("src_highlights")),
            data.get("src_itineraries"),
            data.get("country"),
            data.get("duration"),
            data.get("group_size"),
            data.get("period"),
            data.get("price_raw"),
            data.get("inclusions"),
            data.get("exclusions"),
            list_json(data.get("links")),
            list_json(data.get("activities")),
            data.get("feature"),
            data.get("best_time_to_go"),
            data.get("pipeline_status", "ingested"),
            data.get("source_group_id"),
            data.get("source_version", 1),
            data.get("source_status", "active"),
            data.get("country_raw_unresolved"),
            *source_columns(data),
        )
        return row["tour_id"]

    async def update_status(self, tour_id: str, status: str):
        await self._set_tenant_context()
        await self.conn.execute(f"""
            UPDATE {self.schema}.raw_tours
            SET pipeline_status = $2
            WHERE tour_id = $1::uuid
              AND tenant_id = $3
        """, tour_id, status, self.tenant_id)

    async def get_by_id(self, id: str) -> dict | None:
        await self._set_tenant_context()
        row = await self.conn.fetchrow(
            f"""SELECT * FROM {self.schema}.raw_tours
                WHERE tour_id = $1::uuid AND tenant_id = $2""",
            id, self.tenant_id
        )
        return dict(row) if row else None

    async def get_by_source(self, source_id: str) -> list:
        await self._set_tenant_context()
        rows = await self.conn.fetch(
            f"""SELECT * FROM {self.schema}.raw_tours
                WHERE source_id = $1::uuid AND tenant_id = $2
                ORDER BY ingest_at""",
            source_id, self.tenant_id
        )
        return [dict(r) for r in rows]

    async def list(self, limit: int = 50, offset: int = 0) -> list:
        await self._set_tenant_context()
        rows = await self.conn.fetch(
            f"""SELECT * FROM {self.schema}.raw_tours
                WHERE tenant_id = $1
                ORDER BY ingest_at DESC
                LIMIT $2 OFFSET $3""",
            self.tenant_id, limit, offset
        )
        return [dict(r) for r in rows]

    async def count_by_status(self, status: str) -> int:
        await self._set_tenant_context()
        row = await self.conn.fetchrow(
            f"""SELECT COUNT(*) as cnt FROM {self.schema}.raw_tours
                WHERE tenant_id = $1 AND pipeline_status = $2""",
            self.tenant_id, status
        )
        return row["cnt"]

    async def insert_batch(self, records: list) -> tuple:
        """Insert nhiều tours cùng lúc. Trước đây một record lỗi (VD: giá trị vượt độ dài cột)
        làm insert_batch raise và bỏ luôn mọi record CÒN LẠI trong batch mà không ghi lại lý do
        (AA-343 P1.3 — 14/30 row biến mất, error_message=NULL). Giờ mỗi record cô lập: lỗi của
        một record không chặn các record sau nó, và lý do lỗi được giữ lại để insert_details ghi
        vào pipeline_runs.ingest_details thay vì mất im lặng.

        AA-1488: each insert is its own transaction (a savepoint inside the caller's), so a refused record does not
        abort the caller's transaction; a written record carries its new ``tour_id``.

        Return (ids, failures) — failures: [{"identifier": tour_id_external hoặc src_name, "reason": str,
        "record": the refused record}].
        """
        ids: list = []
        failures: list[dict] = []
        for record in records:
            try:
                async with self.conn.transaction():
                    tour_id = await self.insert(record)
                record["tour_id"] = tour_id
                ids.append(tour_id)
            except Exception as e:
                identifier = record.get("tour_id_external") or record.get("src_name") or "unknown"
                logger.warning("raw_tour_insert_failed", identifier=identifier, error=str(e))
                failures.append({"identifier": identifier, "reason": str(e), "record": record})
        return ids, failures
