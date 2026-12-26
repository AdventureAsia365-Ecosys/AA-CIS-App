"""AA-884 (S241 GĐ8) — read side of the staff audit trail: list rows and verify the hash chain (CIS 248).

- ``list_audit(pool, filters, cursor, limit)``: newest first, keyset on (created_at, id), staff scope by default
  (actor_type staff/machine or an ``admin:`` actor). ``view='changes'`` (AA-1311, what the Audit log page opens on)
  leaves out the raw request rows of the staff-audit middleware (:data:`REQUEST_ACTIONS`); ``q`` finds a row by who,
  event key, route or object id. Joins ``shared.admin_users`` for a display name / email when the
  actor is ``admin:<uuid>``; never selects password_hash or cognito_*.
- ``verify_chain(pool, from_seq=None)``: recomputes every chained row's ``row_hash`` in Python with EXACTLY the
  canonical text of ``acp_shared.audit_log_chain()`` (migration 248) and checks each ``prev_hash`` against the row
  before it. A missing ``chain_seq`` (a deleted row) or a changed column breaks it. The recompute is independent of
  the trigger function on purpose: replacing the function does not make old rows verify.
- ``verify_chain_cached`` also counts rows WITHOUT a chain_seq. Rows older than the chain boundary (``applied_at`` of
  CIS 248 in ``shared.schema_versions``, else the genesis row's ``created_at``) are ``pre_chain_rows`` (written
  before 248, expected). A row without a chain_seq created AFTER the boundary can only come from an insert that
  skipped the trigger (``session_replication_role = replica`` or a disabled trigger — the bypass the 248 header
  names): it is counted in ``unchained_after_genesis`` (ids sampled) and makes ``ok`` false. Limit: an inserter who
  bypasses the trigger can also backdate ``created_at`` before the boundary; that row then counts as pre-chain.

The canonical text (change it only together with a new migration that changes the trigger, never alone):
  prev_hash | id | chain_seq | tenant_id | actor | actor_type | action | resource_type | resource_id | details::text |
  created_at (UTC, YYYY-MM-DDTHH:MM:SS.ffffffZ) | http_method | route | status      (NULL -> '', sha256 hex, UTF-8)
"""
from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Callable, Optional

import structlog

logger = structlog.get_logger()

MAX_LIMIT = 200
VERIFY_CACHE_KEY = "admin_platform_audit_verify:v1"
VERIFY_CACHE_TTL_S = 60  # technical-constant: cache refresh of a read (Redis TTL)
VERIFY_BATCH = 2000
UNCHAINED_SAMPLE = 10

# One row per staff / machine HTTP call (api/middleware/staff_audit.py), written beside the row of the event itself.
REQUEST_ACTIONS = ("staff.request", "machine.request")

_COLS = """a.id, a.tenant_id, a.actor, a.actor_type::text AS actor_type, a.action, a.resource_type, a.resource_id,
           a.details::text AS details_text, a.created_at, a.http_method, a.route, a.status, a.chain_seq,
           a.prev_hash, a.row_hash"""

_SEARCH_COLS = ("a.actor", "u.display_name", "u.username", "u.email", "a.action", "a.route", "a.resource_id")


def canonical_text(r: Any) -> str:
    created = r["created_at"]
    created_s = created.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ") if created else ""
    parts = [r["prev_hash"] or "", str(r["id"]), str(r["chain_seq"]), r["tenant_id"] or "", r["actor"] or "",
             r["actor_type"] or "", r["action"] or "", r["resource_type"] or "", r["resource_id"] or "",
             r["details_text"] or "", created_s, r["http_method"] or "", r["route"] or "",
             "" if r["status"] is None else str(r["status"])]
    return "|".join(parts)


def row_hash(r: Any) -> str:
    return hashlib.sha256(canonical_text(r).encode("utf-8")).hexdigest()


# ── list ────────────────────────────────────────────────────────────────────────────────────────

def encode_cursor(created_at: datetime, row_id: Any) -> str:
    raw = json.dumps([created_at.isoformat(), str(row_id)])
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        pad = "=" * (-len(cursor) % 4)
        created, row_id = json.loads(base64.urlsafe_b64decode(cursor + pad).decode())
        return datetime.fromisoformat(created), str(row_id)
    except Exception:
        raise ValueError("invalid cursor")


def _like(text: str) -> str:
    """``text`` with the LIKE wildcards escaped."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _row_set(scope: str, view: str, p: Callable[[Any], str]) -> list[str]:
    """The conditions of the two row sets: whose rows (``scope``), and with or without the request rows (``view``)."""
    if scope not in ("staff", "all"):
        raise ValueError("scope must be staff or all")
    if view not in ("changes", "all"):
        raise ValueError("view must be changes or all")
    where = []
    if scope == "staff":
        where.append("(a.actor_type::text IN ('staff', 'machine') OR a.actor LIKE 'admin:%')")
    if view == "changes":
        where.append(f"(a.action IS NULL OR a.action <> ALL({p(list(REQUEST_ACTIONS))}::text[]))")
    return where


def build_list_query(*, scope: str = "staff", view: str = "all", q: Optional[str] = None,
                     actor: Optional[str] = None, action: Optional[str] = None,
                     resource_type: Optional[str] = None, resource_id: Optional[str] = None,
                     route: Optional[str] = None, since: Optional[datetime] = None, until: Optional[datetime] = None,
                     cursor: Optional[str] = None, limit: int = 50) -> tuple[str, list]:
    """The SQL + args for one page. Every filter is a bind parameter; ``action`` is a prefix."""
    where: list[str] = []
    args: list[Any] = []

    def p(value: Any) -> str:
        args.append(value)
        return f"${len(args)}"

    where += _row_set(scope, view, p)
    if q and q.strip():
        term = p(f"%{_like(q.strip())}%")
        where.append("(" + " OR ".join(f"{col} ILIKE {term}" for col in _SEARCH_COLS) + ")")
    prefix = f"{_like(action)}%" if action else None
    for test, value in (("a.actor =", actor), ("a.action LIKE", prefix), ("a.resource_type =", resource_type),
                        ("a.resource_id =", resource_id), ("a.route =", route)):
        if value:
            where.append(f"{test} {p(value)}")
    if since:
        where.append(f"a.created_at >= {p(since)}")
    if until:
        where.append(f"a.created_at < {p(until)}")
    if cursor:
        c_at, c_id = decode_cursor(cursor)
        where.append(f"(a.created_at, a.id) < ({p(c_at)}, {p(c_id)}::uuid)")
    limit = max(1, min(int(limit), MAX_LIMIT))
    sql = f"""
        SELECT {_COLS},
               u.username AS actor_username, u.display_name AS actor_display_name, u.email AS actor_email
          FROM acp_shared.audit_log a
          LEFT JOIN shared.admin_users u
            -- CASE, not AND: Postgres may evaluate the cast before the regex (hash join keys), and older rows
            -- carry actors like 'admin:claude-code-s222' (S243 live 500).
            ON u.id = CASE WHEN a.actor ~ '^admin:[0-9a-fA-F-]{{36}}$' THEN substr(a.actor, 7)::uuid END
         {"WHERE " + " AND ".join(where) if where else ""}
         ORDER BY a.created_at DESC NULLS LAST, a.id DESC
         LIMIT {p(limit + 1)}
    """
    return sql, args


def _out(r: Any) -> dict:
    details: Any = r["details_text"]
    try:
        details = json.loads(details) if details is not None else None
    except ValueError:
        pass
    return {
        "id": str(r["id"]), "created_at": r["created_at"].isoformat() if r["created_at"] else None,
        "tenant_id": r["tenant_id"], "actor": r["actor"], "actor_type": r["actor_type"],
        "actor_name": r["actor_display_name"] or r["actor_username"], "actor_email": r["actor_email"],
        "action": r["action"], "resource_type": r["resource_type"], "resource_id": r["resource_id"],
        "http_method": r["http_method"], "route": r["route"], "status": r["status"], "details": details,
        "chain_seq": r["chain_seq"], "row_hash": r["row_hash"],
    }


async def list_audit(pool: Any, **filters: Any) -> dict:
    limit = max(1, min(int(filters.get("limit") or 50), MAX_LIMIT))
    sql, args = build_list_query(**{**filters, "limit": limit})
    rows = await pool.fetch(sql, *args)
    page = rows[:limit]
    next_cursor = encode_cursor(page[-1]["created_at"], page[-1]["id"]) if len(rows) > limit and page else None
    return {"rows": [_out(r) for r in page], "next_cursor": next_cursor, "limit": limit}


# ── verify ──────────────────────────────────────────────────────────────────────────────────────

_VERIFY_SQL = f"""
    SELECT {_COLS} FROM acp_shared.audit_log a
     WHERE a.chain_seq IS NOT NULL AND a.chain_seq > $1
     ORDER BY a.chain_seq
     LIMIT $2
"""


async def verify_chain(pool: Any, from_seq: Optional[int] = None) -> dict:
    """{checked, ok, first_bad_seq, problem, last_seq, from_seq, pre_chain_rows}. Reads in batches of
    VERIFY_BATCH by chain_seq. ``from_seq`` starts at that row: its own prev_hash is taken as given."""
    checked, last_seq, prev_hash = 0, None, None
    start = (from_seq - 1) if from_seq else 0
    cursor = start
    first = True
    while True:
        rows = await pool.fetch(_VERIFY_SQL, cursor, VERIFY_BATCH)
        if not rows:
            break
        for r in rows:
            seq = r["chain_seq"]
            if first:
                expected_seq = from_seq if from_seq else 1
                if seq != expected_seq:
                    return _verdict(checked, False, seq, f"chain starts at {seq}, expected {expected_seq}",
                                    last_seq, from_seq)
                if from_seq is None and r["prev_hash"] is not None:
                    return _verdict(checked, False, seq, "genesis row has a prev_hash", last_seq, from_seq)
            else:
                if seq != last_seq + 1:
                    return _verdict(checked, False, last_seq + 1, f"rows {last_seq + 1}..{seq - 1} are missing",
                                    last_seq, from_seq)
                if r["prev_hash"] != prev_hash:
                    return _verdict(checked, False, seq, "prev_hash does not match the previous row_hash",
                                    last_seq, from_seq)
            if row_hash(r) != r["row_hash"]:
                return _verdict(checked, False, seq, "row_hash does not match the row's content",
                                last_seq, from_seq)
            checked += 1
            last_seq, prev_hash, first = seq, r["row_hash"], False
        cursor = last_seq
        if len(rows) < VERIFY_BATCH:
            break
    return _verdict(checked, True, None, None, last_seq, from_seq)


def _verdict(checked: int, ok: bool, bad: Optional[int], problem: Optional[str], last_seq: Optional[int],
             from_seq: Optional[int]) -> dict:
    return {"checked": checked, "ok": ok, "first_bad_seq": bad, "problem": problem, "last_seq": last_seq,
            "from_seq": from_seq}


# Rows without chain_seq, split at the chain boundary: 248's applied_at (the moment every later insert is chained),
# else the genesis row's created_at. Strict ">" so a row written in the same transaction as 248 (a test DB that
# applies migrations together) is pre-chain. A NULL created_at (nullable since 030) predates 248: 248's trigger
# fills it.
_UNCHAINED_SQL = f"""
    WITH b AS (
        SELECT coalesce((SELECT max(v.applied_at) FROM shared.schema_versions v WHERE v.version = '248'),
                        (SELECT g.created_at FROM acp_shared.audit_log g WHERE g.chain_seq = 1)) AS boundary
    )
    SELECT b.boundary,
           count(a.id) FILTER (WHERE b.boundary IS NULL OR a.created_at IS NULL
                                  OR a.created_at <= b.boundary) AS pre_chain,
           count(a.id) FILTER (WHERE a.created_at > b.boundary) AS after_boundary,
           (array_agg(a.id::text ORDER BY a.created_at DESC) FILTER (WHERE a.created_at > b.boundary))
               [1:{UNCHAINED_SAMPLE}] AS after_ids
      FROM b
      LEFT JOIN acp_shared.audit_log a ON a.chain_seq IS NULL
     GROUP BY b.boundary
"""


async def unchained_rows(pool: Any) -> dict:
    """{pre_chain_rows, unchained_after_genesis, unchained_after_genesis_ids, chain_boundary}."""
    r = await pool.fetchrow(_UNCHAINED_SQL)
    boundary = r["boundary"] if r else None
    return {"pre_chain_rows": int(r["pre_chain"] or 0) if r else 0,
            "unchained_after_genesis": int(r["after_boundary"] or 0) if r else 0,
            "unchained_after_genesis_ids": list((r["after_ids"] if r else None) or []),
            "chain_boundary": boundary.isoformat() if boundary else None}


async def verify_chain_cached(pool: Any, redis: Any = None, from_seq: Optional[int] = None) -> dict:
    """verify_chain + the unchained-row counts (``unchained_rows``), cached VERIFY_CACHE_TTL_S in Redis (full-chain
    checks only). Any unchained row after the boundary makes ``ok`` false even when the chain itself verifies."""
    key = VERIFY_CACHE_KEY if from_seq is None else None
    if redis is not None and key:
        try:
            cached = await redis.get(key)
            if cached:
                return {**json.loads(cached), "_cached": True}
        except Exception as e:
            logger.warning("platform_audit_verify_cache_read_failed", error=repr(e)[:200])
    result = await verify_chain(pool, from_seq)
    result.update(await unchained_rows(pool))
    if result["unchained_after_genesis"] and result["ok"]:
        result["ok"] = False
        result["problem"] = (f"{result['unchained_after_genesis']} row(s) without chain_seq created after the chain "
                             "boundary: inserted with the chain trigger skipped")
    result["verified_at"] = datetime.now(timezone.utc).isoformat()
    if not result["ok"]:
        logger.warning("platform_audit_chain_broken", first_bad_seq=result["first_bad_seq"],
                       problem=result["problem"], unchained_after_genesis=result["unchained_after_genesis"])
    if redis is not None and key:
        try:
            await redis.set(key, json.dumps(result, default=str), ex=VERIFY_CACHE_TTL_S)
        except Exception as e:
            logger.warning("platform_audit_verify_cache_write_failed", error=repr(e)[:200])
    return {**result, "_cached": False}
