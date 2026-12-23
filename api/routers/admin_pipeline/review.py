# api/routers/admin_pipeline/review.py — Review Queue routes: queue, claims, approve, reject, supersede, dismiss.
# Moved verbatim out of the single admin_pipeline.py module (AA-1097); see __init__.py.

import re
from fastapi import Header, HTTPException, Request
from pydantic import BaseModel, Field
from typing import Annotated, Literal, Optional
from api.core.tenant_scope import staff_id_of
from api.routers.admin import verify_admin_secret
from api.routers.v1_pipeline import ReviewApproveBody
from api.routers.admin_pipeline._publish import refuse_closing_held
from api.services import content_publish_gate as _held_gate
from shared.tour_liveness import live_source_exists_sql, live_source_sql
from services.writing_memory.reason_codes import ReasonCode  # AA-916 WM-06

from api.routers.admin_pipeline._shared import (
    _as_list, _derive_field_failures, _is_uuid, _low_quality_floor, _record_review_reason, _score_band_where, logger,
    router,
)


# ── Review queue (admin alias — no JWT required) ─────────────────────────────


_REVIEW_MAX_PAGE_SIZE = 200
_MANUAL_CHECK_REVIEW_CODES = {"FACT_CHECK_MANUAL_CHECK", "PRODUCT_TRUTH_RISK", "UNSUPPORTED_NUMBER",
                              "UNSUPPORTED_CLAIM"}


def _review_block(score, codes: list, failures: list, brand_audit_status) -> dict:
    """AA-739: the reason a review row is NOT on Master, as the headline the UI shows instead of the
    score. A high score can still be blocked (AA-736 hard codes are orthogonal to the score), so the
    reviewer must see WHY. Kinds: needs_human (fact check / unsupported claim — a person decides,
    e.g. elephant riding, chị Thư 08/10), hard (a hard-block code survived), low_quality (score <
    7), other. Presentation only — the gate itself (_is_publishable) is unchanged."""
    from services.content_generation.graph import _HARD_BLOCK_CODES
    cs = set(codes or [])
    manual = sorted(cs & _MANUAL_CHECK_REVIEW_CODES)
    if manual or brand_audit_status == "manual_check":
        why = {"FACT_CHECK_MANUAL_CHECK": "fact check (e.g. elephant riding)",
               "PRODUCT_TRUTH_RISK": "product-truth risk",
               "UNSUPPORTED_NUMBER": "number not in the source",
               "UNSUPPORTED_CLAIM": "claim not in the source"}
        label = ", ".join(why.get(m, m) for m in manual) or "manual check"
        return {"kind": "needs_human", "label": f"Needs a person: {label}"}
    hard = sorted(cs & set(_HARD_BLOCK_CODES))
    if hard:
        where = sorted({f"{f['code']} in {f['field']}" for f in (failures or []) if f.get("code") in hard})
        return {"kind": "hard", "label": "Blocked: " + (", ".join(where) or ", ".join(hard))}
    if score is not None and score < _low_quality_floor():
        return {"kind": "low_quality", "label": f"Low quality: score {score:.1f} < {_low_quality_floor():.1f}"}
    return {"kind": "other", "label": "Held for review"}


_TRANSIENT_RE = re.compile(
    r"timeout|timed out|throttl|ThrottlingException|TooManyRequests|\b429\b|"
    r"ServiceUnavailable|InternalServerError|Bad Gateway|Gateway Timeout|HTTP\s*5\d\d",
    re.IGNORECASE)


def _review_failure_class(score, codes: list, failures: list, brand_audit_status,
                          failure_summary, src_itinerary_chars) -> dict:
    """AA-728: per-row *actionability* of a held review row — can Regenerate (a retry on the same
    harness) actually fix it, and if not, what should the reviewer do instead? Distinct from
    `_review_block` (the headline label): this drives whether the UI shows the Regenerate button.

    First match wins, in this order:
      - `raw_insufficient` — the raw itinerary source is too thin for any rewrite to work.
        Not retryable; trash the tour or enrich the raw itinerary.
      - `needs_human` — a person must decide (fact check / unsupported claim, or brand audit
        manual_check — e.g. elephant riding, chị Thư's keep-and-review policy). Not retryable.
      - `writer_tone` — a Sonnet retry already failed (AA-736 'retried with sonnet' in the
        summary); a stronger model will not change a tone/word the brand forbids. Not retryable.
      - `transient` — the failure text looks like a timeout / throttle / 429 / 5xx; a plain retry
        is exactly the fix. Retryable.
      - `hard` — any other surviving hard-block code (incl. a FORBIDDEN_WORD not yet retried with
        Sonnet). Retryable (Regenerate escalates to Sonnet).
      - `low_quality` — score below the floor with no hard code. Retryable.
      - `other` — fallback. Retryable.
    """
    from services.content_generation.graph import _HARD_BLOCK_CODES
    cs = set(codes or [])
    summary = failure_summary or ""

    if src_itinerary_chars is not None and src_itinerary_chars < 500:
        return {"failure_class": "raw_insufficient", "retryable": False,
                "hint": "Raw source too thin — trash the tour or enrich the raw itinerary"}

    if (cs & _MANUAL_CHECK_REVIEW_CODES) or brand_audit_status == "manual_check":
        return {"failure_class": "needs_human", "retryable": False,
                "hint": "A person decides — edit, then Approve or Reject"}

    if "retried with sonnet" in summary.lower():
        return {"failure_class": "writer_tone", "retryable": False,
                "hint": "Sonnet already tried — edit by hand or Reject"}

    if _TRANSIENT_RE.search(summary):
        return {"failure_class": "transient", "retryable": True,
                "hint": "Transient model error — regenerate to retry"}

    if cs & set(_HARD_BLOCK_CODES):
        return {"failure_class": "hard", "retryable": True,
                "hint": "Regenerate with Sonnet"}

    if score is not None and score < _low_quality_floor():
        return {"failure_class": "low_quality", "retryable": True,
                "hint": "Low quality — regenerate for a better draft"}

    return {"failure_class": "other", "retryable": True,
            "hint": "Regenerate to try again"}


# AA-1190: ``policy=none`` keeps the rows that are not a policy review (the page's "Without a policy hold").
NO_POLICY_FILTER = "none"

# The filter values GET /admin/review-queue accepts; anything else is a 422 before any SQL runs. ``status`` is one
# value of ``public.review_status_enum`` or ``all`` (a value the enum does not have, e.g. ``escalated``, used to reach
# Postgres and answer 500). ``score`` and ``policy`` mirror _score_band_where and the policy branches below; ``all``
# means no filter. The admin page sends only these (frontend/lib/reviewPolicy.ts).
REVIEW_STATUS_FILTERS = ("pending", "approved", "rejected", "skipped", "superseded", "dismissed", "all")
REVIEW_SCORE_FILTERS = ("all", "critical", "low", "ok")
# AA-1368: the reviewer filter (me = the caller, none = unassigned, or a staff id) and the due filter (root ADR 0025:
# late = past due, today = due by 23:59 ICT today and not late).
REVIEW_ASSIGNEE_FILTERS = ("all", "me", "none")
REVIEW_DUE_FILTERS = ("all", "late", "today")
# AA-1409: the rows the daily pass closed because a newer version of the tour is live (auto), and those it closed
# yesterday, ICT (Today's count line); services/quality/review_expire.closed_where.
REVIEW_CLOSED_FILTERS = ("all", "auto", "yesterday")


def _review_policy_filters() -> tuple[str, ...]:
    from services.quality import policy_review
    return ("all", policy_review.FILTER_VALUE, NO_POLICY_FILTER)


def _check_review_queue_filters(status: str, score: str, policy: Optional[str], assignee: Optional[str] = None,
                                due: Optional[str] = None, closed: Optional[str] = None) -> None:
    """422 for a Review Queue filter value the queue does not know (never a 500 from the enum cast)."""
    if closed is not None and closed not in REVIEW_CLOSED_FILTERS:
        raise HTTPException(status_code=422, detail=f"closed must be one of {', '.join(REVIEW_CLOSED_FILTERS)}")
    if assignee is not None and assignee not in REVIEW_ASSIGNEE_FILTERS and not _is_uuid(assignee):
        raise HTTPException(status_code=422, detail="assignee must be all, me, none or a staff id")
    if due is not None and due not in REVIEW_DUE_FILTERS:
        raise HTTPException(status_code=422, detail=f"due must be one of {', '.join(REVIEW_DUE_FILTERS)}")
    if status not in REVIEW_STATUS_FILTERS:
        raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(REVIEW_STATUS_FILTERS)}")
    if score not in REVIEW_SCORE_FILTERS:
        raise HTTPException(status_code=422, detail=f"score must be one of {', '.join(REVIEW_SCORE_FILTERS)}")
    policies = _review_policy_filters()
    if policy is not None and policy not in policies:
        raise HTTPException(status_code=422, detail=f"policy must be one of {', '.join(policies)}")

# The Review Queue's one tenant: Master Content (aa_internal).
_REVIEW_TENANT_ID = "00000000-0000-0000-0000-000000000001"


def _review_queue_where(tenant_id: str, *, status: str = "pending", country: Optional[str] = None, score: str = "all",
                        tour_id: Optional[str] = None, policy: Optional[str] = None, assignee: Optional[str] = None,
                        due: Optional[str] = None, viewer_id: Optional[str] = None, closed: Optional[str] = None,
                        would_publish: bool = False) -> tuple[list[str], list, list[str], list]:
    """The Review Queue's WHERE clauses and parameters ($1 = tenant, more appended in order), plus the facet copy that
    ignores the country / score / tour filters. One builder for the page (admin_review_queue) and the My work tile
    (review_queue_summary, AA-1156), so the tile counts exactly the rows the page lists for the same filters."""
    from services.quality import policy_review
    params: list = [tenant_id]
    # AA-986 L1: a pending row whose source is no longer live (trashed / superseded / deleted at S0/A0) is
    # hidden: it cannot be approved (409 source_not_live). Closed rows stay, with `source_live` on each.
    where = ["rq.tenant_id = $1::uuid", f"(rq.review_status <> 'pending' OR ({live_source_sql('rt')}))"]
    if status == "all":
        # AA-626: hide 'dismissed' from the "all" view too, same as 'superseded' — both are
        # closed-out-without-a-quality-verdict rows the reviewer intentionally cleared.
        where.append("rq.review_status NOT IN ('superseded', 'dismissed')")
    else:
        params.append(status)
        where.append(f"rq.review_status = ${len(params)}")
    facet_where = list(where)          # facets ignore the country/score/tour filters themselves
    facet_params = list(params)
    if country and country != "all":
        params.append(country)
        where.append(f"rt.country = ${len(params)}")
    band_sql = _score_band_where(score)
    if band_sql:
        where.append(band_sql)
    if tour_id and _is_uuid(tour_id):
        params.append(tour_id)
        where.append(f"rq.tour_id = ${len(params)}::uuid")
    if policy == policy_review.FILTER_VALUE:
        where.append(policy_review.row_is_policy_sql("rq"))
    elif policy == NO_POLICY_FILTER:
        # AA-1190: the rows a reviewer can decide now, without the policy reviews (My work's "ready to review")
        where.append(f"NOT {policy_review.row_is_policy_sql('rq')}")
    _assignment_where(where, params, assignee=assignee, due=due, viewer_id=viewer_id)
    from services.quality import review_expire
    closed_sql = review_expire.closed_where(closed, params)   # AA-1409: closed by the daily pass (auto / yesterday)
    if closed_sql:
        where.append(closed_sql)
    if would_publish:   # AA-1410 follow-up: held runs the shadow switch would have published (s1_custom_role_auto)
        from services.content_generation import s1_custom_role_auto
        where.append(s1_custom_role_auto.would_publish_sql("rq"))
    return where, params, facet_where, facet_params


def _assignment_where(where: list[str], params: list, *, assignee: Optional[str], due: Optional[str],
                      viewer_id: Optional[str]) -> None:
    """AA-1368: the reviewer and due filters, appended in place. ``me`` without a known caller matches nothing."""
    from services.quality import review_assignment as ra
    target = {"me": viewer_id if viewer_id and _is_uuid(viewer_id) else None}.get(assignee or "", assignee)
    if assignee == "none":
        where.append("rq.assigned_to IS NULL")
    elif assignee == "me" and target is None:
        where.append("FALSE")
    elif target and target != "all":
        params.append(target)
        where.append(f"rq.assigned_to = ${len(params)}::uuid")
    if due in ("late", "today"):
        # a due state is a pending row's (a decided row has none on the page), whatever the status filter says
        now = ra.utc_now()
        params.append(now)
        where.append("rq.review_status = 'pending'")
        where.append(f"rq.due_at < ${len(params)}" if due == "late" else
                     f"rq.due_at >= ${len(params)} AND rq.due_at <= ${len(params) + 1}")
        if due == "today":
            params.append(ra.end_of_day(ra.ict_day(now)))


async def review_queue_summary(conn, *, status: str = "pending", policy: Optional[str] = None,
                               assignee: Optional[str] = None, viewer_id: Optional[str] = None,
                               with_due: bool = False, closed: Optional[str] = None,
                               would_publish: bool = False) -> dict:
    """AA-1156 My work: how many Review Queue rows the page lists for ``status`` (its default view: pending) and
    ``policy`` (AA-1190: ``none`` = without the policy reviews, ``elephant_riding`` = only them), and when the oldest
    of them was queued. Same FROM / WHERE as the page's total.

    AA-1368: ``with_due`` also answers ``late`` and ``due_today``, the rows the page lists with ``?due=late`` and
    ``?due=today`` on top of the same filters (the same instants as :func:`_assignment_where`: late = past ``due_at``,
    due today = not late and due by 23:59 ICT today); the cross-app count of the assigned tile reads them
    (workqueue.counts.v1, registry due ``dated``)."""
    from_where, params = review_queue_from(status=status, policy=policy, assignee=assignee, viewer_id=viewer_id,
                                           closed=closed, would_publish=would_publish)
    due_sql = ""
    if with_due:
        from services.quality import review_assignment as ra
        now = ra.utc_now()
        params = [*params, now, ra.end_of_day(ra.ict_day(now))]
        n, eod = len(params) - 1, len(params)
        due_sql = (f", count(*) FILTER (WHERE rq.review_status = 'pending' AND rq.due_at < ${n}) AS late"
                   f", count(*) FILTER (WHERE rq.review_status = 'pending' AND rq.due_at >= ${n}"
                   f" AND rq.due_at <= ${eod}) AS due_today")
    row = await conn.fetchrow(f"SELECT count(*) AS n, min(rq.created_at) AS oldest, min(rq.due_at) AS due, "
                              f"min(rq.created_at) FILTER (WHERE rq.due_at IS NULL) AS oldest_undated{due_sql} "
                              f"{from_where}", *params)
    # AA-1368: ``due_at`` is the earliest reviewer deadline of these rows (CIS 533), the band of the assigned tile.
    # AA-1254 (S309 UAT F2): ``oldest_undated`` is the oldest row with no reviewer deadline (unassigned: the CHECK of
    # CIS 533 ties assigned_to and due_at), the only rows Today still dates by their waiting time.
    out = {"count": int(row["n"] or 0), "oldest_at": row["oldest"], "due_at": row["due"],
           "oldest_undated": row["oldest_undated"]}
    if with_due:
        out.update(late=int(row["late"] or 0), due_today=int(row["due_today"] or 0))
    return out


def review_queue_from(*, status: str = "pending", policy: Optional[str] = None, assignee: Optional[str] = None,
                      viewer_id: Optional[str] = None, closed: Optional[str] = None,
                      would_publish: bool = False) -> tuple[str, list]:
    """AA-1254: the FROM / WHERE (aliases rq, rt) and parameters of :func:`review_queue_summary`, so the Today items
    (api/services/open_items.py) list exactly the rows the tile counts. AA-1368: ``assignee`` / ``viewer_id`` are the
    reviewer filter (``me`` = the caller's own rows)."""
    where, params, _fw, _fp = _review_queue_where(_REVIEW_TENANT_ID, status=status, policy=policy, assignee=assignee,
                                                  viewer_id=viewer_id, closed=closed, would_publish=would_publish)
    return ("FROM silver_aa_internal.review_queue rq "
            "JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id "
            f"WHERE {' AND '.join(where)}"), params


@router.get("/review-queue")
async def admin_review_queue(
    request: Request,
    x_admin_secret: str = Header(None),
    page: int = 1,
    page_size: int = 20,
    status: str = "pending",
    country: Optional[str] = None,
    score: str = "all",
    tour_id: Optional[str] = None,
    policy: Optional[str] = None,
    assignee: Optional[str] = None,
    due: Optional[str] = None,
    closed: Optional[str] = None,
    would_publish: bool = False,
    tab: Literal["all", "fix", "ready", "policy"] = "all",   # AA-1302: services/quality/review_tabs.py
):
    """AA-739: server-side paging + filters (country, score band, tour) and full facets, so the
    page no longer paginates/filters client-side over a 20-row slice (it showed 20 of 54 and only
    the countries on that slice).

    AA-1049: ``policy=elephant_riding`` keeps only the elephant-riding policy reviews
    (services/quality/policy_review.py); every row carries ``policy_review`` (null, or {kind, held, approvable,
    evidence}) and the facets count them (``facets.policy_reviews``).

    AA-1409: ``closed=auto`` keeps the rows the daily pass closed because a newer version is live (``yesterday``: those
    closed yesterday, ICT); each row says ``closed_automatically``.

    AA-1410 follow-up: ``would_publish=1`` keeps the held runs the shadow switch would have published (each row says
    ``would_publish``; ``facets.would_publish`` counts them), the rows the batch approve takes.

    AA-1302: ``tab=fix|ready|policy`` keeps one tab of services/quality/review_tabs.py; ``facets.tabs`` counts every
    tab under the other filters. An unknown ``status`` / ``score`` / ``policy`` / ``tab`` value is a 422
    (REVIEW_STATUS_FILTERS, REVIEW_SCORE_FILTERS)."""
    from services.quality import approve_gate, policy_review, review_expire
    verify_admin_secret(x_admin_secret)
    _check_review_queue_filters(status, score, policy, assignee, due, closed)
    pool = request.app.state.pool
    tenant_id = _REVIEW_TENANT_ID
    page = max(1, page)
    page_size = max(1, min(page_size, _REVIEW_MAX_PAGE_SIZE))
    offset = (page - 1) * page_size

    where, params, facet_where, facet_params = _review_queue_where(
        tenant_id, status=status, country=country, score=score, tour_id=tour_id, policy=policy, assignee=assignee,
        due=due, viewer_id=staff_id_of(request) if assignee == "me" else None,   # only "me" reads the caller
        closed=closed, would_publish=would_publish)
    from services.content_generation.s1_custom_role_auto import would_publish_sql
    from services.quality import review_tabs
    where_sql = " AND ".join(where + review_tabs.clauses(tab))   # AA-1302: the tab's rows; its counts below

    async with pool.acquire() as conn:
        rows = await conn.fetch(f"""
            SELECT rq.id, rq.tour_id, rq.generated_content_id,
                   rq.review_status, rq.score_overall, rq.failure_summary, rq.created_at,
                   gc.aa_name, gc.aa_subtitle, gc.aa_summary, gc.aa_description,
                   gc.aa_highlights, gc.aa_itineraries, gc.mobile_card_text,
                   gc.seo_title, gc.seo_meta, gc.seo_keywords_used, gc.og_tags,
                   gc.human_edited, gc.reviewed_by, gc.edited_at, gc.revalidate_passed,
                   gc.requested_tier, gc.status, gc.version_num,
                   qs.failure_codes, qs.brand_audit_codes, qs.brand_audit_status,
                   rt.src_name, rt.country, rt.duration, rt.batch_id AS raw_tours_batch_id,
                   length(rt.src_itineraries) AS src_itinerary_chars,
                   ({live_source_sql('rt')}) AS source_live,
                   rq.escalate_detail::text AS escalate_detail,
                   ({policy_review.row_is_policy_sql('rq')}) AS is_policy_review,
                   (pt.master_status::text = 'inactive' AND pt.master_status_reason = 'policy_hold') AS policy_held,
                   (pt.generated_content_id = rq.generated_content_id) AS is_master_version,
                   rq.assigned_to::text AS assigned_to, rq.assigned_at, rq.due_at, rq.reviewer_notes,
                   rq.reviewed_by AS review_closed_by,
                   au.display_name AS assignee_display_name, au.username AS assignee_username,
                   au.is_active AS assignee_active, ({would_publish_sql("rq")}) AS would_publish
            FROM silver_aa_internal.review_queue rq
            JOIN silver_aa_internal.generated_content gc ON gc.id = rq.generated_content_id
            -- AA-739: latest evaluation only; a plain LEFT JOIN repeated a row per evaluation.
            LEFT JOIN LATERAL (
                SELECT q.failure_codes, q.brand_audit_codes, q.brand_audit_status
                FROM silver_aa_internal.quality_scores q
                WHERE q.generated_content_id = rq.generated_content_id
                ORDER BY q.evaluated_at DESC LIMIT 1
            ) qs ON TRUE
            JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
            LEFT JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rq.tour_id
            LEFT JOIN shared.admin_users au ON au.id = rq.assigned_to   -- AA-1368: the reviewer's name
            WHERE {where_sql}
            ORDER BY rq.created_at DESC
            LIMIT {page_size} OFFSET {offset}
        """, *params)
        total = await conn.fetchval(f"""
            SELECT COUNT(*) FROM silver_aa_internal.review_queue rq
            JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
            WHERE {where_sql}
        """, *params)
        facet_rows = await conn.fetch(f"""
            SELECT rt.country, COUNT(*) AS n,
                   COUNT(*) FILTER (WHERE {policy_review.row_is_policy_sql("rq")}) AS policy_n,
                   COUNT(*) FILTER (WHERE {would_publish_sql("rq")}) AS would_publish_n
            FROM silver_aa_internal.review_queue rq
            JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
            WHERE {" AND ".join(facet_where)}
            GROUP BY rt.country ORDER BY rt.country
        """, *facet_params)
        tabs = await review_tabs.counts(conn, " AND ".join(where), params)   # AA-1302: the same filters, every tab
        # AA-1049: can a policy row be approved as it is? The held Master's own version: yes (the approve puts back
        # what was on sale); another version: the approve gate's own answer (v1_pipeline._APPROVE_GATE_SQL).
        policy_gate: dict = {}
        from api.routers.v1_pipeline import _APPROVE_GATE_SQL
        gate_sql = _APPROVE_GATE_SQL.format(live=live_source_exists_sql("rq.tour_id"))
        from services.quality import human_attest
        attest = await human_attest.attest_on(conn)   # AA-1377: the one human-edit rule
        for r in rows:
            if r.get("is_policy_review") and r["review_status"] == "pending" and not (
                    r.get("policy_held") and r.get("is_master_version")):
                g = await conn.fetchrow(gate_sql, r["id"], tenant_id)
                policy_gate[str(r["id"])] = bool(g) and (
                    human_attest.cleared(g, attest_on=attest) if g["human_edited"] else not approve_gate.blockers(g))
        # AA-739 (from AA-738): mark the brand's own forbidden words too, not only the AA core list.
        brand_words = await conn.fetchval("""
            SELECT forbidden_words FROM shared.tenant_brand_rules
            WHERE tenant_id = $1::uuid AND is_active
            ORDER BY (brand_name = 'default') DESC, version DESC LIMIT 1
        """, tenant_id)
    brand_words = _as_list(brand_words)
    from services.quality import policy_reword
    hint = policy_reword.reword_hint()   # AA-1404: the rewording hint setting (one line per language)

    data = []
    for r in rows:
        gc = {
            "aa_name":           r["aa_name"],
            "aa_subtitle":       r["aa_subtitle"],
            "aa_summary":        r["aa_summary"],
            "aa_description":    r["aa_description"],
            "aa_highlights":     _as_list(r["aa_highlights"]),
            "aa_itineraries":    r["aa_itineraries"],
            "mobile_card_text":  r["mobile_card_text"],
            "seo_title":         r["seo_title"],
            "seo_meta":          r["seo_meta"],
            "seo_keywords_used": _as_list(r["seo_keywords_used"]),
            "og_tags":           r["og_tags"] if isinstance(r["og_tags"], dict) else {},
        }
        codes = list(_as_list(r["failure_codes"])) + list(_as_list(r["brand_audit_codes"]))
        _failures = _derive_field_failures(gc, codes, brand_words)
        data.append({
            "id":                 str(r["id"]),
            "tour_id":            str(r["tour_id"]),
            "generated_content_id": str(r["generated_content_id"]),
            "review_status":      r["review_status"],
            "score_overall":      float(r["score_overall"]) if r["score_overall"] is not None else None,
            "failure_summary":    r["failure_summary"],
            "created_at":         str(r["created_at"]) if r["created_at"] else None,
            "version_num":        r["version_num"],                # AA-626: show which version failed
            "brand_audit_status": r["brand_audit_status"],         # AA-626: manual_check | flagged | None
            # editable fields (match _ALLOWED_GC_FIELDS so Part C edit maps 1:1 to PATCH)
            **gc,
            # AA-234 Part A audit columns (migration 072)
            "human_edited":       bool(r["human_edited"]),
            "reviewed_by":        r["reviewed_by"],
            "edited_at":          str(r["edited_at"]) if r["edited_at"] else None,
            "revalidate_passed":  r["revalidate_passed"],  # 3-state: None/True/False
            # AA-240 per-field failure reasons re-derived on current content
            "failures":           _failures,
            # AA-739: why this row is not on Master — the UI headline, ahead of the score
            "block":              _review_block(
                float(r["score_overall"]) if r["score_overall"] is not None else None,
                codes, _failures, r["brand_audit_status"]),
            # AA-728: whether Regenerate (a same-harness retry) can fix this row, and the hint for
            # what to do when it cannot. Drives the FE Regenerate button + bulk skip.
            **_review_failure_class(
                float(r["score_overall"]) if r["score_overall"] is not None else None,
                codes, _failures, r["brand_audit_status"],
                r["failure_summary"], r["src_itinerary_chars"]),
            # AA-242 regenerate context: tier the caller originally requested (may be null),
            # and the raw-tour batch so the FE can pass it back through run-tour-async
            "requested_tier":     r["requested_tier"],
            "raw_tours_batch_id": str(r["raw_tours_batch_id"]) if r["raw_tours_batch_id"] else None,
            # gc.status = publishable gate (_is_publishable → 'approved' | 'hitl'); FE keys
            # the supersede decision on this, never on a client-side score heuristic
            "status":             r["status"],
            # raw-tour context
            # AA-986 L1: false when the source was trashed / superseded / deleted (only closed rows can be false)
            "source_live":        bool(r["source_live"]),
            "src_name":           r["src_name"],
            "country":            r["country"],
            "duration":           r["duration"],
            # AA-1049: the elephant-riding policy review (null for any other row)
            "policy_review":      _policy_review_view(r, policy_gate, hint) if r.get("is_policy_review") else None,
            # AA-1404: reworded in an edited copy (Approve refused, publish the copy): {code, draft_version_num,
            # message}
            "reworded_copy":      (policy_reword.refusal(r.get("escalate_detail"))
                                   if r["review_status"] == "pending" else None),
            # AA-1368: the reviewer, the due date and its state (null = unassigned); the fix note of a rejected row
            "assignment":         _assignment_view(r),
            "reviewer_notes":     r.get("reviewer_notes"),
            # AA-1409: closed by the daily pass because a newer version of the tour is live (Reopen: administrators)
            "closed_automatically": r.get("review_closed_by") == review_expire.ACTOR,
            # AA-1407: an S1 run held for approval created this row (refuse_closing_held: only an approver closes it)
            "held_for_approval":  is_held_summary(r["failure_summary"]),
            # AA-1410 follow-up: the shadow switch would have published this held run (the batch approve takes it)
            "would_publish":      bool(r.get("would_publish")),
        })

    return {
        "data": data,
        "pagination": {"page": page, "page_size": page_size, "total": total},
        # AA-739: every country present for this status, regardless of page/filters.
        "facets": {"countries": [{"country": f["country"], "n": f["n"]} for f in facet_rows
                                 if f["country"]],
                   "policy_reviews": sum(int(f.get("policy_n") or 0) for f in facet_rows),
                   "would_publish": sum(int(f.get("would_publish_n") or 0) for f in facet_rows), "tabs": tabs},
    }


def is_held_summary(failure_summary: Optional[str]) -> bool:
    """AA-1407: does this Review Queue summary name a row held for an approver (an S1 run of a role that sends tour
    content for approval, or, AA-1468, a pilot or sample hold of the cheap publish gate: one of
    ``content_publish_gate.HELD_SUMMARIES`` anywhere in it, a policy review may prefix it; the
    ``_publish._HELD_ROW_SQL`` test)?"""
    return _held_gate.is_held_summary(failure_summary)


def _assignment_view(r) -> Optional[dict]:
    """AA-1368: the row's reviewer and due date as the page shows them, or None when unassigned."""
    from services.quality import review_assignment as ra
    if not r.get("assigned_to"):
        return None
    due = r.get("due_at")
    name = ra.display_name({"display_name": r.get("assignee_display_name"), "username": r.get("assignee_username")})
    return {"assignee_id": r["assigned_to"], "assignee_name": name, "assignee_active": bool(r.get("assignee_active")),
            "assigned_at": r["assigned_at"].isoformat() if r.get("assigned_at") else None,
            "due_at": due.isoformat() if due else None,
            "due_state": ra.due_state(due, ra.utc_now()) if r["review_status"] == "pending" else None}


def _policy_review_view(r, policy_gate: dict, hint: dict) -> dict:
    """AA-1049: the Review Queue's view of an elephant-riding policy review row. AA-1404 (S311 scope change): rewording
    work for the content writer, so it also carries the detector's matches in the version's page text (``passages``,
    each with a little text around it; no model call) and the ``hint`` of what to reword (the setting
    cis.content.review.policy_reword_hint: {language: line}, ``en`` always there)."""
    from services.quality import policy_review, policy_reword
    held_version = bool(r.get("policy_held")) and bool(r.get("is_master_version"))
    return {
        "passages": policy_reword.passages(dict(r), r.get("country")),
        "hint": hint,
        "kind": policy_review.FILTER_VALUE,
        # the tour's Master is held (off sale) until this review is approved
        "held": bool(r.get("policy_held")),
        "approvable": r["review_status"] == "pending" and (held_version or policy_gate.get(str(r["id"]), False)),
        "evidence": policy_review.evidence(r.get("escalate_detail")),
    }


# ── Review queue approve/reject (admin alias — AA-230: gateway authorizer blocks /v1/pipeline)
# The /v1/pipeline/* routes sit behind the API Gateway Lambda authorizer (requires Bearer JWT).
# The admin BFF sends X-Admin-Secret only, so those calls 401 at the gateway. /admin/* is exempt
# from the authorizer, so we expose approve/reject here too and reuse the v1 logic verbatim.
# tenant=None is passed because the underlying functions hardcode the master tenant internally.


@router.post("/review-queue/{review_id}/approve")
async def admin_approve_review(
    review_id: str,
    request: Request,
    body: Optional[ReviewApproveBody] = None,
    x_admin_secret: str = Header(None),
):
    verify_admin_secret(x_admin_secret)
    from api.routers.v1_pipeline import approve_review
    # S271 W0: the body (optional) carries an override reason for an unedited version the publish checks refuse.
    result = await approve_review(review_id=review_id, request=request, tenant=None, body=body)
    # AA-756 — best-effort: after the approve commits, stamp the ground truth for grounding. Every
    # grounded sentence of the approved master version is now human-confirmed as supported, so
    # a1_claim_supported truth=True for each. Never block or fail the approve on this.
    if result.get("status") == "approved":
        try:
            await _record_grounding_approved_outcome(request.app.state.pool, review_id)
        except Exception:
            logger.warning("approve_grounding_outcome_failed", review_id=review_id, exc_info=True)
        from services.quality import review_assignment as ra   # AA-1368: "sell", one audit row (best-effort)
        await ra.record_decision(request.app.state.pool, review_id, "sell",
                                 actor=f"admin:{staff_id_of(request) or '-'}")
    return result


# AA-756 — the raw source fields that _execute_run_tour builds the grounding `tour` dict from, in
# the same shape (so source_text() reproduces the exact `source` the S1 run judged against).
# AA-845: also the review's version id / status, read by the per-sentence claims panel.
_GROUNDING_OUTCOME_SQL = """
    SELECT rt.src_name, rt.src_subtitle, rt.src_summary, rt.src_description, rt.src_highlights,
           rt.src_itineraries, rt.country, rt.duration, rt.price_raw, rt.inclusions, rt.exclusions,
           gc.aa_subtitle, gc.aa_summary, gc.aa_highlights, gc.aa_itineraries,
           rq.tour_id::text AS tour_id, gc.id::text AS generated_content_id,
           rq.review_status::text AS review_status, gc.human_edited
    FROM silver_aa_internal.review_queue rq
    JOIN silver_aa_internal.generated_content gc ON gc.id = rq.generated_content_id
    JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
    WHERE rq.id = $1::uuid
"""


async def _record_grounding_approved_outcome(pool, review_id: str) -> None:
    """Build the raw `tour` dict (SOURCE_FIELDS shape) and the approved grounded fields, then stamp
    a1_claim_supported truth=True per sentence (grounding.record_approved_outcome). Best-effort."""
    from services.content_generation import grounding as gr

    row = await pool.fetchrow(_GROUNDING_OUTCOME_SQL, review_id)
    if row is None:
        return
    await gr.record_approved_outcome(pool, gr.tour_from_row(row), gr.generated_from_row(row))


# ── AA-845 — reviewer per-sentence "unsupported" (the a1_claim_supported ground-truth loop) ─────────
# A Review reject scores the whole version, so it writes no outcome (S245 scope change). Instead the
# reviewer marks the sentences that are not in the source; each mark stamps truth=False on exactly
# the decision_log rows the S1 grounding run wrote for that sentence (same subject key builder as the
# approve hook: grounding.review_units).

async def _review_claim_units(pool, review_id: str):
    """(row, units) for a review, or HTTP 404. Units carry field/day/sentence/subject_key/index."""
    from services.content_generation import grounding as gr

    if not _is_uuid(review_id):
        raise HTTPException(status_code=404, detail="review not found")
    row = await pool.fetchrow(_GROUNDING_OUTCOME_SQL, review_id)
    if row is None:
        raise HTTPException(status_code=404, detail="review not found")
    return row, gr.review_units(gr.tour_from_row(row), gr.generated_from_row(row))


def _claim_label(outcome: Optional[dict]) -> Optional[dict]:
    if not outcome:
        return None
    return {"truth": outcome.get("truth"), "source": outcome.get("source"), "at": outcome.get("at"),
            "by": outcome.get("by")}


@router.get("/review-queue/{review_id}/claims",
            summary="The review's grounded sentences, each with its Jev verdict and label")
async def admin_review_claims(review_id: str, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    from services.content_generation import grounding as gr

    pool = request.app.state.pool
    row, units = await _review_claim_units(pool, review_id)
    verdicts = await gr.latest_verdicts(pool, [u["subject_key"] for u in units],
                                        (gr.QUESTION, gr.PROMISE_QUESTION))
    claims = []
    for u in units:
        v = verdicts.get((gr.QUESTION, u["subject_key"]))
        promise = verdicts.get((gr.PROMISE_QUESTION, u["subject_key"]))
        label = _claim_label(v.get("outcome") if v else None)
        claims.append({
            "index": u["index"], "field": u["field"], "day": u["day"], "sentence": u["sentence"],
            "subject_key": u["subject_key"],
            "verdict": None if v is None else {
                "zone": v["zone"], "mode": v["mode"], "probability": v["probability"],
                "at": v["created_at"].isoformat() if v.get("created_at") else None,
            },
            "promise_probability": promise["probability"] if promise else None,
            "label": label,
            "marked_unsupported": bool(label and label["source"] == gr.REVIEW_UNSUPPORTED_SOURCE),
            "kept": bool(label and label["source"] == gr.REVIEW_KEPT_SOURCE),
        })
    return {
        "review_id": review_id, "tour_id": row["tour_id"],
        "generated_content_id": row["generated_content_id"], "review_status": row["review_status"],
        "human_edited": bool(row["human_edited"]), "question_key": gr.QUESTION,
        "claims": claims,
        "with_verdict": sum(1 for c in claims if c["verdict"] is not None),
        "marked_unsupported": sum(1 for c in claims if c["marked_unsupported"]),
    }


class ClaimLabelBody(BaseModel):
    """One answer about one sentence: ``unsupported`` (AA-845) or ``kept`` (AA-1428), true to set it, false to take it
    back. ``basis`` (kept only): where the fact comes from. ``replace``: yes, over another person's answer. ``also``:
    the other checked pieces of the same sentence (``check.subject_keys``), answered together or not at all."""
    subject_key: str = Field(..., min_length=1, max_length=64)
    also: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=20)      # technical-constant: far more pieces than one sentence has
    unsupported: bool = True
    kept: Optional[bool] = None
    basis: Optional[Literal["in_source", "background"]] = None
    replace: bool = False


@router.post("/review-queue/{review_id}/claims/label",
             summary="Answer one doubtful sentence: not in the source, or correct and kept (or take the answer back)")
async def admin_label_review_claim(review_id: str, body: ClaimLabelBody, request: Request,
                                   x_admin_secret: str = Header(None),
                                   x_admin_user_id: Optional[str] = Header(None)):
    """AA-845 / AA-1428: the answer is stored on the sentence's own check rows (services/quality/sentence_answers.py).
    404 ``sentence_gone``; 409 ``not_logged`` (nothing to stamp), ``other_answer`` (another person answered: send
    ``replace``), ``policy_sentence`` (elephant riding has its own finding) and ``not_stored`` (0 rows updated)."""
    verify_admin_secret(x_admin_secret)
    from services.quality import sentence_answers as sa

    if not _is_uuid(review_id):
        raise HTTPException(status_code=404, detail="review not found")
    reviewer = x_admin_user_id if x_admin_user_id and _is_uuid(x_admin_user_id) else None
    kind, on = (sa.UNSUPPORTED, body.unsupported) if body.kept is None else (sa.KEPT, body.kept)
    async with request.app.state.pool.acquire() as conn:
        try:
            async with conn.transaction():
                out = await sa.answer(conn, review_id, [body.subject_key, *body.also], kind=kind, undo=not on,
                                      basis=body.basis if kind == sa.KEPT else None, replace=body.replace,
                                      by=reviewer)
        except sa.AnswerRefused as e:
            raise HTTPException(status_code=e.status, detail=e.detail, headers={"X-Error-Code": e.code})
    logger.info("review_claim_labelled", review_id=review_id, subject_key=body.subject_key, kind=kind, on=on,
                rows=out["rows_updated"], admin_user=reviewer)
    return {"review_id": review_id, "subject_key": body.subject_key, "unsupported": kind == sa.UNSUPPORTED and on,
            "kept": kind == sa.KEPT and on, **out}


class ReviewReasonBody(BaseModel):
    """AA-916 WM-06 — optional body of reject / dismiss: why (one-click chip). An unknown code is a 422. AA-1368:
    ``note`` (reject only) = what the writer should fix, kept in review_queue.reviewer_notes."""
    reason_code: Optional[ReasonCode] = None
    note: Optional[str] = Field(None, max_length=2000)


@router.post("/review-queue/{review_id}/reject")
async def admin_reject_review(
    review_id: str,
    request: Request,
    body: Optional[ReviewReasonBody] = None,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
):
    verify_admin_secret(x_admin_secret)
    from api.routers.v1_pipeline import ReviewRejectBody, reject_review
    from services.quality import review_assignment as ra   # AA-1368: "fix"; the note is written by the reject's claim
    note = ra.fix_note(body.note if body else None)
    out = await reject_review(review_id=review_id, request=request, tenant=None, body=ReviewRejectBody(note=note))
    await _record_review_reason(request.app.state.pool, review_id, "reject", body.reason_code if body else None,
                                x_admin_user_id)
    await ra.record_decision(request.app.state.pool, review_id, "fix", has_note=bool(note),
                             actor=f"admin:{staff_id_of(request) or '-'}")
    return out


@router.post("/review-queue/{review_id}/supersede")
async def admin_supersede_review(
    review_id: str,
    request: Request,
    x_admin_secret: str = Header(None),
):
    """AA-242: đóng review_queue row cũ khi Regenerate tạo ra version mới publishable
    cho cùng tour. Khác 'rejected' (reviewer đánh giá xấu) — đây là tự động thay thế,
    không phải reviewer từ chối chất lượng."""
    verify_admin_secret(x_admin_secret)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        await refuse_closing_held(conn, request, review_id)   # AA-1393: a held row waits for an approver
        result = await conn.execute("""
            UPDATE silver_aa_internal.review_queue
            SET review_status = 'superseded'::review_status_enum
            WHERE id = $1::uuid AND review_status = 'pending'
        """, review_id)
    if result == "UPDATE 0":
        raise HTTPException(status_code=409, detail="review row not pending or not found")
    return {"status": "superseded", "review_id": review_id}


@router.post("/review-queue/{review_id}/dismiss")
async def admin_dismiss_review(
    review_id: str,
    request: Request,
    body: Optional[ReviewReasonBody] = None,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
):
    """AA-626: drop a stale failed version from the review queue WITHOUT editing content or
    publishing. Used when a tour already has an approved version in the Master Content pool and
    its older HITL version(s) are just noise the reviewer does not want to fix.

    Distinct from 'rejected' (reviewer judged content bad → mark_tour_rejected) and 'superseded'
    (auto-replaced by a newer regenerated version, AA-242). Same shape as admin_supersede_review:
    a pure review_status flip, no touch to generated_content, no process_export. Option A
    (AA-626): only hides THIS row — the _enqueue_review guard is scoped to 'pending', so a future
    rerun that fails the same tour can still enqueue a fresh pending row (a real new signal).
    AA-1428: stores who closed it (``reviewed_by``), so a person's answer never reads as a row nobody answered."""
    verify_admin_secret(x_admin_secret)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        await refuse_closing_held(conn, request, review_id)   # AA-1393: a held row waits for an approver
        result = await conn.execute("""
            UPDATE silver_aa_internal.review_queue
            SET review_status = 'dismissed'::review_status_enum, reviewed_at = NOW(), reviewed_by = $2
            WHERE id = $1::uuid AND review_status = 'pending'
        """, review_id, f"admin:{staff_id_of(request) or 'unknown'}")
    if result == "UPDATE 0":
        raise HTTPException(status_code=409, detail="review row not pending or not found")
    await _record_review_reason(pool, review_id, "dismiss", body.reason_code if body else None, x_admin_user_id)
    return {"status": "dismissed", "review_id": review_id}


@router.post("/review-queue/{review_id}/reopen")
async def admin_reopen_review(review_id: str, request: Request, x_admin_secret: str = Header(None)):
    """AA-1409: the undo of the daily pass's close of an older version (services/quality/review_expire.py). Puts a
    row that pass closed back to pending and writes one ``review.reopened`` audit row; the pass never closes it again.
    Administrators only (route policy: settings.write, the capability that sets cis.content.review.expire_live_days).
    404 unknown row; 409 ``not_closed_automatically`` (closed another way), ``tour_not_active`` (the tour is no longer
    live) or ``newer_pending_row`` (a newer version of the tour already waits)."""
    from services.quality import review_expire
    verify_admin_secret(x_admin_secret)
    if not _is_uuid(review_id):
        raise HTTPException(status_code=404, detail="review not found")
    actor = f"admin:{staff_id_of(request) or 'unknown'}"
    async with request.app.state.pool.acquire() as conn:
        try:
            out = await review_expire.reopen(conn, review_id, actor=actor)
        except review_expire.ReopenRefused as e:
            if e.code == "not_found":
                raise HTTPException(status_code=404, detail="review not found")
            raise HTTPException(status_code=409, headers={"X-Error-Code": e.code},
                                detail={"code": e.code, "message": review_expire.REOPEN_MESSAGES[e.code]})
    logger.info("review_reopened", review_id=review_id)
    return out
