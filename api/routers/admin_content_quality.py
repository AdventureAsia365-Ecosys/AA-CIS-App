"""AA-769 — /admin/content-quality: the admin home for every quality signal the tenant no longer
sees (AA-770: tenant always receives T2/T9 content; gate results, held reasons, flagged
sentences, writer inputs and per-gate stats live here, for AA admins to improve the system).

Cross-tenant by design: admin pool (aa_cis_admin, BYPASSRLS), X-Admin-Secret checked on every
route like the other /admin routers. Read-only except the place-card verdict, the place-card
merge (both audited in acp_shared.audit_log), the place-card build job, and (S234) the sentence
actions on one piece:
  POST /pieces/{id}/sentences/suggest — one cheap LLM call (stage t9_repair) proposing a rewrite of
                                         one flagged sentence; writes nothing to the piece.
  POST /pieces/{id}/sentences/apply   — deterministic: cut the sentence or put the (checked)
                                         replacement in its place, audit-logged with before/after.
  POST /requests/{id}/regenerate-angles — clone the request (same goal, atom, subject, route) and
                                         enqueue t8_angles for the clone; the old request and its
                                         pieces' angles stay as they were. Audit-logged.
  PATCH /pieces/{id}/signals/{sid}    — AA-916 WM-07: "use as example" / "never" (exemplar_pref) on an admin
  PATCH /tour-versions/{id}/signals/{sid}   sentence edit's writing signal; the signal must belong to that object.
  GET/POST /pieces/{id}/label         — AA-791: a human label per piece and labeller
                                         (acp_shared.content_piece_label, migration 231; 503 until
                                         it is applied). Admin data only, never shown to a tenant.
  GET/POST /tour-versions/{id}/label  — AA-923 WM-32: the same label on a T2 version and on an A1
  GET/POST /a1-content/{id}/label       (S1) rewrite (acp_shared.content_label, migration 315).
All of them require the `admin` staff role (x-admin-role, forwarded by the BFF from the verified JWT).
Gate results (`gate_ledger`, `flags`) are left as the writer produced them: they measure the
writer, not the admin's edit.

Counting rule (S232 lesson): `held_reason` names only the first blocking gate; every count and
filter here reads `gate_ledger` (+ `flags`), never `held_reason`.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from decimal import Decimal
from typing import Any, Literal, Optional
from uuid import UUID

import asyncpg
import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from api.core import e2e_staff
from api.core.staff_authz import QUALITY_WRITE, has_perm, request_staff_identity, staff_policy
from pydantic import BaseModel, ConfigDict, Field

from api.core.tenant_scope import tenant_scope_filter
from api.routers.admin import verify_admin_secret
from services.acp_content_writing import f9_policy, hygiene, sentence_repair, text_integrity
from services.acp_content_writing.generate import SentenceRepairError, repair_sentences_detailed
from services.acp_shared.token_budget import T9_REPAIR_MAX_TOKENS
from services.acp_content_writing.quality_gates import _length_bounds_for_channel
from services.acp_content_writing.service import grounding_from_writer_input
from services.acp_shared import atom_replaced, place_card_list, place_card_sample, place_cards, route_guard, seed_audit
from services.acp_shared.atom_seed import WRITER_FACT_KINDS
from services.acp_shared.audit_log import AdminAuditAction, PlatformAuditAction, write_audit_log
from services.acp_shared.brand_pack import fetch_brand_pack_conn
from services.acp_shared.grounding import find_novel_numeric_claims
from services.quality import registry as qr
from services.quality import final_contract  # AA-1047 W1 (REPORT-mode exit contract)
from services.writing_memory import signals as wm  # AA-916
from services.writing_memory.reason_codes import FACT_NOT_IN_SOURCE, ReasonCode, suggested_reason
from shared.repository.jsonb_sql import FLAGS as _FLAGS, GATE_LEDGER as _LEDGER  # S282/AA-922: arrays only

logger = structlog.get_logger()

# AA-882 (GĐ3): staff_policy narrows every route listed in api/core/staff_authz.py POLICY by role.
router = APIRouter(prefix="/admin/content-quality", tags=["admin-content-quality"],
                   dependencies=[Depends(staff_policy)])

_PIECE_SORTS = {"created_at": "cp.created_at", "status": "cp.status", "channel": "channel",
                "tenant": "t.name", "cost_usd": "cost_usd", "attempt": "cp.attempt_number"}
_VERSION_SORTS = {"created_at": "ttv.created_at", "status": "ttv.status", "tenant": "t.name",
                  "quality_score": "ttv.quality_score", "cost_usd": "cost_usd"}


def _j(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    return v


def _row(r) -> dict:
    out = {}
    for k, v in dict(r).items():
        if hasattr(v, "isoformat"):
            v = v.isoformat()
        elif isinstance(v, UUID):
            v = str(v)
        elif isinstance(v, Decimal):
            v = float(v)
        out[k] = _j(v) if k in ("gate_ledger", "flags", "repair_log", "discarded_attempts", "writer_input",
                                "facts", "escalate_detail", "failed_gates", "flag_gates", "judge_breakdown") else v
    return out


# ── T9 pieces ──────────────────────────────────────────────────────────────────────────────────

_PIECE_FROM = """
    FROM acp_shared.content_piece cp
    JOIN shared.tenants t ON t.tenant_id = cp.tenant_id
    LEFT JOIN acp_shared.angle_gate_request agr ON agr.request_id = cp.angle_gate_request_id
    LEFT JOIN acp_shared.angle_gate_option ago
        ON ago.option_id = cp.angle_gate_option_id
        OR (cp.angle_gate_option_id IS NULL AND ago.request_id = agr.request_id AND ago.chosen = true)
"""

_FAILED_GATES_SQL = f"""
    COALESCE((SELECT jsonb_agg(DISTINCT g->>'gate') FROM jsonb_array_elements({_LEDGER}) g
              WHERE (g->>'passed')::boolean = false AND COALESCE((g->>'blocking')::boolean, true)),
             '[]'::jsonb) AS failed_gates,
    COALESCE((SELECT jsonb_agg(DISTINCT g->>'gate') FROM jsonb_array_elements({_FLAGS}) g),
             '[]'::jsonb) AS flag_gates
"""

# ── AA-1035 R2 close-out: Tenant QA of the caller's book ─────────────────────────────────────────
# customer_success reads the lists, details and stats through tenant_content.book.read (staff_authz POLICY
# _TENANT_QA_READ), and only for the tenants of its book (api/core/tenant_scope.tenant_scope_filter; None = every
# tenant: the tenant_content.read roles, whose scope is "all", and the machine). A piece or version of another tenant
# answers 404, the same as an unknown id, so a scoped caller can not probe ids.

def _scope_clause(allowed: Optional[frozenset[str]], column: str, params: list) -> str:
    """`` AND <column> = ANY($n::uuid[])`` for a scoped caller (appends the ids to ``params``), else ""."""
    if allowed is None:
        return ""
    params.append(sorted(allowed))
    return f" AND {column} = ANY(${len(params)}::uuid[])"


async def _require_in_scope(request: Request, conn, tenant_sql: str, object_id: str, not_found: str) -> None:
    """404 ``not_found`` when the caller is scoped and the object's tenant is not in its book (or the id is unknown:
    the full read answers that one itself)."""
    allowed = await tenant_scope_filter(request, conn)
    if allowed is None:
        return
    tenant = await conn.fetchval(tenant_sql, object_id)
    if tenant is None or str(tenant) not in allowed:
        raise HTTPException(status_code=404, detail=not_found)


_PIECE_TENANT_SQL = "SELECT tenant_id FROM acp_shared.content_piece WHERE piece_id = $1::uuid"
_VERSION_TENANT_SQL = "SELECT tenant_id FROM gold_aa_internal.tenant_tour_versions WHERE id = $1::uuid"


_COST_SQL = """
    COALESCE((SELECT sum(l.cost_usd) FROM shared.llm_call_log l WHERE l.job_id = cp.job_id), 0) AS cost_usd
"""


def _piece_filters(tenant_id, channel, status, gate, q) -> tuple[str, list]:
    where, params = ["true"], []
    if tenant_id:
        params.append(tenant_id)
        where.append(f"cp.tenant_id = ${len(params)}::uuid")
    if channel:
        params.append(channel)
        where.append(f"COALESCE(cp.channel, agr.channel) = ${len(params)}")
    if status:
        params.append(status)
        where.append(f"cp.status = ${len(params)}")
    if gate:
        params.append(gate)
        where.append(
            f"EXISTS (SELECT 1 FROM jsonb_array_elements({_LEDGER} || {_FLAGS}) g "
            f"WHERE g->>'gate' = ${len(params)} AND (g->>'passed')::boolean = false)")
    if q:
        params.append(f"%{q}%")
        where.append(f"(cp.seo_title ILIKE ${len(params)} OR ago.name ILIKE ${len(params)} "
                     f"OR cp.content_text ILIKE ${len(params)})")
    return " AND ".join(where), params


# ── AA-791: human labels (acp_shared.content_piece_label, migration 231) ──────────────────────

_LABEL_TABLE = "acp_shared.content_piece_label"
LABELS = ("as_is", "light", "heavy", "reject")
_LABEL_FILTERS = LABELS + ("labelled", "unlabelled")
DEFECT_CLASSES = tuple(qr.chips()["defect_classes"])  # AA-783 criteria pack columns (fact, voice, format, ai_phrasing)
DEFECT_LEVELS = ("none", "light", "heavy")
LABELS_UNAVAILABLE = ("Labels are not available yet: migration 231 (acp_shared.content_piece_label) has not "
                      "been applied on this database.")
_CONTENT_SHA_SQL = "encode(sha256(convert_to(COALESCE(cp.content_text, ''), 'UTF8')), 'hex')"
_LATEST_LABEL_SQL = (f"(SELECT l.label FROM {_LABEL_TABLE} l WHERE l.piece_id = cp.piece_id "
                     f"ORDER BY l.labelled_at DESC LIMIT 1)")
_LABEL_COLS_SQL = (f",\n                   {_LATEST_LABEL_SQL} AS label,"
                   f"\n                   (SELECT count(*) FROM {_LABEL_TABLE} l WHERE l.piece_id = cp.piece_id)"
                   f" AS label_count")


async def _labels_enabled(conn) -> bool:
    """Migration 231 applied? Checked per request (one catalog lookup), so the label feature turns on
    the moment DB Migrate applies it — no redeploy (D8: code merges may precede the apply)."""
    return bool(await conn.fetchval(f"SELECT to_regclass('{_LABEL_TABLE}') IS NOT NULL"))


def _label_filter(where: str, params: list, label: str) -> tuple[str, list]:
    if label == "labelled":
        return f"{where} AND EXISTS (SELECT 1 FROM {_LABEL_TABLE} l WHERE l.piece_id = cp.piece_id)", params
    if label == "unlabelled":
        return f"{where} AND NOT EXISTS (SELECT 1 FROM {_LABEL_TABLE} l WHERE l.piece_id = cp.piece_id)", params
    params = [*params, label]
    return f"{where} AND {_LATEST_LABEL_SQL} = ${len(params)}", params


@router.get("/pieces")
async def list_pieces(
    request: Request,
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    tenant_id: Optional[str] = None, channel: Optional[str] = None, status: Optional[str] = None,
    gate: Optional[str] = None, q: Optional[str] = None, label: Optional[str] = None,
    sort: str = "created_at", sort_dir: str = "desc",
    x_admin_secret: str = Header(None),
):
    """Every tenant's T9 pieces: final status, the blocking gates that failed (from gate_ledger),
    the warn flags, attempts and the LLM cost of the write job. AA-791: the latest human label and
    the label count, filterable by `label` — only once migration 231 is applied (`labels_enabled`);
    before that the label filter is ignored and the rows carry no label."""
    verify_admin_secret(x_admin_secret)
    if label and label not in _LABEL_FILTERS:
        raise HTTPException(status_code=422, detail=f"label must be one of {', '.join(_LABEL_FILTERS)}")
    where, params = _piece_filters(tenant_id, channel, status, gate, q)
    order = _PIECE_SORTS.get(sort, "cp.created_at")
    direction = "ASC" if sort_dir == "asc" else "DESC"
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        where += _scope_clause(await tenant_scope_filter(request, conn), "cp.tenant_id", params)   # AA-1035
        labels_enabled = await _labels_enabled(conn)
        label_cols = _LABEL_COLS_SQL if labels_enabled else ""
        if labels_enabled and label:
            where, params = _label_filter(where, params, label)
        total = await conn.fetchval(f"SELECT count(*) {_PIECE_FROM} WHERE {where}", *params)
        rows = await conn.fetch(
            f"""
            SELECT cp.piece_id, cp.tenant_id, t.name AS tenant_name,
                   COALESCE(cp.channel, agr.channel) AS channel, cp.status, cp.held_reason,
                   cp.attempt_number, cp.created_at, cp.job_id,
                   COALESCE(cp.seo_title, ago.name) AS title, ago.name AS angle_name, agr.goal,
                   length(cp.content_text) AS content_chars,
                   (cp.writer_input IS NOT NULL) AS has_writer_input,
                   {_FAILED_GATES_SQL}, {_COST_SQL}{label_cols}
            {_PIECE_FROM}
            WHERE {where}
            ORDER BY {order} {direction} NULLS LAST, cp.piece_id
            LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
            """, *params, limit, offset)
        # AA-863 — the seed atom's place / country and the Segment label next to each piece, with a
        # mismatch flag (seed_audit.seed_check); set-based reads for the whole page, never per row.
        seeds = await seed_audit.load_piece_seeds(conn, [r["piece_id"] for r in rows]) if rows else {}
    data = [_row(r) for r in rows]
    for d in data:
        d["seed"] = seeds.get(str(d.get("piece_id")))
    return {"data": data, "total": total, "limit": limit, "offset": offset,
            "labels_enabled": labels_enabled}


# Highlights: where in the final text each flagged sentence / phrase sits.
_F9_PHRASE_RE = re.compile(r'exact flagged phrase\(s\): (.+)$')
_QUOTED_RE = re.compile(r'"([^"]{3,})"')
_BRAND_RE = re.compile(r"^(.+?): '(.+)'\s*$", re.DOTALL)
_BANNED_PHRASE_RE = re.compile(r"^banned pattern /.*/ -> '(.+)'$", re.DOTALL)


def _findings(g: dict) -> list[tuple[str, str, bool, str]]:
    """(parse shape, violation, blocking, severity) per violation of a ledger / flag entry. AA-924 — a merged entry
    (F2_lexicon, F15_voice) gives each finding with its own severity, parsed in the shape of the source gate that
    found it; an older entry gives every violation with the gate's own `blocking`."""
    if isinstance(g.get("findings"), list):
        return [(f.get("source"), f.get("text"), f.get("severity") == "block", f.get("severity") or "warn")
                for f in g["findings"] if isinstance(f, dict) and isinstance(f.get("text"), str)]
    blocking = g.get("blocking", True)
    return [(g.get("gate"), v, blocking, "block" if blocking else "warn")
            for v in g.get("violations") or [] if isinstance(v, str)]


def highlights(content_text: str, gate_ledger: list, flags: list) -> list[dict]:
    """[{start, end, gate, blocking, severity, problem}] for every flagged sentence or phrase found in the
    final text. Parses the same violation shapes sentence_repair.py reads; a quote that cannot
    be found (rewritten later, or too short) is left out. AA-924 — `blocking` / `severity` are the finding's own
    (a warn stock phrase inside a blocking F2_lexicon entry reads warn); `gate` is the stored entry, `source` the
    gate that found it when they differ."""
    out: list[dict] = []
    text = content_text or ""
    for g in list(gate_ledger or []) + list(flags or []):
        if not isinstance(g, dict) or g.get("passed", False):
            continue
        gate = g.get("gate")
        for shape, v, blocking, severity in _findings(g):
            mark = {"gate": gate, "blocking": blocking, "severity": severity,
                    **({"source": shape} if shape != gate else {})}
            spans: list[tuple[str, str]] = []
            if shape == qr.F1_GROUNDING:
                m = sentence_repair._F1_QUOTE_RE.search(v)
                if m:
                    spans.append((m.group(1), v.split(" not present", 1)[0]))
            elif shape == qr.F2_BANNED_PATTERNS:
                # AA-924 — "banned pattern /…/ -> '<phrase>'" is highlighted as a phrase; the em-dash one quotes
                # its sentence
                m = _BANNED_PHRASE_RE.search(v)
                i = text.lower().find(m.group(1).lower()) if m else -1
                if i >= 0:
                    out.append({"start": i, "end": i + len(m.group(1)), **mark, "problem": "banned phrase"})
                elif not m and (m := _BRAND_RE.search(v)):
                    spans.append((m.group(2), m.group(1)))
            elif shape in (qr.F2_BRAND_FORBIDDEN, qr.F11_BRAND_NAME):
                m = _BRAND_RE.search(v)
                if m:
                    spans.append((m.group(2), m.group(1)))
            elif shape in (qr.F12_SCOPE, qr.F13_HYGIENE, qr.F13_LEAK, qr.F13_REPEAT, qr.F14_SOCIAL_SHAPE,
                           qr.F14_FIRST_LINE, qr.F15_VOICE, qr.F15_VOICE_WARN, qr.F17_TRIP_FACT, qr.F18_RARITY):
                # S234 — "<problem>: '<sentence>'"; a title/meta scope hit is not in the text. F14's
                # word-count line quotes nothing and is left out; its first line / hashtags are quoted.
                # F15_voice quotes its sentence the same way (plan C4).
                m = _BRAND_RE.search(v)
                if m and not v.startswith(("title ", "meta ")):
                    quote = m.group(2)
                    if sentence_repair.locate_sentence(text, quote) is None and quote in text:
                        i = text.find(quote)  # a short quote (a hashtag) is highlighted as a phrase
                        out.append({"start": i, "end": i + len(quote), **mark, "problem": m.group(1)[:300]})
                    else:
                        spans.append((quote, m.group(1)))
            elif shape == qr.F9_CTA_FACT and "unsupported claim(s):" in v:
                for sent, claim, why in sentence_repair._F9_CLAIM_RE.findall(v.split("unsupported claim(s):", 1)[1]):
                    spans.append((sent, f"{claim.strip()} — {why.strip()}"))
            elif shape == qr.F9_BRAND_STYLE:
                m = _F9_PHRASE_RE.search(v)
                for phrase in _QUOTED_RE.findall(m.group(1)) if m else []:
                    i = text.find(phrase)
                    if i >= 0:
                        out.append({"start": i, "end": i + len(phrase), **mark,
                                    "problem": v.split(" — ", 1)[0][:200]})
            for quote, problem in spans:
                span = sentence_repair.locate_sentence(text, quote)
                if span:
                    out.append({"start": span[0], "end": span[1], **mark, "problem": problem[:300]})
    # A non-blocking gate sits in both gate_ledger and flags: keep one highlight per span + finding. AA-924 — a
    # merged entry (F2_lexicon, F15_voice) holds several sources' findings, so two problems on one sentence are two
    # highlights: the key is the span, the entry, the source and the problem, not the span and entry alone.
    seen, unique = set(), []
    for h in sorted(out, key=lambda h: (h["start"], h["end"])):
        key = (h["start"], h["end"], h["gate"], h.get("source") or h["gate"], h["problem"])
        if key not in seen:
            seen.add(key)
            unique.append(h)
    # S234 — edit-ready: the exact span text (the client sends it back so a stale offset can never
    # cut the wrong words) and the whole sentence around a phrase hit, which is what cut/rewrite act on.
    for h in unique:
        ss, se = sentence_repair.expand_to_sentence(text, h["start"], h["end"])
        sentence = _plain(text[ss:se])
        h.update(text=text[h["start"]:h["end"]], sentence_start=ss, sentence_end=se, sentence=sentence,
                 key=_sentence_key(sentence))
    return unique


def _plain(span: str) -> str:
    return " ".join(re.sub(sentence_repair._TAG, " ", span).split())


def _sentence_key(sentence: str) -> str:
    return hashlib.sha1(sentence.encode("utf-8")).hexdigest()[:12]


def flagged_sentences(content_text: str, hls: list[dict]) -> list[dict]:
    """One actionable item per flagged sentence, for the drawer's Cut / Rewrite list: highlights on
    the same sentence (an F1 number and an F9 phrase, say) merge into one item listing every gate
    and problem. `start`/`end`/`text` are the sentence span the actions send back."""
    items: dict[tuple[int, int], dict] = {}
    for h in hls:
        span = (h["sentence_start"], h["sentence_end"])
        it = items.get(span)
        if it is None:
            it = items[span] = {"key": h["key"], "start": span[0], "end": span[1],
                                "text": content_text[span[0]:span[1]], "sentence": h["sentence"],
                                "gates": [], "problems": [], "blocking": False}
        if h["gate"] not in it["gates"]:
            it["gates"].append(h["gate"])
        it["problems"].append({"gate": h["gate"], "problem": h["problem"], "blocking": h["blocking"],
                               "severity": h.get("severity"), **({"source": h["source"]} if h.get("source") else {})})
        it["blocking"] = it["blocking"] or bool(h["blocking"])
    # AA-916 WM-06 — the reason chip the admin UI preselects (first gate of the sentence). AA-924: a finding inside a
    # merged entry (F2_lexicon, F15_voice) names its legacy source; the chip follows the source (a banned pattern is
    # ai_phrasing, a tenant-forbidden word voice_off_brand), as it did before the fold.
    return [{**items[k], "suggested_reason": suggested_reason(items[k]["problems"][0].get("source")
                                                             or items[k]["gates"][0])} for k in sorted(items)]


# AA-802 — when the tenant last took a copy of the piece away: published to a channel
# (publish_log; WordPress/Facebook are never re-synced) or exported (the AA-613 audit row).
_DELIVERED_SQL = """
    (SELECT max(COALESCE(pl.published_at, pl.created_at)) FROM acp_shared.publish_log pl
     WHERE pl.piece_id = cp.piece_id AND pl.status = 'published') AS published_at,
    (SELECT max(al.created_at) FROM acp_shared.audit_log al
     WHERE al.resource_type = 'content_piece' AND al.resource_id = cp.piece_id::text
       AND al.action = 'content_piece.exported') AS exported_at
"""

_PIECE_DETAIL_SQL = f"""
    SELECT cp.piece_id, cp.tenant_id, t.name AS tenant_name, COALESCE(cp.channel, agr.channel) AS channel,
           cp.status, cp.held_reason, cp.attempt_number, cp.created_at, cp.job_id,
           cp.content_text, cp.seo_title, cp.meta_description, cp.slug, cp.gate_ledger, cp.flags,
           cp.repair_log, cp.discarded_attempts, cp.writer_input, cp.route_hub_name,
           agr.goal, agr.atom_id, agr.request_id,
           ago.name AS angle_name, ago.why_it_works AS angle_why, ago.best_final_style AS angle_style,
           EXISTS (SELECT 1 FROM acp_shared.publish_log pl
                   WHERE pl.piece_id = cp.piece_id AND pl.status = 'published') AS published,
           {_DELIVERED_SQL},
           {_COST_SQL}
    {_PIECE_FROM}
    WHERE cp.piece_id = $1::uuid
"""

# S234 — the drawer's cost includes calls made for this piece outside its write job (the admin
# rewrite suggestions, logged with content_piece_id).
_PIECE_COST_BY_STAGE_SQL = """
    SELECT stage, role, count(*) AS calls, sum(cost_usd) AS cost_usd
    FROM shared.llm_call_log WHERE job_id = $1 OR content_piece_id = $2::uuid
    GROUP BY stage, role ORDER BY sum(cost_usd) DESC NULLS LAST
"""

_ADMIN_EDITS_SQL = """
    SELECT action, actor, details, created_at FROM acp_shared.audit_log
    WHERE tenant_id = $1 AND resource_type = $4 AND resource_id = $2 AND action LIKE $3
    ORDER BY created_at DESC LIMIT 50
"""


async def _load_piece_detail(conn, piece_id: str) -> dict:
    """GET /pieces/{id} and the apply response share this one read."""
    row = await conn.fetchrow(_PIECE_DETAIL_SQL, piece_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Piece not found")
    cost_rows = await conn.fetch(_PIECE_COST_BY_STAGE_SQL, row["job_id"], piece_id)
    siblings = await conn.fetch(
        """
        SELECT piece_id, status, attempt_number, created_at FROM acp_shared.content_piece
        WHERE angle_gate_request_id = $1 AND piece_id <> $2::uuid ORDER BY created_at
        """, row["request_id"], piece_id)
    edits = await conn.fetch(_ADMIN_EDITS_SQL, str(row["tenant_id"]), str(row["piece_id"]),
                             AdminAuditAction.ADMIN_SENTENCE_PREFIX + "%", "content_piece")
    piece = _row(row)
    piece["highlights"] = highlights(piece["content_text"], piece["gate_ledger"], piece["flags"])
    piece["flagged_sentences"] = flagged_sentences(piece["content_text"] or "", piece["highlights"])
    piece["cost_by_stage"] = [_row(r) for r in cost_rows]
    piece["other_pieces_for_request"] = [_row(r) for r in siblings]
    # AA-916 — a row written since WM-06 holds no text: before / after come from its writing signal.
    piece["admin_edits"] = await wm.with_signal_texts(
        conn, [{**_row(r), "details": _j(r["details"]) or {}} for r in edits], row["tenant_id"])
    piece["exported"] = row["exported_at"] is not None
    piece["tenant_copy"] = tenant_copy_state(row["published_at"], row["exported_at"],
                                             [r["created_at"] for r in edits])
    piece["seed"] = (await seed_audit.load_piece_seeds(conn, [row["piece_id"]])).get(str(row["piece_id"]))  # AA-863
    return piece


def tenant_copy_state(published_at, exported_at, edit_times) -> dict:
    """AA-802 — does the tenant hold a copy older than the text we now have? `delivered_at` is the
    latest publish or export; `older_copy` is true when an admin edit came after it (the published
    post / the downloaded file still has the old sentence — nothing is re-synced). One function for
    the T9 piece and the T2 tour version."""
    marks = [t for t in (published_at, exported_at) if t is not None]
    delivered_at = max(marks) if marks else None
    later = [t for t in edit_times if t is not None and delivered_at is not None and t > delivered_at]
    return {"published_at": published_at.isoformat() if published_at else None,
            "exported_at": exported_at.isoformat() if exported_at else None,
            "delivered_at": delivered_at.isoformat() if delivered_at else None,
            "older_copy": bool(later), "edits_after_delivery": len(later)}


@router.get("/pieces/{piece_id}")
async def get_piece(piece_id: str, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        await _require_in_scope(request, conn, _PIECE_TENANT_SQL, piece_id, "Piece not found")   # AA-1035
        return await _load_piece_detail(conn, piece_id)


# ── S234: cut / rewrite one flagged sentence (admin only) ─────────────────────────────────────

_EDITABLE_STATUSES = ("approved", "held")  # same boundary as the tenant hand-edit (AA-569)
# One sentence of JSON back. AA-741 (S270): 400 -> the t9_repair ceiling (4096): haiku-5-5 thinks inside max_tokens
# and was cut at 2048 on this stage; a ceiling costs nothing on a complete reply.
_SUGGEST_MAX_TOKENS = T9_REPAIR_MAX_TOKENS
_SUGGEST_STAGE = "t9_repair"


def _require_admin_role(x_admin_role: Optional[str]) -> None:
    """Defense in depth behind the BFF's own check: the sentence actions change a tenant's piece, so only a role
    with quality.write (admin, and since AA-1035 R2 content_lead / tenant_qa; never content) may call them."""
    if not has_perm(x_admin_role, QUALITY_WRITE):
        raise HTTPException(status_code=403, detail="Your staff role can not edit a piece")


def _resolve(content_text: str, start: int, end: int, text: str) -> tuple[int, int]:
    span = sentence_repair.resolve_span(content_text, start, end, text)
    if span is None:
        raise HTTPException(status_code=409, detail="The piece changed since it was loaded — reload and try again")
    return span


class SentenceSuggestBody(BaseModel):
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=5000)
    problem: str = Field("", max_length=1000)
    note: Optional[str] = Field(None, max_length=200)


@router.post("/pieces/{piece_id}/sentences/suggest")
async def suggest_sentence(piece_id: str, body: SentenceSuggestBody, request: Request,
                           x_admin_secret: str = Header(None), x_admin_role: Optional[str] = Header(None)):
    """A proposed rewrite of one sentence: ONE call on the `t9_repair` stage (Haiku, the
    t9_repair ceiling, one budget retry on a cut reply; about $0.001-0.006), logged to llm_call_log
    with this piece's id. Nothing is saved —
    the admin reviews (or edits) it and sends it to /apply. The suggestion is run through the same
    deterministic checks /apply uses, so the drawer can show what would block it."""
    verify_admin_secret(x_admin_secret)
    _require_admin_role(x_admin_role)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT cp.content_text, cp.status, cp.tenant_id, cp.writer_input, cp.angle_gate_request_id,
                   COALESCE(cp.channel, agr.channel) AS channel
            FROM acp_shared.content_piece cp
            LEFT JOIN acp_shared.angle_gate_request agr ON agr.request_id = cp.angle_gate_request_id
            WHERE cp.piece_id = $1::uuid
            """, piece_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Piece not found")
    wi = _j(row["writer_input"])
    if not isinstance(wi, dict) or not wi:
        raise HTTPException(status_code=409, detail="No writer input stored for this piece (written before "
                                                    "writer inputs were stored), so there is no source to "
                                                    "rewrite from. Cut or edit it by hand instead.")
    start, end = _resolve(row["content_text"] or "", body.start, body.end, body.text)
    sentence = _plain(row["content_text"][start:end])
    problem = body.problem.strip() or "The editor wants this sentence rewritten."
    if body.note and body.note.strip():
        problem += f" Editor note: {body.note.strip()}"
    grounding = grounding_from_writer_input(wi)
    try:
        reps, cost, model = await asyncio.to_thread(
            repair_sentences_detailed,
            sentences=[{"sentence": sentence, "problem": problem,
                        # S234 — its neighbours, so the rewrite does not restate them (same as T9)
                        "context": sentence_repair.neighbours(row["content_text"], {"start": start, "end": end})}],
            content_seed=grounding, facts_text=None, channel=row["channel"] or "unknown",
            tenant_id=str(row["tenant_id"]), angle_gate_request_id=str(row["angle_gate_request_id"]),
            stage=_SUGGEST_STAGE, mode="admin_suggest", attempt=None, content_piece_id=piece_id,
            max_tokens=_SUGGEST_MAX_TOKENS,
        )
    except SentenceRepairError as e:
        raise HTTPException(status_code=502, detail=f"The model reply could not be read: {str(e)[:200]}")
    replacement = sentence_repair.sanitize_replacement(reps[0], row["channel"])
    return {"start": start, "end": end, "sentence": sentence, "replacement": replacement,
            "checks": sentence_repair.check_replacement(replacement, grounding, wi.get("brand_pack"),
                                                        writer_input=wi, text=row["content_text"],
                                                        span=(start, end)),
            "model": model, "cost_usd": cost}


class SentenceApplyBody(BaseModel):
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=5000)  # the span the admin saw
    replacement: str = Field("", max_length=3000)  # "" = cut
    mode: str  # cut | rewrite (the suggestion as-is) | manual (the admin's own text)
    gate: Optional[str] = Field(None, max_length=100)
    problem: Optional[str] = Field(None, max_length=1000)
    suggestion: Optional[str] = Field(None, max_length=3000)
    suggestion_model: Optional[str] = Field(None, max_length=200)
    suggestion_cost_usd: Optional[float] = None
    # AA-916 WM-06 — why the admin acted (one-click chip); an unknown code is a 422.
    reason_code: Optional[ReasonCode] = None


# AA-916 — the writing-signal action of each mode.
_SIGNAL_ACTION_BY_MODE = {"cut": "sentence_cut", "rewrite": "sentence_rewrite", "manual": "sentence_manual"}


def _sentence_audit(body: "SentenceApplyBody", ref: "wm.SignalRef", warnings: list[dict]) -> dict:
    """AA-916 (ADR 0010 decision 11) — the audit details both sentence applies share: the action, the gate, the
    chip, the signal id and the hashes. No tenant text: the sentence, the suggestion, the warning texts and the
    `problem` (the gate's diagnostic quotes the flagged fact / number / claim, and the admin may type up to 1000
    characters there) live in the writing signal / the response only; the drawer reads `problem` back from the
    signal (`wm.with_signal_texts`)."""
    return {"mode": body.mode, "gate": body.gate, "problem_sha256": wm.text_sha256(body.problem),
            "suggestion_model": body.suggestion_model, "suggestion_cost_usd": body.suggestion_cost_usd,
            "suggestion_sha256": wm.text_sha256(body.suggestion),
            "warning_gates": [w.get("gate") for w in warnings],
            **wm.audit_details(ref, body.reason_code)}


def _refuse_e2e_mode(request: Request, mode: str) -> None:
    """AA-816 A10b (S252): the Dev-only E2E CIS admin may apply a sentence edit (the AA-916 WM-07 sample) only as a Cut
    or a manual Edit; ``rewrite`` records a model suggestion it could not have asked for (``…/suggest`` is refused to
    it by the bearer middleware). 403 ``e2e_read_only`` for any other mode. AA-1035 A10d: any other Dev-only E2E
    identity (no ``e2e_allowlisted_writes``) is refused whatever the mode."""
    identity = request_staff_identity(request)
    if getattr(identity, "e2e_read_only", False) and (
            not e2e_staff.has_allowlisted_writes(identity) or mode not in e2e_staff.E2E_SENTENCE_MODES):
        raise HTTPException(status_code=403, detail=e2e_staff.E2E_READ_ONLY)


_ACTION_BY_MODE = {"cut": AdminAuditAction.SENTENCE_CUT, "rewrite": AdminAuditAction.SENTENCE_REWRITTEN,
                   "manual": AdminAuditAction.SENTENCE_EDITED}


@router.post("/pieces/{piece_id}/sentences/apply")
async def apply_sentence(piece_id: str, body: SentenceApplyBody, request: Request,
                         x_admin_secret: str = Header(None), x_admin_user_id: Optional[str] = Header(None),
                         x_admin_role: Optional[str] = Header(None)):
    """Cut one sentence, or put a replacement in its place. Deterministic, no LLM. In one
    transaction: lock the piece, check the span text still matches (else its one occurrence, else
    409), run the replacement through F1 / F2 / brand-forbidden / F11 and a near-verbatim
    neighbour (422 with the violations); F12_scope / F13_hygiene hits are returned as `warnings`
    and saved anyway (S234 review: F12 is warn-only until its replay shows no false positive),
    splice + tidy, refuse a cut that empties the piece or drops it under the channel's minimum
    length, UPDATE content_text and write the audit row with before/after. What the edit newly
    breaks (`text_integrity.edit_findings`: a second / reworded CTA, a fragment, a repeat) is an
    F13_repeat warning — the final integrity pass does not run here. Returns the refreshed
    piece detail. A published piece is edited here only — WordPress is not re-synced; the detail's
    `tenant_copy.older_copy` (AA-802) then tells the admin the tenant holds the older text."""
    verify_admin_secret(x_admin_secret)
    _require_admin_role(x_admin_role)
    _refuse_e2e_mode(request, body.mode)
    if body.mode not in _ACTION_BY_MODE:
        raise HTTPException(status_code=422, detail="mode must be cut, rewrite or manual")
    replacement = body.replacement.strip()
    if body.mode == "cut":
        replacement = ""
    elif not replacement:
        raise HTTPException(status_code=422, detail="An empty replacement is a cut — use mode 'cut'")
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                SELECT cp.content_text, cp.status, cp.tenant_id, cp.writer_input,
                       cp.seo_title, cp.meta_description, cp.slug, cp.gate_ledger, cp.held_reason,
                       COALESCE(cp.channel, (SELECT agr.channel FROM acp_shared.angle_gate_request agr
                                             WHERE agr.request_id = cp.angle_gate_request_id)) AS channel,
                       EXISTS (SELECT 1 FROM acp_shared.publish_log pl
                               WHERE pl.piece_id = cp.piece_id AND pl.status = 'published') AS published,
                       EXISTS (SELECT 1 FROM acp_shared.audit_log al
                               WHERE al.resource_type = 'content_piece' AND al.resource_id = cp.piece_id::text
                                 AND al.action = 'content_piece.exported') AS exported
                FROM acp_shared.content_piece cp
                WHERE cp.piece_id = $1::uuid
                FOR UPDATE OF cp
                """, piece_id)
            if row is None:
                raise HTTPException(status_code=404, detail="Piece not found")
            if row["status"] not in _EDITABLE_STATUSES:
                raise HTTPException(status_code=409, detail=f"A {row['status']} piece cannot be edited")
            old_text = row["content_text"] or ""
            start, end = _resolve(old_text, body.start, body.end, body.text)
            warnings: list[dict] = []
            wi = _j(row["writer_input"])
            wi = wi if isinstance(wi, dict) else {}
            # The admin's text (or the model's) gets the same tenant-facing clean-up the
            # pipeline runs before persisting: no citation tag / source label, no markdown on
            # plain-text channels. Checked and saved in that form.
            replacement = sentence_repair.sanitize_replacement(replacement, row["channel"])
            if body.mode != "cut" and not replacement:
                raise HTTPException(status_code=422, detail="The replacement is empty once cleaned — use mode 'cut'")
            if replacement:
                # No stored source (piece written before AA-769): a number already in the rest of
                # the piece is not new, so the piece minus this sentence stands in for the source.
                grounding = (grounding_from_writer_input(wi) if wi
                             else old_text[:start] + " " + old_text[end:])
                checks = sentence_repair.check_replacement(replacement, grounding, wi.get("brand_pack"),
                                                           writer_input=wi, text=old_text, span=(start, end))
                failed = [c for c in checks if c["blocking"]]
                warnings = [c for c in checks if not c["blocking"]]
                if failed:
                    detail = "; ".join(f"{f['gate']}: {' | '.join(f['violations'])}" for f in failed)
                    raise HTTPException(status_code=422, detail=f"The new sentence fails a check — {detail}")
            new_text = sentence_repair.apply_edit(old_text, start, end, replacement)
            # S234 round 4 review — the pipeline's final integrity pass does not run on a hand edit:
            # what the edit newly breaks (a second or reworded CTA, a lower-case fragment left by a
            # cut, a repeat) is returned as an F13_repeat warning (saved anyway — the admin decides)
            broken = text_integrity.edit_findings(old_text, new_text, wi.get("cta"),
                                                  (wi.get("brand_pack") or {}).get("brand_name"))
            if broken:
                warnings.append({"gate": qr.F13_REPEAT, "violations": broken, "blocking": False})
            min_chars, _ = _length_bounds_for_channel(row["channel"])
            if not new_text.strip():
                raise HTTPException(status_code=422, detail="This would leave the piece empty")
            if len(new_text) < min_chars <= len(old_text):
                raise HTTPException(status_code=422, detail=f"This would take the piece under the {min_chars}-char "
                                                            f"minimum for {row['channel']}")
            # AA-1047 W1 (root ADR 0020 "one exit"): the edited piece through the REPORT-mode final contract, stored
            # with the text (writer_input.final_contract; a piece without writer_input keeps NULL)
            contract = _t9_contract_record(new_text, row, wi)
            await conn.execute(_PIECE_UPDATE_SQL, piece_id, new_text,
                               json.dumps(contract, default=str) if contract is not None else None)
            # AA-916 WM-06 — the sentence before / after as a writing signal (same transaction: it is the
            # edit's history now). A T9 piece has no Jev claim question, so fact_not_in_source is kept on the
            # signal only (fact_status fail).
            scope, owner = wm.scope_for_tenant(row["tenant_id"])
            ref = await wm.record_writer_feedback(
                conn, writer=wm.writer_for_channel(row["channel"]), scope=scope, tenant_id=owner,
                channel=row["channel"], field="content_text", locator={"start": start, "end": end},
                before_text=old_text[start:end], after_text=replacement, gate=body.gate, problem=body.problem,
                reason_code=body.reason_code, action=_SIGNAL_ACTION_BY_MODE[body.mode], actor_type="admin",
                actor_id=wm.admin_actor_id(x_admin_user_id), source_table="content_piece", source_id=piece_id)
            await write_audit_log(
                conn, tenant_id=str(row["tenant_id"]), actor=f"admin:{x_admin_user_id or 'unknown'}",
                action=_ACTION_BY_MODE[body.mode], resource_type="content_piece", resource_id=piece_id,
                details={"start": start, "end": end, **_sentence_audit(body, ref, warnings),
                         "length_before": len(old_text), "length_after": len(new_text),
                         "published": bool(row["published"]), "exported": bool(row.get("exported"))},
            )
        piece = await _load_piece_detail(conn, piece_id)
    # S234 review: F12_scope / F13 hygiene hits on the admin's text are warnings, not refusals.
    return {**piece, "warnings": warnings}


# ── AA-916 WM-07: "use as example" / "never use as example" on an admin sentence edit ─────────────────────────

class ExemplarBody(BaseModel):
    """The admin's example preference on one writing signal (consumed by WM-27); null clears it."""
    model_config = ConfigDict(extra="forbid")
    exemplar_pref: Optional[Literal["use", "never"]] = None


# Only the sentence edits an admin made on this object carry a before / after worth keeping as an example.
_EXEMPLAR_ACTIONS = ["sentence_cut", "sentence_rewrite", "sentence_manual"]
_EXEMPLAR_OWNERS = {
    "content_piece": "SELECT tenant_id FROM acp_shared.content_piece WHERE piece_id = $1::uuid",
    "tenant_tour_version": "SELECT tenant_id FROM gold_aa_internal.tenant_tour_versions WHERE id = $1::uuid",
}
_EXEMPLAR_AUDIT_ACTIONS = {"content_piece": AdminAuditAction.EXEMPLAR_PREF_SET,
                           "tenant_tour_version": AdminAuditAction.TOUR_EXEMPLAR_PREF_SET}
_EXEMPLAR_UPDATE_SQL = """
    UPDATE shared.writing_signal SET exemplar_pref = $5
     WHERE signal_id = $1::uuid AND source_table = $2 AND source_id = $3
       AND tenant_id IS NOT DISTINCT FROM $4::uuid AND actor_type = 'admin' AND action = ANY($6::text[])
    RETURNING signal_id::text AS signal_id, exemplar_pref
"""


def _canonical_uuid(value: str, what: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail=f"{what} not found")


async def _set_exemplar_pref(pool, source_table: str, object_id: str, signal_id: str,
                             body: ExemplarBody, actor: Optional[str]) -> dict:
    """AA-916 WM-07 — set `exemplar_pref` on one admin sentence-edit signal OF THIS OBJECT. cis_app sees every
    signal, so the owner filter is explicit (ADR 0010 decision 10): the signal must name this piece / version as its
    source and belong to the object's tenant (platform rows: tenant NULL). Anything else is a 404, never a write to
    another tenant's row. 503 while CIS 277 is not applied.

    The change is audit-logged in the same transaction (review fix): the signal's own actor_id is the admin who made
    the edit, not whoever toggles the preference later, and WM-27 picks its examples from this value."""
    oid = _canonical_uuid(object_id, "Piece" if source_table == "content_piece" else "Version")
    sid = _canonical_uuid(signal_id, "Signal")
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                owner = await conn.fetchrow(_EXEMPLAR_OWNERS[source_table], oid)
                if owner is None:
                    raise HTTPException(status_code=404, detail="Piece not found" if source_table == "content_piece"
                                        else "Version not found")
                _, tenant = wm.scope_for_tenant(owner["tenant_id"])
                row = await conn.fetchrow(_EXEMPLAR_UPDATE_SQL, sid, source_table, oid, tenant, body.exemplar_pref,
                                          _EXEMPLAR_ACTIONS)
                if row is not None:
                    await write_audit_log(
                        conn, tenant_id=owner["tenant_id"], actor=f"admin:{wm.admin_actor_id(actor)}",
                        action=_EXEMPLAR_AUDIT_ACTIONS[source_table], resource_type=source_table, resource_id=oid,
                        details={"signal_id": sid, "exemplar_pref": body.exemplar_pref})
    except asyncpg.UndefinedTableError:
        raise HTTPException(status_code=503, detail="Writing signals are not available yet (CIS 277)")
    if row is None:
        raise HTTPException(status_code=404, detail="Signal not found for this edit")
    logger.info("aa916_exemplar_pref_set", signal_id=sid, source_table=source_table, exemplar_pref=body.exemplar_pref,
                actor=wm.admin_actor_id(actor))
    return dict(row)


@router.patch("/pieces/{piece_id}/signals/{signal_id}")
async def set_piece_signal_exemplar(piece_id: str, signal_id: str, body: ExemplarBody, request: Request,
                                    x_admin_secret: str = Header(None), x_admin_user_id: Optional[str] = Header(None),
                                    x_admin_role: Optional[str] = Header(None)):
    """AA-916 WM-07 — "Use as example" / "Never use as example" on an admin sentence edit of this T9 piece."""
    verify_admin_secret(x_admin_secret)
    _require_admin_role(x_admin_role)
    return await _set_exemplar_pref(request.app.state.pool, "content_piece", piece_id, signal_id, body,
                                    x_admin_user_id)


@router.patch("/tour-versions/{version_id}/signals/{signal_id}")
async def set_version_signal_exemplar(version_id: str, signal_id: str, body: ExemplarBody, request: Request,
                                      x_admin_secret: str = Header(None),
                                      x_admin_user_id: Optional[str] = Header(None),
                                      x_admin_role: Optional[str] = Header(None)):
    """AA-916 WM-07 — the same on an admin sentence edit of this T2 tour version."""
    verify_admin_secret(x_admin_secret)
    _require_admin_role(x_admin_role)
    return await _set_exemplar_pref(request.app.state.pool, "tenant_tour_version", version_id, signal_id, body,
                                    x_admin_user_id)


# ── S234: regenerate the 3 T8 angles of one request (admin only) ─────────────────────────────

_REGENERABLE_STATUSES = ("pending_choice", "approved", "reusable")


async def _regenerate_route_segment_ids(conn, request_id: str) -> Optional[list[str]]:
    """AA-914 — the Route Segments the regenerated request carries: the Subject's Route when it is
    still the current version (`superseded_at IS NULL`), else the old request's snapshot — either
    way only the Segments the trip has a live atom in (route_guard), so a stale foreign id is never
    copied forward. None for a Segment / atom request (no Route). 409 when no Segment is left."""
    src = await conn.fetchrow(
        """
        SELECT r.tenant_id, r.trip_id, r.route_segment_ids, s.route_id
        FROM acp_shared.angle_gate_request r
        LEFT JOIN acp_shared.subject s ON s.subject_id = r.subject_id
        WHERE r.request_id = $1::uuid
        """, request_id)
    if src is None or not route_guard.parse_segment_ids(src["route_segment_ids"]):
        return None
    route = await route_guard.current_route(conn, src["route_id"])
    kept = await route_guard.trip_route_segment_ids(
        conn, src["trip_id"], route["segment_ids"] if route else src["route_segment_ids"],
        tenant_id=src["tenant_id"], request_id=request_id, consumer="admin_regenerate",
    )
    if not kept:
        raise HTTPException(status_code=409, detail="None of this request's Route Segments is still on its trip "
                                                    "— pick the Route again from the Slate")
    return kept


@router.post("/requests/{request_id}/regenerate-angles", status_code=202)
async def regenerate_angles(request_id: str, request: Request, x_admin_secret: str = Header(None),
                            x_admin_user_id: Optional[str] = Header(None),
                            x_admin_role: Optional[str] = Header(None)):
    """New angles for a request whose stored ones are bad (S234: both route-blog requests anchor
    on the ruins), with the same goal — about $0.02 (one Sonnet angle call plus up to 4 Jev answer
    checks), no new stage.

    The old request is never touched (S234 review): its option rows are what its pieces'
    `angle_gate_option_id` joins to (tenant wizard resume, My Content, the admin list/drawer), so
    overwriting them would relabel every old piece with the new angle and make the wizard resume
    onto an old piece. Instead, in one transaction: lock the old request, refuse while a
    regenerate for it is still generating, insert a NEW request cloned from it (same tenant, atom,
    trip, channel, CTA, subject, route_segment_ids and goal; status 'pending_goal' with the goal
    set — the tenant flow's own "generating" state), enqueue `t8_angles` for the new request, and
    audit both ids. The job lands the new request on 'pending_choice' with its own 3 option rows;
    if it fails, its on_terminal hook clears the goal on the new request only."""
    verify_admin_secret(x_admin_secret)
    _require_admin_role(x_admin_role)
    from uuid import uuid4

    from services.acp_angle_gate.service import T8_ANGLES_KIND
    from shared.jobs.registry import enqueue
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            req = await conn.fetchrow(
                """
                SELECT request_id, tenant_id, atom_id, goal, status FROM acp_shared.angle_gate_request
                WHERE request_id = $1::uuid FOR UPDATE
                """, request_id)
            if req is None:
                raise HTTPException(status_code=404, detail="Request not found")
            if not req["goal"] or req["status"] not in _REGENERABLE_STATUSES:
                raise HTTPException(status_code=409, detail=f"A {req['status']} request without generated "
                                                            "angles cannot be regenerated")
            busy = await conn.fetchval(
                """
                SELECT count(*) FROM shared.job
                WHERE kind = $2 AND payload->>'regenerated_from' = $1 AND status IN ('queued', 'running')
                """, request_id, T8_ANGLES_KIND)
            if busy:
                raise HTTPException(status_code=409, detail="New angles are already being generated for this "
                                                            "request — try again when they finish")
            previous = await conn.fetch(
                """
                SELECT idx, name, best_final_style, recommended, chosen FROM acp_shared.angle_gate_option
                WHERE request_id = $1::uuid ORDER BY idx
                """, request_id)
            route_segment_ids = await _regenerate_route_segment_ids(conn, request_id)
            if route_segment_ids is None and not await atom_replaced.atom_is_live(conn, req["atom_id"],
                                                                                req["tenant_id"]):
                # AA-990 — a single-atom request whose atom a later atomize run replaced: the clone's t8_angles job
                # could only fail ("atom not found"); answer 409 atom_replaced instead of enqueueing it.
                logger.warning("aa990_atom_replaced", path="admin_regenerate_angles", tenant_id=str(req["tenant_id"]),
                               request_id=str(request_id), atom_id=req["atom_id"])
                raise HTTPException(status_code=409, detail=atom_replaced.admin_detail(),
                                    headers={"X-Error-Code": atom_replaced.ATOM_REPLACED})
            new_id = str(uuid4())
            await conn.execute(
                """
                INSERT INTO acp_shared.angle_gate_request
                    (request_id, tenant_id, atom_id, trip_id, channel, goal, status, cta, subject_id,
                     route_segment_ids)
                SELECT $2::uuid, tenant_id, atom_id, trip_id, channel, goal, 'pending_goal', cta, subject_id,
                       $3::jsonb
                FROM acp_shared.angle_gate_request WHERE request_id = $1::uuid
                """, request_id, new_id,
                json.dumps(route_segment_ids) if route_segment_ids is not None else None)
            actor = f"admin:{x_admin_user_id or 'unknown'}"
            job_id, _ = await enqueue(
                conn, T8_ANGLES_KIND,
                {"request_id": new_id, "tenant_id": str(req["tenant_id"]), "goal": req["goal"],
                 "regenerated_from": request_id},
                created_by=actor,
            )
            await write_audit_log(
                conn, tenant_id=str(req["tenant_id"]), actor=actor, action=AdminAuditAction.ANGLES_REGENERATED,
                resource_type="angle_gate_request", resource_id=request_id,
                details={"new_request_id": new_id, "job_id": job_id, "goal": req["goal"],
                         "previous_status": req["status"], "previous_angles": [_row(r) for r in previous]},
            )
    return {"request_id": new_id, "regenerated_from": request_id, "job_id": job_id, "status": "pending_goal",
            "goal": req["goal"]}


# ── AA-791: label one piece (admin only) ──────────────────────────────────────────────────────

class PieceLabelBody(BaseModel):
    label: str
    defects: dict[str, str] = Field(default_factory=dict)
    minutes_to_fix: Optional[int] = Field(None, ge=0, le=600)
    reason: Optional[str] = Field(None, max_length=4000)


def _require_label_admin(x_admin_role: Optional[str]) -> None:
    """quality.write (admin, content_lead, tenant_qa since AA-1035 R2) sees and sets piece labels."""
    if not has_perm(x_admin_role, QUALITY_WRITE):
        raise HTTPException(status_code=403, detail="Your staff role can not see or set piece labels")


def _label_row(r) -> dict:
    out = _row(r)
    out["defects"] = _j(out.get("defects")) or {}
    return out


_PIECE_LABELS_SQL = f"""
    SELECT l.labelled_by, l.label, l.defects, l.minutes_to_fix, l.reason, l.labelled_at,
           (l.content_sha256 IS DISTINCT FROM {_CONTENT_SHA_SQL}) AS text_changed_since_label
    FROM {_LABEL_TABLE} l JOIN acp_shared.content_piece cp ON cp.piece_id = l.piece_id
    WHERE l.piece_id = $1::uuid
    ORDER BY l.labelled_at DESC
"""


@router.get("/pieces/{piece_id}/label")
async def get_piece_label(piece_id: str, request: Request, x_admin_secret: str = Header(None),
                          x_admin_user_id: Optional[str] = Header(None), x_admin_role: Optional[str] = Header(None)):
    """Every human label on this piece (newest first) and the caller's own (`mine`). 503 until
    migration 231 is applied."""
    verify_admin_secret(x_admin_secret)
    _require_label_admin(x_admin_role)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        if not await _labels_enabled(conn):
            raise HTTPException(status_code=503, detail=LABELS_UNAVAILABLE)
        if not await conn.fetchval("SELECT 1 FROM acp_shared.content_piece WHERE piece_id = $1::uuid", piece_id):
            raise HTTPException(status_code=404, detail="Piece not found")
        rows = await conn.fetch(_PIECE_LABELS_SQL, piece_id)
    labels = [_label_row(r) for r in rows]
    me = f"admin:{x_admin_user_id}" if x_admin_user_id else None
    return {"piece_id": piece_id, "labels": labels,
            "mine": next((x for x in labels if me and x["labelled_by"] == me), None),
            "choices": {"label": list(LABELS), "defect_classes": list(DEFECT_CLASSES),
                        "defect_levels": list(DEFECT_LEVELS)}}


@router.post("/pieces/{piece_id}/label")
async def set_piece_label(piece_id: str, body: PieceLabelBody, request: Request, x_admin_secret: str = Header(None),
                          x_admin_user_id: Optional[str] = Header(None), x_admin_role: Optional[str] = Header(None)):
    """Save the caller's label on one approved/held piece (AA-783 criteria: as_is / light / heavy /
    reject, per-class defects none/light/heavy, minutes to fix, reason). One row per piece and
    labeller: a second save overwrites the caller's own row. The sha256 of the text being labelled is
    stored, so a later admin edit shows as `text_changed_since_label`. 503 until migration 231."""
    verify_admin_secret(x_admin_secret)
    _require_label_admin(x_admin_role)
    if not x_admin_user_id:
        raise HTTPException(status_code=400, detail="No admin identity on the request — sign in again")
    if body.label not in LABELS:
        raise HTTPException(status_code=422, detail=f"label must be one of {', '.join(LABELS)}")
    bad = {k: v for k, v in body.defects.items() if k not in DEFECT_CLASSES or v not in DEFECT_LEVELS}
    if bad:
        raise HTTPException(status_code=422, detail=f"defects take {', '.join(DEFECT_CLASSES)} with a value in "
                                                    f"{', '.join(DEFECT_LEVELS)} (got {bad})")
    reason = (body.reason or "").strip() or None
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        if not await _labels_enabled(conn):
            raise HTTPException(status_code=503, detail=LABELS_UNAVAILABLE)
        status = await conn.fetchval("SELECT status FROM acp_shared.content_piece WHERE piece_id = $1::uuid", piece_id)
        if status is None:
            raise HTTPException(status_code=404, detail="Piece not found")
        if status not in _EDITABLE_STATUSES:
            raise HTTPException(status_code=409, detail=f"A {status} piece has no final text to label")
        await conn.execute(
            f"""
            INSERT INTO {_LABEL_TABLE} AS l (piece_id, labelled_by, label, defects, minutes_to_fix, reason,
                                             content_sha256, labelled_at)
            SELECT cp.piece_id, $2, $3, $4::jsonb, $5, $6, {_CONTENT_SHA_SQL}, now()
            FROM acp_shared.content_piece cp WHERE cp.piece_id = $1::uuid
            ON CONFLICT (piece_id, labelled_by) DO UPDATE SET
                label = EXCLUDED.label, defects = EXCLUDED.defects, minutes_to_fix = EXCLUDED.minutes_to_fix,
                reason = EXCLUDED.reason, content_sha256 = EXCLUDED.content_sha256, labelled_at = now()
            """, piece_id, f"admin:{x_admin_user_id}", body.label, json.dumps(body.defects), body.minutes_to_fix,
            reason)
        rows = await conn.fetch(_PIECE_LABELS_SQL, piece_id)
    labels = [_label_row(r) for r in rows]
    me = f"admin:{x_admin_user_id}"
    return {"piece_id": piece_id, "labels": labels, "mine": next((x for x in labels if x["labelled_by"] == me), None)}


# ── AA-923 WM-32: the same label on a T2 tour version and an A1 (S1) rewrite (acp_shared.content_label, CIS 315) ──

_SUBJECT_LABEL_TABLE = "acp_shared.content_label"
SUBJECT_LABELS_UNAVAILABLE = ("Labels are not available yet: migration 315 (acp_shared.content_label) has not been "
                              "applied on this database.")
# Statuses of a T2 version with no finished AI text to judge.
_T2_UNLABELLABLE_STATUSES = ("pending", "failed")
_A1_TEXT_SQL = ("concat_ws(E'\\n', g.aa_name, g.aa_subtitle, g.aa_summary, g.aa_description, g.aa_highlights::text, "
                "g.aa_itineraries, g.seo_title, g.seo_meta)")
# subject_type -> (the subject row: tenant, status, sha256 of its current text; "not found" detail)
_LABEL_SUBJECTS: dict[str, tuple[str, str]] = {
    "t2_version": (
        """SELECT v.tenant_id, v.status::text AS status,
                  encode(sha256(convert_to(COALESCE(v.rewritten_content::text, ''), 'UTF8')), 'hex') AS sha
           FROM gold_aa_internal.tenant_tour_versions v WHERE v.id = $1::uuid""",
        "Version not found"),
    "a1_content": (
        f"""SELECT g.tenant_id, g.status::text AS status,
                   encode(sha256(convert_to({_A1_TEXT_SQL}, 'UTF8')), 'hex') AS sha
            FROM silver_aa_internal.generated_content g WHERE g.id = $1::uuid""",
        "Rewrite not found"),
}
_SUBJECT_LABELS_SQL = f"""
    SELECT l.labelled_by, l.label, l.defects, l.minutes_to_fix, l.reason, l.labelled_at,
           (l.content_sha256 IS DISTINCT FROM $3) AS text_changed_since_label
    FROM {_SUBJECT_LABEL_TABLE} l
    WHERE l.subject_type = $1 AND l.subject_id = $2::uuid
    ORDER BY l.labelled_at DESC
"""


def _uuid_or_404(value: str, detail: str) -> str:
    try:
        return str(UUID(value))
    except (TypeError, ValueError):
        raise HTTPException(status_code=404, detail=detail)


async def _label_subject(conn, subject_type: str, subject_id: str):
    sql, not_found = _LABEL_SUBJECTS[subject_type]
    if not await conn.fetchval(f"SELECT to_regclass('{_SUBJECT_LABEL_TABLE}') IS NOT NULL"):
        raise HTTPException(status_code=503, detail=SUBJECT_LABELS_UNAVAILABLE)
    row = await conn.fetchrow(sql, _uuid_or_404(subject_id, not_found))
    if row is None:
        raise HTTPException(status_code=404, detail=not_found)
    return row


def _subject_labels_out(subject_type: str, subject_id: str, rows, me: Optional[str], subject) -> dict:
    labels = [_label_row(r) for r in rows]
    return {"subject_type": subject_type, "subject_id": subject_id, "status": subject["status"], "labels": labels,
            "mine": next((x for x in labels if me and x["labelled_by"] == me), None),
            "labellable": _labellable(subject_type, subject["status"]),
            "choices": {"label": list(LABELS), "defect_classes": list(DEFECT_CLASSES),
                        "defect_levels": list(DEFECT_LEVELS)}}


def _labellable(subject_type: str, status: Optional[str]) -> bool:
    return not (subject_type == "t2_version" and status in _T2_UNLABELLABLE_STATUSES)


async def _get_subject_label(request: Request, subject_type: str, subject_id: str, x_admin_secret: Optional[str],
                             x_admin_user_id: Optional[str], x_admin_role: Optional[str]) -> dict:
    verify_admin_secret(x_admin_secret)
    _require_label_admin(x_admin_role)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        subject = await _label_subject(conn, subject_type, subject_id)
        rows = await conn.fetch(_SUBJECT_LABELS_SQL, subject_type, subject_id, subject["sha"])
    me = f"admin:{x_admin_user_id}" if x_admin_user_id else None
    return _subject_labels_out(subject_type, subject_id, rows, me, subject)


async def _set_subject_label(request: Request, subject_type: str, subject_id: str, body: PieceLabelBody,
                             x_admin_secret: Optional[str], x_admin_user_id: Optional[str],
                             x_admin_role: Optional[str]) -> dict:
    """One row per subject and labeller (a second save overwrites the caller's own row), the AA-791 rules: AA-783
    criteria, defects per class, minutes to fix, reason, the sha256 of the text labelled."""
    verify_admin_secret(x_admin_secret)
    _require_label_admin(x_admin_role)
    if not x_admin_user_id:
        raise HTTPException(status_code=400, detail="No admin identity on the request — sign in again")
    if body.label not in LABELS:
        raise HTTPException(status_code=422, detail=f"label must be one of {', '.join(LABELS)}")
    bad = {k: v for k, v in body.defects.items() if k not in DEFECT_CLASSES or v not in DEFECT_LEVELS}
    if bad:
        raise HTTPException(status_code=422, detail=f"defects take {', '.join(DEFECT_CLASSES)} with a value in "
                                                    f"{', '.join(DEFECT_LEVELS)} (got {bad})")
    reason = (body.reason or "").strip() or None
    me = f"admin:{x_admin_user_id}"
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        subject = await _label_subject(conn, subject_type, subject_id)
        if not _labellable(subject_type, subject["status"]):
            raise HTTPException(status_code=409, detail=f"A {subject['status']} version has no finished text to label")
        await conn.execute(
            f"""
            INSERT INTO {_SUBJECT_LABEL_TABLE} AS l (subject_type, subject_id, tenant_id, labelled_by, label, defects,
                                                     minutes_to_fix, reason, content_sha256, labelled_at)
            VALUES ($1, $2::uuid, $3::uuid, $4, $5, $6::jsonb, $7, $8, $9, now())
            ON CONFLICT (subject_type, subject_id, labelled_by) DO UPDATE SET
                tenant_id = EXCLUDED.tenant_id, label = EXCLUDED.label, defects = EXCLUDED.defects,
                minutes_to_fix = EXCLUDED.minutes_to_fix, reason = EXCLUDED.reason,
                content_sha256 = EXCLUDED.content_sha256, labelled_at = now()
            """, subject_type, subject_id, subject["tenant_id"], me, body.label, json.dumps(body.defects),
            body.minutes_to_fix, reason, subject["sha"])
        rows = await conn.fetch(_SUBJECT_LABELS_SQL, subject_type, subject_id, subject["sha"])
    return _subject_labels_out(subject_type, subject_id, rows, me, subject)


@router.get("/tour-versions/{version_id}/label")
async def get_tour_version_label(version_id: str, request: Request, x_admin_secret: str = Header(None),
                                 x_admin_user_id: Optional[str] = Header(None),
                                 x_admin_role: Optional[str] = Header(None)):
    """AA-923 WM-32 — every human label on this T2 version (newest first) and the caller's own (`mine`).
    503 until migration 315 is applied."""
    return await _get_subject_label(request, "t2_version", version_id, x_admin_secret, x_admin_user_id, x_admin_role)


@router.post("/tour-versions/{version_id}/label")
async def set_tour_version_label(version_id: str, body: PieceLabelBody, request: Request,
                                 x_admin_secret: str = Header(None), x_admin_user_id: Optional[str] = Header(None),
                                 x_admin_role: Optional[str] = Header(None)):
    """AA-923 WM-32 — save the caller's label on one T2 version (not a pending / failed one: no finished text)."""
    return await _set_subject_label(request, "t2_version", version_id, body, x_admin_secret, x_admin_user_id,
                                    x_admin_role)


@router.get("/a1-content/{content_id}/label")
async def get_a1_content_label(content_id: str, request: Request, x_admin_secret: str = Header(None),
                               x_admin_user_id: Optional[str] = Header(None),
                               x_admin_role: Optional[str] = Header(None)):
    """AA-923 WM-32 — every human label on this A1 (S1) rewrite (a silver_aa_internal.generated_content row) and the
    caller's own. 503 until migration 315 is applied."""
    return await _get_subject_label(request, "a1_content", content_id, x_admin_secret, x_admin_user_id, x_admin_role)


@router.post("/a1-content/{content_id}/label")
async def set_a1_content_label(content_id: str, body: PieceLabelBody, request: Request,
                               x_admin_secret: str = Header(None), x_admin_user_id: Optional[str] = Header(None),
                               x_admin_role: Optional[str] = Header(None)):
    """AA-923 WM-32 — save the caller's label on one A1 rewrite (any status: every S1 output is writer output)."""
    return await _set_subject_label(request, "a1_content", content_id, body, x_admin_secret, x_admin_user_id,
                                    x_admin_role)


@router.get("/stats")
async def stats(request: Request, days: int = Query(30, ge=1, le=365), tenant_id: Optional[str] = None,
                x_admin_secret: str = Header(None)):
    """Per-gate runs / fails / blocking fails on final pieces, and per-tenant outcomes."""
    verify_admin_secret(x_admin_secret)
    params: list = [days]
    tenant_clause = ""
    if tenant_id:
        params.append(tenant_id)
        tenant_clause = "AND cp.tenant_id = $2::uuid"
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        tenant_clause += _scope_clause(await tenant_scope_filter(request, conn), "cp.tenant_id", params)   # AA-1035
        gates = await conn.fetch(
            f"""
            SELECT g->>'gate' AS gate, COALESCE(cp.channel, 'unknown') AS channel,
                   count(*) AS runs,
                   count(*) FILTER (WHERE (g->>'passed')::boolean = false) AS failed,
                   count(*) FILTER (WHERE (g->>'passed')::boolean = false
                                      AND COALESCE((g->>'blocking')::boolean, true)) AS blocking_failed
            FROM acp_shared.content_piece cp, jsonb_array_elements({_LEDGER}) g
            WHERE cp.created_at > now() - make_interval(days => $1) AND cp.status <> 'processing' {tenant_clause}
            GROUP BY 1, 2 ORDER BY failed DESC, gate
            """, *params)
        tenants = await conn.fetch(
            f"""
            SELECT t.name AS tenant_name, cp.tenant_id,
                   count(*) AS pieces,
                   count(*) FILTER (WHERE cp.status = 'approved') AS approved,
                   count(*) FILTER (WHERE cp.status = 'held') AS held,
                   count(*) FILTER (WHERE cp.status = 'failed') AS failed,
                   COALESCE(sum((SELECT sum(l.cost_usd) FROM shared.llm_call_log l WHERE l.job_id = cp.job_id)), 0)
                       AS cost_usd
            FROM acp_shared.content_piece cp JOIN shared.tenants t ON t.tenant_id = cp.tenant_id
            WHERE cp.created_at > now() - make_interval(days => $1) {tenant_clause}
            GROUP BY 1, 2 ORDER BY pieces DESC
            """, *params)
        # AA-1047 W1 (W0 review #1356): the failed F9_cta_fact entries, split by the classes the entry recorded
        # (f9_policy.classes) — a judge outage or TEXT_INTEGRITY is not a fidelity failure.
        f9_rows = await conn.fetch(
            f"""
            SELECT COALESCE(cp.channel, 'unknown') AS channel, g AS entry
            FROM acp_shared.content_piece cp, jsonb_array_elements({_LEDGER}) g
            WHERE cp.created_at > now() - make_interval(days => $1) AND cp.status <> 'processing' {tenant_clause}
              AND g->>'gate' = '{qr.F9_CTA_FACT}' AND (g->>'passed')::boolean = false
            """, *params)
    gate_rows = [_row(r) for r in gates]
    split = f9_stats_split([(r["channel"], _j(r["entry"])) for r in f9_rows])
    for g in gate_rows:
        if g.get("gate") == qr.F9_CTA_FACT:
            g.update(split["by_channel"].get(g.get("channel"), {}))
    return {"days": days, "gates": gate_rows, "tenants": [_row(r) for r in tenants],
            "f9_classes": split["classes"]}


# The F9 classes that are not a fidelity failure of the text (f9_policy): no verdict, or a broken sentence.
_F9_NOT_FIDELITY = frozenset({f9_policy.JUDGE_UNAVAILABLE, f9_policy.TEXT_INTEGRITY})


def f9_stats_split(entries: list[tuple[str, Any]]) -> dict:
    """AA-1047 W1: /stats' view of the failed F9_cta_fact entries. Per channel, ``failed`` / ``blocking_failed``
    count only the entries with a class other than a judge outage or TEXT_INTEGRITY (the content failures);
    ``failed_judge_unavailable`` / ``failed_text_integrity`` count the rest (an entry with both counts in both);
    ``classes`` sums every class over the window ({channel: {class: n}})."""
    by_channel: dict[str, dict] = {}
    classes: dict[str, dict[str, int]] = {}
    for channel, g in entries:
        if not isinstance(g, dict):
            continue
        cls = f9_policy.entry_classes(g)
        row = by_channel.setdefault(channel, {"failed": 0, "blocking_failed": 0, "failed_judge_unavailable": 0,
                                              "failed_text_integrity": 0})
        if set(cls) - _F9_NOT_FIDELITY or not cls:
            row["failed"] += 1
            row["blocking_failed"] += 1 if g.get("blocking", True) else 0
        if f9_policy.JUDGE_UNAVAILABLE in cls:
            row["failed_judge_unavailable"] += 1
        if f9_policy.TEXT_INTEGRITY in cls:
            row["failed_text_integrity"] += 1
        ch = classes.setdefault(channel, {})
        for k, n in cls.items():
            ch[k] = ch.get(k, 0) + int(n)
    return {"by_channel": by_channel, "classes": classes}


# ── T2 tenant tour versions ────────────────────────────────────────────────────────────────────

# AA-795: the list's view of tenant_tour_versions.judge_breakdown (CIS 300): the axis that set the score and how many
# brand claims of the saved text the source does not support (NULL = no breakdown / check not run).
_JUDGE_LIST_COLUMNS = """ttv.judge_breakdown->>'binding' AS judge_binding,
                   CASE WHEN jsonb_typeof(ttv.judge_breakdown->'brand_claims'->'unsupported') = 'array'
                        THEN jsonb_array_length(ttv.judge_breakdown->'brand_claims'->'unsupported') END
                       AS brand_claims_flagged"""


@router.get("/tour-versions")
async def list_tour_versions(
    request: Request,
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    tenant_id: Optional[str] = None, status: Optional[str] = None, q: Optional[str] = None,
    sort: str = "created_at", sort_dir: str = "desc",
    x_admin_secret: str = Header(None),
):
    """Every tenant's T2 tour versions with the scores and QA state the tenant no longer sees."""
    verify_admin_secret(x_admin_secret)
    where, params = ["true"], []
    if tenant_id:
        params.append(tenant_id)
        where.append(f"ttv.tenant_id = ${len(params)}::uuid")
    if status:
        params.append(status)
        where.append(f"ttv.status = ${len(params)}")
    if q:
        params.append(f"%{q}%")
        where.append(f"pt.aa_name ILIKE ${len(params)}")
    order = _VERSION_SORTS.get(sort, "ttv.created_at")
    direction = "ASC" if sort_dir == "asc" else "DESC"
    base = """
        FROM gold_aa_internal.tenant_tour_versions ttv
        JOIN shared.tenants t ON t.tenant_id = ttv.tenant_id
        JOIN gold_aa_internal.published_tours pt ON pt.id = ttv.published_tour_id
    """
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        w = " AND ".join(where) + _scope_clause(await tenant_scope_filter(request, conn), "ttv.tenant_id",
                                                params)   # AA-1035
        total = await conn.fetchval(f"SELECT count(*) {base} WHERE {w}", *params)
        rows = await conn.fetch(
            f"""
            SELECT ttv.id, ttv.tenant_id, t.name AS tenant_name, pt.aa_name AS tour_name, ttv.version_number,
                   ttv.status, ttv.quality_score, ttv.qa_status, ttv.qa_auto_passed, ttv.qa_repair_count,
                   ttv.edit_source, ttv.created_at, ttv.job_id,
                   {_JUDGE_LIST_COLUMNS},
                   COALESCE((SELECT sum(l.cost_usd) FROM shared.llm_call_log l WHERE l.job_id = ttv.job_id), 0)
                       AS cost_usd,
                   (SELECT count(*) FROM silver_aa_internal.review_queue rq
                    WHERE rq.tenant_tour_version_id = ttv.id) AS escalations
            {base}
            WHERE {w}
            ORDER BY {order} {direction} NULLS LAST, ttv.id
            LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
            """, *params, limit, offset)
    return {"data": [_row(r) for r in rows], "total": total, "limit": limit, "offset": offset}


# ── AA-802: silent correction of a T2 tour version (admin only) ────────────────────────────────
#
# AA-770: the tenant always receives the T2 rewrite; a low score (needs_review) or a T3 escalation
# is admin-only. An admin fixes a sentence of a version the tenant has not decided on yet, and the
# tenant's copy changes silently: the row is updated IN PLACE (same id, version_number, status,
# edit_source, edited_at), so the tenant sees no new version, no "edited" mark and no flag. The
# version history is the audit row (sentence before/after plus the whole section before/after).
# A new tenant_tour_versions row was rejected: it counts as a rewrite in the tenant's monthly quota
# (v_tenant_monthly_usage counts distinct ttv.id), shows up in the tenant's version list, and moves
# the version id the portal has open.

_T2_EDITABLE_STATUSES = ("ai_generated", "needs_review")  # finished AI text, no tenant decision yet
_T2_TEXT_FIELDS = ("subtitle", "summary", "highlights", "itineraries")  # T3's gated prose fields
_T2_SOURCE_COLUMNS = ("aa_name", "aa_subtitle", "aa_summary", "aa_description", "aa_highlights",
                      "aa_itineraries", "seo_title", "seo_meta", "country", "duration")

_VERSION_DETAIL_SQL = """
    SELECT ttv.id, ttv.tenant_id, ttv.published_tour_id, t.name AS tenant_name, pt.aa_name AS tour_name,
           ttv.version_number, ttv.status, ttv.quality_score, ttv.qa_status, ttv.qa_auto_passed,
           ttv.qa_repair_count, ttv.qa_checked_at, ttv.rewritten_content, ttv.edit_source, ttv.created_at,
           ttv.job_id, ttv.judge_breakdown,
           (SELECT max(v2.version_number) FROM gold_aa_internal.tenant_tour_versions v2
            WHERE v2.tenant_id = ttv.tenant_id AND v2.published_tour_id = ttv.published_tour_id
              AND v2.status <> 'failed')  -- a failed rewrite has no text: the older one stays the copy
               AS latest_version_number,
           (SELECT max(al.created_at) FROM acp_shared.audit_log al
            WHERE al.resource_type = 'tenant_tour_version' AND al.resource_id = ttv.id::text
              AND al.action = 'tenant_tour_version.exported') AS exported_at,
           pt.aa_name, pt.aa_subtitle, pt.aa_summary, pt.aa_description, pt.aa_highlights, pt.aa_itineraries,
           pt.seo_title, pt.seo_meta, rt.country, rt.duration
    FROM gold_aa_internal.tenant_tour_versions ttv
    JOIN shared.tenants t ON t.tenant_id = ttv.tenant_id
    JOIN gold_aa_internal.published_tours pt ON pt.id = ttv.published_tour_id
    LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
    WHERE ttv.id = $1::uuid
"""

# The write targets the tenant's row by id AND tenant_id AND a still-editable status. An UPDATE
# that touches 0 rows (the tenant approved meanwhile, or a future FORCE RLS hides the row from the
# admin role, D2) is a 409, never a silent success.
_VERSION_UPDATE_SQL = """
    UPDATE gold_aa_internal.tenant_tour_versions SET rewritten_content = $3::jsonb,
        -- AA-1047 W1: the REPORT-mode final contract of this exit (admin-only; NULL $5 keeps the old record)
        judge_breakdown = CASE WHEN $5::jsonb IS NULL THEN judge_breakdown
                               ELSE COALESCE(judge_breakdown, '{}'::jsonb)
                                    || jsonb_build_object('final_contract', $5::jsonb)
                          END
    WHERE id = $1::uuid AND tenant_id = $2::uuid AND status = ANY($4::text[])
"""


# A T9 admin sentence apply: the text and the exit's contract record (writer_input.final_contract only: the writer's
# own keys, its lineage among them (AA-1052), stay; a piece without writer_input keeps NULL).
_PIECE_UPDATE_SQL = (
    "UPDATE acp_shared.content_piece SET content_text = $2,"
    " writer_input = CASE WHEN writer_input IS NULL OR $3::jsonb IS NULL THEN writer_input"
    " ELSE jsonb_set(writer_input, '{final_contract}', $3::jsonb) END"
    " WHERE piece_id = $1::uuid")


def _t2_contract_record(new_rc: dict, tour: dict, structural: list, row) -> Optional[dict]:
    """AA-1047 W1: the REPORT-mode final contract of an admin sentence apply on a T2 version (recorded in
    judge_breakdown.final_contract, never blocks). None on an error (logged)."""
    try:
        inp = final_contract.T2Input(content=new_rc, master=tour, structural_issues=list(structural or []))
        record = final_contract.check_t2(inp, exit="admin_sentence_apply", actual=row["status"]).record()
        record = final_contract.stamp_stored(record, final_contract.tour_text_sha(new_rc))
        final_contract.log_record(record, version_id=str(row["id"]))
        return record
    except Exception as exc:  # noqa: BLE001 — report mode never fails the edit
        logger.warning("final_contract_failed", workflow="t2", exit="admin_sentence_apply",
                       error_type=type(exc).__name__, error=str(exc)[:300])
        return None


def _t9_contract_record(new_text: str, row, wi: dict) -> Optional[dict]:
    """AA-1047 W1: the REPORT-mode final contract of an admin sentence apply on a T9 piece (recorded in
    writer_input.final_contract, never blocks). None on an error (logged)."""
    def get(key):
        try:
            return row[key]
        except (KeyError, IndexError, TypeError):
            return None
    try:
        ledger = _j(get("gate_ledger"))
        inp = final_contract.T9Input(content_text=new_text, channel=get("channel"), cta=(wi or {}).get("cta"),
                                     seo_title=get("seo_title"), meta_description=get("meta_description"),
                                     slug=get("slug"), gate_ledger=ledger if isinstance(ledger, list) else [],
                                     held_reason=get("held_reason"))
        record = final_contract.check_t9(inp, exit="admin_sentence_apply", actual=get("status")).record()
        record = final_contract.stamp_stored(record, final_contract.text_sha(new_text))
        final_contract.log_record(record)
        return record
    except Exception as exc:  # noqa: BLE001 — report mode never fails the edit
        logger.warning("final_contract_failed", workflow="t9", exit="admin_sentence_apply",
                       error_type=type(exc).__name__, error=str(exc)[:300])
        return None


def t2_edit_block(status: Optional[str], version_number: Optional[int],
                  latest_version_number: Optional[int], edit_source: Optional[str] = None) -> Optional[str]:
    """Why an admin may NOT correct this version in place (None = editable). Only finished AI text
    the tenant has not approved / rejected, and only the tenant's latest version of the tour (an
    older one is no longer the copy the tenant works from). A tenant's own inline edit is a new
    `pending` version with edit_source 'tenant_edit' (v1_tours.update_version): their words, never
    corrected by an admin."""
    if edit_source == "tenant_edit":
        return "The tenant wrote this version themselves (inline edit), so an admin edit is not applied."
    if status not in _T2_EDITABLE_STATUSES:
        if status in ("approved", "rejected"):
            return f"The tenant {status} this version, so it is theirs now; an admin edit is not applied."
        return f"A {status} version has no finished text to correct."
    if latest_version_number and version_number is not None and version_number < latest_version_number:
        return (f"The tenant has a newer version (v{latest_version_number}) of this tour; "
                "correct that one instead.")
    return None


def _rewritten(row) -> dict:
    rc = _j(row["rewritten_content"])
    return rc if isinstance(rc, dict) else {}


def t2_sections(rc: dict) -> list[dict]:
    """The prose a tenant reads in a version, one entry per text an admin can edit: subtitle,
    summary, itineraries (strings) and each highlight (`index` into the list). Each carries its
    sentences with code-point offsets into that text. Other shapes (an itinerary stored as a list
    of day objects) are left out: not editable here."""
    out: list[dict] = []
    for field in _T2_TEXT_FIELDS:
        value = rc.get(field)
        if field == "highlights" and isinstance(value, list):
            texts = [(i, v) for i, v in enumerate(value) if isinstance(v, str) and v.strip()]
        elif isinstance(value, str) and value.strip():
            texts = [(None, value)]
        else:
            texts = []
        for index, text in texts:
            sentences = []
            for sp in hygiene.sentence_spans(text):
                if sp["kind"] in ("heading", "hashtags") or not sp["clean"]:
                    continue
                sentences.append({"start": sp["start"], "end": sp["end"], "text": sp["text"],
                                  "sentence": sp["clean"], "key": _sentence_key(f"{field}:{index}:{sp['clean']}"),
                                  "problems": []})
            out.append({"field": field, "index": index, "text": text, "sentences": sentences})
    return out


def _t2_pack(pack_or_words) -> dict:
    """A brand pack, or (the pre-AA-800 call shape) just the tenant's forbidden words."""
    if isinstance(pack_or_words, dict):
        return pack_or_words
    return {"forbidden_words": list(pack_or_words or [])}


def t2_flag(sections: list[dict], tour: dict, pack_or_words) -> list[dict]:
    """Mark each sentence with what T3 would flag on it NOW (deterministic, no LLM): a number the
    source tour lacks (`find_novel_numeric_claims`, T3's own reading), a service-level claim the source
    does not support (AA-800) and a forbidden word. Candidates only: T3's Jev step may have cleared a
    number. Returns the flagged sentences (the drawer's Cut / Rewrite / Edit list).

    AA-800: the forbidden words are the tenant's layered list, the same one T3 validates with
    (signature_vocabulary.tenant_blocked_words): its signature words are not flagged, and the stock
    superlatives only when the version holds more than one."""
    from services.acp_shared.signature_vocabulary import service_level_claims, tenant_blocked_words
    from services.content_generation.forbidden_words import has_word
    source_texts = [str(v) for v in tour.values() if v]
    whole = "\n".join(sec["text"] for sec in sections)
    words = tenant_blocked_words(_t2_pack(pack_or_words), whole)
    flagged = []
    for sec in sections:
        for s in sec["sentences"]:
            novel = find_novel_numeric_claims(s["sentence"], source_texts)
            if novel:
                s["problems"].append({"gate": qr.T3_GROUNDING, "blocking": True,
                                      "problem": f"number(s) {novel} not in the source tour"})
            claims = [c["phrase"] for c in service_level_claims(s["sentence"], *source_texts)]
            if claims:
                s["problems"].append({"gate": qr.T3_GROUNDING, "blocking": True,
                                      "problem": f"service claim(s) {claims} not in the source tour"})
            hits = [w for w in words if has_word(s["sentence"], w)]
            if hits:
                s["problems"].append({"gate": qr.T2_FORBIDDEN_WORD, "blocking": True,
                                      "problem": f"forbidden word(s): {', '.join(hits)}"})
            if s["problems"]:
                gates = list(dict.fromkeys(p["gate"] for p in s["problems"]))
                flagged.append({**s, "field": sec["field"], "index": sec["index"], "gates": gates,
                                "blocking": True, "suggested_reason": suggested_reason(gates[0])})  # AA-916
    return flagged


def t2_check_replacement(replacement: str, tour: dict, pack: dict, field_text: str,
                         span: tuple[int, int]) -> list[dict]:
    """The deterministic checks on an admin's (or the model's) sentence for a T2 version, same shape
    as `sentence_repair.check_replacement` (which runs first, against the source tour): F1 / F2 /
    brand-forbidden / F11 / a near-verbatim neighbour block. On top, T2's own rules block: a number
    T3's plain reading finds outside the source, and a word on the tenant's layered forbidden list
    (AA-800: platform truth, undeclared positioning words; a second stock superlative is caught by the
    whole-version T3 check at apply time)."""
    from services.acp_shared.signature_vocabulary import service_level_claims, tenant_blocked_words
    from services.content_generation.forbidden_words import has_word
    source_texts = [str(v) for v in tour.values() if v]
    checks = sentence_repair.check_replacement(replacement, "\n".join(source_texts), pack,
                                               text=field_text, span=span)
    sentence = " ".join((replacement or "").split())
    if not sentence:
        return checks
    novel = find_novel_numeric_claims(sentence, source_texts)
    if novel and not any(c["gate"] == qr.F1_GROUNDING for c in checks):
        checks.append({"gate": qr.T3_GROUNDING, "blocking": True,
                       "violations": [f"number(s) {novel} not in the source tour"]})
    claims = [c["phrase"] for c in service_level_claims(sentence, *source_texts)]
    if claims:
        checks.append({"gate": qr.T3_GROUNDING, "blocking": True,
                       "violations": [f"service claim(s) {claims} not in the source tour"]})
    hits = [w for w in tenant_blocked_words({**(pack or {}), "forbidden_words": []}) if has_word(sentence, w)]
    if hits:
        checks.append({"gate": qr.T2_FORBIDDEN_WORD, "blocking": True,
                       "violations": [f"forbidden word(s): {', '.join(hits)}"]})
    return checks


def _t2_field_text(rc: dict, field: str, index: Optional[int]) -> str:
    if field not in _T2_TEXT_FIELDS:
        raise HTTPException(status_code=422, detail=f"field must be one of {', '.join(_T2_TEXT_FIELDS)}")
    value = rc.get(field)
    if field == "highlights" and isinstance(value, list):
        if index is None or index >= len(value) or not isinstance(value[index], str):
            raise HTTPException(status_code=409,
                                detail="The version changed since it was loaded — reload and try again")
        return value[index]
    if index is not None or not isinstance(value, str):
        raise HTTPException(status_code=422, detail=f"The {field} of this version cannot be edited here")
    return value


def _t2_with_field(rc: dict, field: str, index: Optional[int], new_text: str) -> dict:
    out = dict(rc)
    if field == "highlights" and isinstance(rc.get(field), list):
        items = list(rc[field])
        if new_text.strip():
            items[index] = new_text
        else:
            del items[index]  # a cut that empties a highlight drops the item
        out[field] = items
    else:
        out[field] = new_text
    return out


async def _load_version_detail(conn, version_id: str) -> dict:
    """GET /tour-versions/{id} and the apply response share this one read."""
    from services.jobs.t2_rewrite_job import source_tour_dict
    row = await conn.fetchrow(_VERSION_DETAIL_SQL, version_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Version not found")
    reviews = await conn.fetch(
        """
        SELECT failure_summary, escalate_detail, review_status, created_at
        FROM silver_aa_internal.review_queue WHERE tenant_tour_version_id = $1::uuid ORDER BY created_at
        """, version_id)
    cost_rows = await conn.fetch(
        """
        SELECT stage, role, count(*) AS calls, sum(cost_usd) AS cost_usd
        FROM shared.llm_call_log WHERE job_id = $1 GROUP BY stage, role ORDER BY sum(cost_usd) DESC NULLS LAST
        """, row["job_id"]) if row["job_id"] else []
    edits = await conn.fetch(_ADMIN_EDITS_SQL, str(row["tenant_id"]), str(row["id"]),
                             AdminAuditAction.TOUR_SENTENCE_PREFIX + "%", "tenant_tour_version")
    pack = await fetch_brand_pack_conn(conn, row["tenant_id"])
    rc = _rewritten(row)
    sections = t2_sections(rc)
    out = {k: v for k, v in _row(row).items() if k not in _T2_SOURCE_COLUMNS}
    out["rewritten_content"] = rc or _j(row["rewritten_content"])
    out["reviews"] = [_row(r) for r in reviews]
    out["cost_by_stage"] = [_row(r) for r in cost_rows]
    out["flagged_sentences"] = t2_flag(sections, source_tour_dict(row), pack)
    out["sections"] = sections
    out["admin_edits"] = await wm.with_signal_texts(
        conn, [{**_row(r), "details": _j(r["details"]) or {}} for r in edits], row["tenant_id"])  # AA-916
    block = t2_edit_block(row["status"], row["version_number"], row["latest_version_number"], row["edit_source"])
    out["editable"], out["edit_block_reason"] = block is None, block
    out["tenant_copy"] = tenant_copy_state(None, row["exported_at"], [r["created_at"] for r in edits])
    return out


@router.get("/tour-versions/{version_id}")
async def get_tour_version(version_id: str, request: Request, x_admin_secret: str = Header(None)):
    """One T2 version for the admin: scores / QA / escalations / cost (never shown to the tenant),
    plus (AA-802) its editable sections, the sentences T3 would flag now, the admin edit history,
    whether it can be corrected in place and whether the tenant already downloaded a copy."""
    verify_admin_secret(x_admin_secret)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        await _require_in_scope(request, conn, _VERSION_TENANT_SQL, version_id, "Version not found")   # AA-1035
        return await _load_version_detail(conn, version_id)


class TourSentenceSuggestBody(SentenceSuggestBody):
    field: str = Field(max_length=40)
    index: Optional[int] = Field(None, ge=0)  # the highlight's position; None for a text field


class TourSentenceApplyBody(SentenceApplyBody):
    field: str = Field(max_length=40)
    index: Optional[int] = Field(None, ge=0)


_TOUR_ACTION_BY_MODE = {"cut": AdminAuditAction.TOUR_SENTENCE_CUT,
                        "rewrite": AdminAuditAction.TOUR_SENTENCE_REWRITTEN,
                        "manual": AdminAuditAction.TOUR_SENTENCE_EDITED}


@router.post("/tour-versions/{version_id}/sentences/suggest")
async def suggest_tour_sentence(version_id: str, body: TourSentenceSuggestBody, request: Request,
                                x_admin_secret: str = Header(None), x_admin_role: Optional[str] = Header(None)):
    """AA-802 — a proposed rewrite of one sentence of a T2 version: ONE call on the cheap
    `t9_repair` stage (mode `admin_suggest_tour`, logged to llm_call_log with the tenant), with the
    source tour as SOURCE. Nothing is saved; the suggestion goes through the checks /apply runs."""
    verify_admin_secret(x_admin_secret)
    _require_admin_role(x_admin_role)
    from services.content_generation.grounding import source_text
    from services.jobs.t2_rewrite_job import source_tour_dict
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        row = await conn.fetchrow(_VERSION_DETAIL_SQL, version_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Version not found")
        pack = await fetch_brand_pack_conn(conn, row["tenant_id"])
    field_text = _t2_field_text(_rewritten(row), body.field, body.index)
    start, end = _resolve(field_text, body.start, body.end, body.text)
    sentence = _plain(field_text[start:end])
    problem = body.problem.strip() or "The editor wants this sentence rewritten."
    if body.note and body.note.strip():
        problem += f" Editor note: {body.note.strip()}"
    tour = source_tour_dict(row)
    seed = source_text(tour)
    if pack.get("brand_name"):
        seed = f"BRAND: {pack['brand_name']}\n\n{seed}"
    try:
        reps, cost, model = await asyncio.to_thread(
            repair_sentences_detailed,
            sentences=[{"sentence": sentence, "problem": problem,
                        "context": sentence_repair.neighbours(field_text, {"start": start, "end": end})}],
            content_seed=seed, facts_text=None, channel="tour", tenant_id=str(row["tenant_id"]),
            angle_gate_request_id=None, stage=_SUGGEST_STAGE, mode="admin_suggest_tour", attempt=None,
            content_piece_id=None, max_tokens=_SUGGEST_MAX_TOKENS,
        )
    except SentenceRepairError as e:
        raise HTTPException(status_code=502, detail=f"The model reply could not be read: {str(e)[:200]}")
    replacement = sentence_repair.sanitize_replacement(reps[0], None)
    return {"field": body.field, "index": body.index, "start": start, "end": end, "sentence": sentence,
            "replacement": replacement,
            "checks": t2_check_replacement(replacement, tour, pack, field_text, (start, end)),
            "model": model, "cost_usd": cost}


@router.post("/tour-versions/{version_id}/sentences/apply")
async def apply_tour_sentence(version_id: str, body: TourSentenceApplyBody, request: Request,
                              x_admin_secret: str = Header(None), x_admin_user_id: Optional[str] = Header(None),
                              x_admin_role: Optional[str] = Header(None)):
    """AA-802 — cut one sentence of a T2 version, or put a replacement in its place, in the
    tenant's copy (silent correction). Deterministic, no LLM. In one transaction: lock the row,
    refuse unless `t2_edit_block` allows it, resolve the span in the section (409 when it moved
    ambiguously), run `t2_check_replacement` (422 on a blocking hit; F12/F13 hits are warnings),
    splice + tidy, refuse an emptied text section and anything that adds a T3 hard code
    (validate_node: forbidden word, missing field…), UPDATE the row by id + tenant_id + editable
    status (0 rows → 409) and write the audit row. Returns the refreshed detail + `warnings`."""
    verify_admin_secret(x_admin_secret)
    _require_admin_role(x_admin_role)
    _refuse_e2e_mode(request, body.mode)
    from services.acp_produce.tenant_pipeline import _t3_structural_issues
    from services.jobs.t2_rewrite_job import brand_rules_from_pack, source_tour_dict
    if body.mode not in _TOUR_ACTION_BY_MODE:
        raise HTTPException(status_code=422, detail="mode must be cut, rewrite or manual")
    replacement = body.replacement.strip()
    if body.mode == "cut":
        replacement = ""
    elif not replacement:
        raise HTTPException(status_code=422, detail="An empty replacement is a cut — use mode 'cut'")
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(_VERSION_DETAIL_SQL + "    FOR UPDATE OF ttv\n", version_id)
            if row is None:
                raise HTTPException(status_code=404, detail="Version not found")
            block = t2_edit_block(row["status"], row["version_number"], row["latest_version_number"],
                          row["edit_source"])
            if block:
                raise HTTPException(status_code=409, detail=block)
            rc = _rewritten(row)
            old_text = _t2_field_text(rc, body.field, body.index)
            start, end = _resolve(old_text, body.start, body.end, body.text)
            replacement = sentence_repair.sanitize_replacement(replacement, None)
            if body.mode != "cut" and not replacement:
                raise HTTPException(status_code=422, detail="The replacement is empty once cleaned — use mode 'cut'")
            pack = await fetch_brand_pack_conn(conn, row["tenant_id"])
            tour = source_tour_dict(row)
            warnings: list[dict] = []
            if replacement:
                checks = t2_check_replacement(replacement, tour, pack, old_text, (start, end))
                failed = [c for c in checks if c["blocking"]]
                warnings = [c for c in checks if not c["blocking"]]
                if failed:
                    detail = "; ".join(f"{f['gate']}: {' | '.join(f['violations'])}" for f in failed)
                    raise HTTPException(status_code=422, detail=f"The new sentence fails a check — {detail}")
            new_text = sentence_repair.apply_edit(old_text, start, end, replacement)
            if body.field != "highlights" and not new_text.strip():
                raise HTTPException(status_code=422, detail=f"This would leave the {body.field} empty")
            new_rc = _t2_with_field(rc, body.field, body.index, new_text)
            if body.field == "highlights" and not new_rc.get("highlights"):
                raise HTTPException(status_code=422, detail="This would leave the tour with no highlights")
            broken = text_integrity.edit_findings(old_text, new_text, None, pack.get("brand_name"))
            if broken:
                warnings.append({"gate": qr.F13_REPEAT, "violations": broken, "blocking": False})
            rules = brand_rules_from_pack(pack)  # AA-800: T3 reads the signature words too
            added = sorted(set(_t3_structural_issues(new_rc, tour, rules))
                           - set(_t3_structural_issues(rc, tour, rules)))
            if added:
                raise HTTPException(status_code=422, detail=f"This edit adds a T3 problem — {', '.join(added)}")
            # AA-1047 W1 (root ADR 0020 "one exit"): the edited version through the REPORT-mode final contract
            contract = _t2_contract_record(new_rc, tour, _t3_structural_issues(new_rc, tour, rules), row)
            res = await conn.execute(_VERSION_UPDATE_SQL, version_id, str(row["tenant_id"]),
                                     json.dumps(new_rc), list(_T2_EDITABLE_STATUSES),
                                     json.dumps(contract, default=str) if contract is not None else None)
            if not str(res).endswith(" 1"):
                raise HTTPException(status_code=409, detail="The version was not updated (it changed or is no "
                                                            "longer editable) — reload and try again")
            # AA-916 WM-06 — the sentence before / after as a writing signal of the T2 writer (tenant text:
            # scope tenant), same transaction.
            scope, owner = wm.scope_for_tenant(row["tenant_id"])
            sentence = old_text[start:end]
            ref = await wm.record_writer_feedback(
                conn, writer="t2", scope=scope, tenant_id=owner, channel="tour", field=body.field,
                locator={"field": body.field, "index": body.index, "start": start, "end": end},
                before_text=sentence, after_text=replacement, gate=body.gate, problem=body.problem,
                reason_code=body.reason_code, action=_SIGNAL_ACTION_BY_MODE[body.mode], actor_type="admin",
                actor_id=wm.admin_actor_id(x_admin_user_id), source_table="tenant_tour_version",
                source_id=str(row["id"]))
            # ADR 0010 decision 11: the version history keeps hashes of the section and of the whole version
            # before / after (AA-802 kept their text; that is tenant text, which only deletable tables hold).
            await write_audit_log(
                conn, tenant_id=str(row["tenant_id"]), actor=f"admin:{x_admin_user_id or 'unknown'}",
                action=_TOUR_ACTION_BY_MODE[body.mode], resource_type="tenant_tour_version",
                resource_id=str(row["id"]),  # canonical form: the detail reads by ttv.id::text
                details={"field": body.field, "index": body.index, "start": start, "end": end,
                         **_sentence_audit(body, ref, warnings),
                         "version_number": row["version_number"], "status": row["status"],
                         "section_before_sha256": wm.text_sha256(old_text),
                         "section_after_sha256": wm.text_sha256(new_text),
                         "content_before_sha256": wm.text_sha256(json.dumps(rc, sort_keys=True)),
                         "content_after_sha256": wm.text_sha256(json.dumps(new_rc, sort_keys=True)),
                         "exported": row["exported_at"] is not None},
            )
        detail = await _load_version_detail(conn, version_id)
    if body.reason_code == FACT_NOT_IN_SOURCE:
        await _record_fact_not_in_source(pool, tour, sentence, ref, x_admin_user_id)
    return {**detail, "warnings": warnings}


async def _record_fact_not_in_source(pool, tour: dict, sentence: str, ref: "wm.SignalRef",
                                     admin_id: Optional[str]) -> int:
    """AA-916 WM-06 — the admin says this T2 sentence states a fact the source does not have: truth=false on
    the Jev question T3 asks about it (`a1_claim_supported`, the subject key of tenant_pipeline.t3_jev_clear:
    the whole source tour + the sentence). After the edit committed, on the pool: record_outcome is best-effort
    and returns the rows it labelled (0 when T3 never asked Jev about this sentence)."""
    from services.acp_produce.tenant_pipeline import T3_JEV_Q
    from services.content_generation.grounding import source_text, subject_key
    from shared.llm_client.decide import record_outcome
    source = source_text(tour or {})
    if not source or not sentence.strip():
        return 0
    try:
        by = str(UUID(admin_id)) if admin_id else None
    except ValueError:
        by = None
    key = subject_key(source, sentence.strip())
    rows = await record_outcome(pool, T3_JEV_Q, key, truth=False,
                                source="admin_reason_fact_not_in_source", ref=ref.signal_id, by=by)
    if rows:
        logger.info("aa916_fact_not_in_source_outcome", signal_id=ref.signal_id, rows=rows)
    else:
        # T3 never asked Jev about this sentence (Jev off for the tenant, or a hit T3 never had), or the key drifted
        # from T3's (segmentation / source dict): the admin's truth=false labelled nothing. Visible, not silent.
        logger.warning("aa916_fact_not_in_source_unlabelled", signal_id=ref.signal_id, subject_key=key)
    return rows


# ── Place cards (AA-772) ───────────────────────────────────────────────────────────────────────

@router.get("/place-cards")
async def list_place_cards(
    request: Request, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    status: Optional[str] = None, q: Optional[str] = None, x_admin_secret: str = Header(None),
):
    verify_admin_secret(x_admin_secret)
    w, params = place_card_list.list_filter(status, q)   # AA-1156: the My work tile counts with the same filter
    pool = request.app.state.pool
    async with pool.acquire() as conn:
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
    return {"data": [_row(r) for r in rows], "total": total, "limit": limit, "offset": offset}


class PlaceCardVerdict(BaseModel):
    status: str  # verified | rejected | auto_checked
    # AA-1402 part B: a verdict on a card of the weekly sample names the sample (the place_card_sample job id); the
    # stratum is read from the sample, never sent. error_kind (identity | fact) only on a reject of a sampled card.
    sample_id: Optional[str] = None
    error_kind: Optional[str] = None


@router.get("/place-cards/duplicates")
async def list_place_card_duplicates(request: Request, x_admin_secret: str = Header(None)):
    """S234 — candidate duplicate clusters (same country + same core name, whole-word name
    containment, or an alias), for the admin to merge by hand. Never merged automatically:
    'Punakha' and 'Punakha Dzong' are two places."""
    verify_admin_secret(x_admin_secret)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        cards = await conn.fetch(
            """
            SELECT pc.card_id, pc.display_name, pc.locality, pc.region, pc.country, pc.status, pc.facts,
                   pc.cost_usd, pc.created_at,
                   (SELECT count(*) FROM acp_shared.atom_place_card a WHERE a.card_id = pc.card_id) AS atoms
            FROM acp_shared.place_card pc
            ORDER BY pc.country, pc.display_name, pc.created_at
            """)
        aliases = await conn.fetch("SELECT alias_norm, country_norm, card_id FROM acp_shared.place_card_alias")
    rows = [_row(c) for c in cards]
    for r in rows:
        r["facts"] = len(r.get("facts") or [])
    clusters = place_cards.duplicate_clusters(rows, [dict(a) for a in aliases])
    return {"data": clusters, "total": len(clusters)}


@router.patch("/place-cards/{card_id}")
async def set_place_card_status(card_id: str, body: PlaceCardVerdict, request: Request,
                                x_admin_secret: str = Header(None),
                                x_admin_user_id: Optional[str] = Header(None)):
    verify_admin_secret(x_admin_secret)
    if body.status not in ("verified", "rejected", "auto_checked"):
        raise HTTPException(status_code=422, detail="status must be verified, rejected or auto_checked")
    sample_id = _sample_verdict_fields(body)
    pool = request.app.state.pool
    actor = x_admin_user_id or "admin"
    async with pool.acquire() as conn, conn.transaction():
        sampled = None
        if sample_id is not None:
            sampled = await place_card_sample.member(conn, sample_id, card_id)
            if sampled is None:
                raise HTTPException(status_code=422, detail="This card is not in that weekly sample")
        row = await conn.fetchrow(
            """
            UPDATE acp_shared.place_card
            SET status = $2, verified_by = $3, verified_at = CASE WHEN $2 = 'auto_checked' THEN NULL ELSE now() END,
                updated_at = now()
            WHERE card_id = $1::uuid
            RETURNING card_id, status, verified_by, verified_at, display_name, country, now() AS changed_at
            """, card_id, body.status, actor)
        if row is not None:
            details = {"status": body.status, "display_name": row["display_name"], "country": row["country"]}
            if sampled is not None:   # AA-1402 part B
                details.update(source=place_card_sample.SOURCE, sample_id=sample_id, stratum=sampled.get("stratum"))
                if body.error_kind:
                    details["error_kind"] = body.error_kind
            await write_audit_log(
                conn, tenant_id=None, actor=f"admin:{actor}", action=PlatformAuditAction.PLACE_CARD_STATUS,
                resource_type="place_card", resource_id=card_id, details=details)
    if row is None:
        raise HTTPException(status_code=404, detail="Place card not found")
    await _source_fanout_card(pool, card_id, "place_card_status_changed", dict(row).get("changed_at"))   # AA-1052 W6
    if sampled is not None:
        await place_card_sample.evaluate_safe(pool)   # AA-1402: an identity error is reported on its first occurrence
    out = _row(row)
    out.pop("changed_at", None)
    return out


def _sample_verdict_fields(body: PlaceCardVerdict) -> Optional[str]:
    """AA-1402 part B: the checked sample id of a sampled verdict (None for an ordinary verdict). 422 for a malformed
    id, an error kind without a sample or on a verdict that is not a reject."""
    if body.error_kind is not None:
        if body.error_kind not in place_card_sample.ERROR_KINDS:
            raise HTTPException(status_code=422, detail="error_kind must be identity or fact")
        if body.sample_id is None or body.status != "rejected":
            raise HTTPException(status_code=422, detail="error_kind goes only with a reject of a sampled card")
    if body.sample_id is None:
        return None
    try:
        return str(UUID(body.sample_id.strip()))
    except ValueError:
        raise HTTPException(status_code=422, detail="sample_id must be a weekly sample id (uuid)")


async def _source_fanout_card(pool, card_id: str, reason: str, changed_at) -> None:
    """AA-1052 W6: a place card change re-checks the T9 pieces citing an atom linked to the card (job source_fanout,
    $0; marks only). Best-effort after the commit: never fails the edit."""
    from datetime import datetime as _dt, timezone as _tz

    from services.quality import source_fanout
    if not isinstance(changed_at, _dt):
        changed_at = _dt.now(_tz.utc)
    await source_fanout.enqueue_safe(pool, source_fanout.Change(
        source_kind=source_fanout.PLACE_CARD, reason=reason, changed_at=changed_at, source_ref=str(card_id)),
        created_by="admin:place_card")


class PlaceCardMerge(BaseModel):
    from_ids: list[str]


@router.post("/place-cards/{keep_id}/merge")
async def merge_place_cards(keep_id: str, body: PlaceCardMerge, request: Request,
                            x_admin_secret: str = Header(None),
                            x_admin_user_id: Optional[str] = Header(None)):
    """S234 — merge duplicate cards into `keep_id` in one transaction: atoms re-linked, names kept
    as aliases (the next atom naming them links with no LLM call), facts/cost added, merged cards
    deleted, one audit_log row."""
    verify_admin_secret(x_admin_secret)
    try:
        ids = [str(UUID(i)) for i in [keep_id, *body.from_ids]]
    except ValueError:
        raise HTTPException(status_code=422, detail="card ids must be UUIDs")
    actor = x_admin_user_id or "admin"
    pool = request.app.state.pool
    async with pool.acquire() as conn, conn.transaction():
        try:
            out = await place_cards.merge_cards(conn, ids[0], ids[1:])
        except place_cards.MergeError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        await write_audit_log(
            conn, tenant_id=None, actor=f"admin:{actor}", action=PlatformAuditAction.PLACE_CARD_MERGE,
            resource_type="place_card", resource_id=ids[0], details=out)
        changed_at = await conn.fetchval("SELECT now() AS ok")
    await _source_fanout_card(pool, ids[0], "place_cards_merged", changed_at)   # AA-1052 W6: atoms re-linked to it
    return out


# ── AA-774 (S235): correct one card's facts (admin only) ────────────────────────────────────────

_CARD_DETAIL_SQL = """
    SELECT pc.card_id, pc.display_name, pc.locality, pc.region, pc.country, pc.naming_note, pc.facts,
           pc.status, pc.cost_usd, pc.verified_by, pc.verified_at, pc.created_at, pc.updated_at,
           (SELECT count(*) FROM acp_shared.atom_place_card a WHERE a.card_id = pc.card_id) AS atoms
    FROM acp_shared.place_card pc
    WHERE pc.card_id = $1::uuid
"""


def _card_detail(row) -> dict:
    """One card for the admin editor: the stored facts array unchanged, plus `fact_rows` — each fact
    with its `index` in that array and whether the T9 writer seed shows it (WRITER_FACT_KINDS)."""
    out = _row(row)
    facts = out.get("facts") if isinstance(out.get("facts"), list) else []
    out["fact_rows"] = [
        {"index": i, "kind": f.get("kind") or "what_it_is", "text": f.get("text") or "",
         "in_writer_seed": (f.get("kind") or "what_it_is") in WRITER_FACT_KINDS}
        for i, f in enumerate(facts) if isinstance(f, dict)]
    out["fact_kinds"] = list(place_cards.FACT_KINDS)
    return out


def _card_uuid(card_id: str) -> str:
    try:
        return str(UUID(card_id))
    except ValueError:
        raise HTTPException(status_code=422, detail="card_id must be a UUID")


@router.get("/place-cards/{card_id}")
async def get_place_card(card_id: str, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    cid = _card_uuid(card_id)
    async with request.app.state.pool.acquire() as conn:
        row = await conn.fetchrow(_CARD_DETAIL_SQL, cid)
    if row is None:
        raise HTTPException(status_code=404, detail="Place card not found")
    return _card_detail(row)


class FactEdit(BaseModel):
    index: int = Field(ge=0)
    kind: Optional[str] = None
    text: Optional[str] = Field(None, max_length=place_cards.MAX_FACT_TEXT)
    drop: bool = False
    expected_text: Optional[str] = None  # the text the admin loaded; mismatch → 409


class PlaceCardFactsEdit(BaseModel):
    edits: list[FactEdit] = Field(min_length=1, max_length=place_cards.MAX_FACTS * 2)
    reason: str = Field(min_length=3, max_length=500)


@router.patch("/place-cards/{card_id}/facts")
async def edit_place_card_facts(card_id: str, body: PlaceCardFactsEdit, request: Request,
                                x_admin_secret: str = Header(None),
                                x_admin_user_id: Optional[str] = Header(None),
                                x_admin_role: Optional[str] = Header(None)):
    """AA-774 (S235) — re-kind, re-word or drop facts on one card (one transaction, one audit row
    with before/after per changed fact). A fact re-kinded to visiting/practical stays on the card but
    leaves the T9 writer seed (atom_seed.writer_facts). Status / verified_by are not touched."""
    verify_admin_secret(x_admin_secret)
    if not has_perm(x_admin_role, QUALITY_WRITE):
        raise HTTPException(status_code=403, detail="Your staff role can not edit place-card facts")
    cid = _card_uuid(card_id)
    reason = " ".join(body.reason.split())
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="reason is required")
    actor = x_admin_user_id or "admin"
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        cur = await conn.fetchrow(
            "SELECT card_id, display_name, country, facts FROM acp_shared.place_card "
            "WHERE card_id = $1::uuid FOR UPDATE", cid)
        if cur is None:
            raise HTTPException(status_code=404, detail="Place card not found")
        try:
            facts, changes = place_cards.apply_fact_edits(
                cur["facts"], [e.model_dump(exclude_none=True) for e in body.edits])
        except place_cards.FactEditConflict as e:
            raise HTTPException(status_code=409, detail=str(e))
        except place_cards.FactEditError as e:
            raise HTTPException(status_code=422, detail=str(e))
        await conn.execute(
            "UPDATE acp_shared.place_card SET facts = $2::jsonb, updated_at = now() WHERE card_id = $1::uuid",
            cid, json.dumps(facts))
        await write_audit_log(
            conn, tenant_id=None, actor=f"admin:{actor}", action=PlatformAuditAction.PLACE_CARD_FACTS_EDITED,
            resource_type="place_card", resource_id=cid,
            details={"reason": reason, "display_name": cur["display_name"], "country": cur["country"],
                     "facts_before": len(place_cards.stored_facts(cur["facts"])), "facts_after": len(facts),
                     "changes": changes})
        row = await conn.fetchrow(_CARD_DETAIL_SQL, cid)
        changed_at = await conn.fetchval("SELECT now() AS ok")
    await _source_fanout_card(request.app.state.pool, cid, "place_card_facts_edited", changed_at)   # AA-1052 W6
    return _card_detail(row)


class PlaceCardBuild(BaseModel):
    tour_id: str
    force: bool = False  # ignore stored misses (place_card_miss) for this tour


@router.post("/place-cards/build")
async def build_place_cards(body: PlaceCardBuild, request: Request, x_admin_secret: str = Header(None),
                            x_admin_user_id: Optional[str] = Header(None)):
    """Enqueue `place_cards_build` for one tour (missing cards only; ≤40 paid drafts, one per
    distinct place). `force` retries places whose last draft missed."""
    verify_admin_secret(x_admin_secret)
    from shared.jobs import queue as job_queue
    payload = {"tour_id": body.tour_id, **({"force": True} if body.force else {})}
    job_id, created = await job_queue.enqueue(
        request.app.state.pool, "place_cards_build", payload,
        max_attempts=2,
        created_by=x_admin_user_id or "admin",
    )
    return {"job_id": job_id, "created": created}


class PlaceCardRebuild(BaseModel):
    card_ids: list[str] = Field(min_length=1, max_length=place_cards.REBUILD_MAX_CARDS)


@router.post("/place-cards/rebuild")
async def rebuild_place_cards(body: PlaceCardRebuild, request: Request, x_admin_secret: str = Header(None),
                              x_admin_user_id: Optional[str] = Header(None)):
    """AA-784 — enqueue `place_cards_build` in rebuild mode for named cards: each is re-drafted and re-checked IN
    PLACE under the current prompts and identity rules (one paid draft + check per card, ≤40; card id, name, country
    and links kept; verified / rejected cards skipped). One attempt: a retry would pay again for cards already done."""
    verify_admin_secret(x_admin_secret)
    try:
        ids = list(dict.fromkeys(str(UUID(c.strip())) for c in body.card_ids))
    except ValueError:
        raise HTTPException(status_code=422, detail="card_ids must be place card ids (uuid)")
    from shared.jobs import queue as job_queue
    job_id, created = await job_queue.enqueue(
        request.app.state.pool, "place_cards_build", {"card_ids": ids},
        max_attempts=1,
        created_by=x_admin_user_id or "admin",
    )
    return {"job_id": job_id, "created": created, "card_ids": ids}
