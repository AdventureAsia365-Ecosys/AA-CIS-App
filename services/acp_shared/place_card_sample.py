"""AA-1402 part B (S318) — the weekly stratified sample of place cards, which replaced the 4,858-card review tile.

What it does ($0: database reads, one job row, admin bells; never a model call, never a rebuild):

* **Frame** (:data:`FRAME_SQL`): every place card still ``auto_checked`` (drafted and checked by the models, not yet
  judged by a person) that at least one live tour uses (``acp_contract.v_active_tour_atoms`` through
  ``acp_shared.atom_place_card``), with its number of live tours (the weight), its tours' countries and its facts.
* **Strata** (:func:`strata_of`): a card's era of creation, split at the drafting route / prompt changes
  (:data:`ERA_STARTS`: Sonnet S233, GPT-5.6 Luna S234, GPT-6 Luna CIS 286, the AA-784 identity rules S253; a newer
  change to ``a3_place_card`` / ``a3_place_card_check`` in ``shared.llm_role_config`` or ``shared.prompt_version``
  opens ``era_route_change``), and the flags ``new_card`` (created within ``.new_card_days``), ``identity_gap`` (empty
  locality or region: the fields the check clears; the clearing itself is not stored), ``country_mismatch`` (a tour
  using the card is in another country than the card's), ``generic_name`` (``place_cards.is_generic_name``) and
  ``thin_facts`` (at most ``.thin_max_facts`` facts). A card is drawn for ONE stratum, its first flag in
  :data:`FLAG_ORDER`, else its era; it carries all its labels.
* **Draw** (:func:`draw`): ``.size_per_week`` cards shared between the non-empty strata (:func:`allocate`: one each in
  order while cards are left, the rest by the strata's live-tour weight, largest remainder), weighted sampling without
  replacement inside a stratum (:func:`weighted_pick`, Efraimidis-Spirakis, seeded by the week so a re-run draws the
  same). Cards of an earlier sample inside ``.window_days`` are left out. The first draw after a route / prompt change
  takes ``.size_per_week`` EXTRA cards from ``era_route_change``. Baseline mode (:func:`baseline`): the ``.min_n``
  highest-weight cards of every stratum, before the first weekly run.
* **Sample record**: the job's result (``shared.job.result``, kind ``place_card_sample``) — no new table. The job id is
  the ``sample_id``.
* **Verdicts** go through the existing ``PATCH /admin/content-quality/place-cards/{id}`` with ``sample_id`` (and
  ``error_kind`` identity | fact on a reject): the route reads the card's stratum from the job result (:func:`member`)
  and writes it into the audit row (``details.source = 'weekly_sample'``, ``sample_id``, ``stratum``). Undo = another
  audited PATCH (the latest verdict per card and sample counts).
* **Evaluation** (:func:`evaluate`, after each draw and after each sample verdict): per stratum, the rejected share of
  its checked sample cards within ``.window_days``; above ``.rebuild_error_pct`` with at least ``.min_n`` checked cards
  it raises ONE admin bell per stratum and ISO week; a wrong identity raises one bell per card on its first occurrence.
  The bell is the exception: rebuilding stays the tech lead's click
  (``POST /admin/content-quality/place-cards/rebuild``).
"""
from __future__ import annotations

import json
import math
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

import structlog

from services.acp_shared import place_card_sample_settings as ps

logger = structlog.get_logger()

KIND = "place_card_sample"
SOURCE = "weekly_sample"                 # audit_log details.source of a verdict on a sampled card
SCHEDULER = "scheduler:place_card_sample"
TRIGGERS = ("schedule", "manual")
MODES = ("weekly", "baseline")
ERROR_KINDS = ("identity", "fact")
SCHEDULE_WEEKDAY, SCHEDULE_HOUR = 0, 3   # the week's sample is queued from Monday 03:00 UTC
STAGES = ("a3_place_card", "a3_place_card_check")
PLATFORM_TENANT_ID = "00000000-0000-0000-0000-000000000001"   # the platform sentinel tenant of the admin bells
BELL_ROLES = ["admin"]
EVENT_STRATUM = "platform.place_card_sample.stratum_over_threshold"
EVENT_IDENTITY = "platform.place_card_sample.identity_error"
PAGE = "/admin/places/cards"
_LOCK_KEY = 1_402_318_001                # advisory lock of the exception writes (two writers never double a bell)

NEW_CARD, IDENTITY_GAP, COUNTRY_MISMATCH, GENERIC_NAME, THIN_FACTS = (
    "new_card", "identity_gap", "country_mismatch", "generic_name", "thin_facts")
FLAG_ORDER = (NEW_CARD, IDENTITY_GAP, COUNTRY_MISMATCH, GENERIC_NAME, THIN_FACTS)
ROUTE_ERA = "era_route_change"
# The historical drafting eras (start of each, UTC): dates of record, not policy. S233 Sonnet drafts; S234 (CIS 222)
# GPT-5.6 Luna; CIS 286 GPT-6 Luna; AA-784 S253 the locality / region / status rules.
ERA_STARTS = (("era_sonnet", None),
              ("era_gpt56_luna", datetime(2026, 10, 14, tzinfo=timezone.utc)),
              ("era_gpt6_luna", datetime(2026, 10, 26, tzinfo=timezone.utc)),
              ("era_identity_rules", datetime(2026, 10, 28, tzinfo=timezone.utc)))

FRAME_SQL = """
SELECT pc.card_id::text AS card_id, pc.display_name, pc.locality, pc.region, pc.country, pc.facts, pc.created_at,
       count(DISTINCT a.tour_id) AS live_tours,
       array_remove(array_agg(DISTINCT rt.country), NULL) AS tour_countries
  FROM acp_shared.place_card pc
  JOIN acp_shared.atom_place_card apc ON apc.card_id = pc.card_id
  JOIN acp_contract.v_active_tour_atoms a ON a.atom_id = apc.atom_id
  JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = a.tour_id
 WHERE pc.status = 'auto_checked'
 GROUP BY pc.card_id
"""
ROUTE_CHANGE_SQL = """
SELECT greatest((SELECT max(updated_at) FROM shared.llm_role_config WHERE stage = ANY($1::text[])),
                (SELECT max(created_at) FROM shared.prompt_version WHERE stage = ANY($1::text[]))) AS changed_at
"""
EARLIER_SQL = """
SELECT id::text AS id, created_at, result FROM shared.job
 WHERE kind = $1 AND status = 'succeeded' AND created_at >= $2 AND id <> $3::uuid
 ORDER BY created_at DESC
"""
MEMBER_SQL = "SELECT result FROM shared.job WHERE id = $1::uuid AND kind = $2 AND status = 'succeeded'"
VERDICTS_SQL = """
WITH v AS (
    SELECT DISTINCT ON (details->>'sample_id', resource_id)
           resource_id, details->>'stratum' AS stratum, details->>'status' AS status,
           details->>'error_kind' AS error_kind
      FROM acp_shared.audit_log
     WHERE action = 'place_card.status' AND details->>'source' = $1 AND created_at >= $2
     ORDER BY details->>'sample_id', resource_id, created_at DESC
)
SELECT resource_id, stratum, status, error_kind FROM v WHERE status IN ('verified', 'rejected')
"""
BELL_SQL = """
INSERT INTO shared.notifications (tenant_id, actor_type, event_type, entity_type, entity_id, payload, target_roles)
SELECT $1::uuid, 'system', $2::varchar, 'place_card_sample', $3::varchar, $4::jsonb, $5::text[]
 WHERE NOT EXISTS (SELECT 1 FROM shared.notifications WHERE event_type = $2::varchar AND entity_id = $3::varchar)
RETURNING id
"""


# ── pure parts ──────────────────────────────────────────────────────────────────────────────────────────────────────

def iso_week(now: datetime) -> tuple[str, datetime]:
    """("YYYY-Www", Monday 00:00 UTC of that ISO week). Pure."""
    now = now.astimezone(timezone.utc)
    year, week, _ = now.isocalendar()
    start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return f"{year}-W{week:02d}", start


def due(now: datetime) -> bool:
    """Whether the scheduled sample of ``now``'s ISO week may be queued (from Monday 03:00 UTC). Pure."""
    _label, start = iso_week(now)
    return now.astimezone(timezone.utc) >= start + timedelta(days=SCHEDULE_WEEKDAY, hours=SCHEDULE_HOUR)


def week_key(label: str) -> str:
    """The idempotency key of the scheduled sample of one ISO week (one job a week)."""
    return f"{KIND}:{label}"


def eras(route_changed_at: Optional[datetime]) -> list[tuple[str, Optional[datetime]]]:
    """The eras in order of start; a route / prompt change after the last era of record opens ``era_route_change``."""
    out = list(ERA_STARTS)
    last = out[-1][1]
    if route_changed_at is not None and last is not None and route_changed_at > last:
        out.append((ROUTE_ERA, route_changed_at))
    return out


def era_of(created_at: datetime, era_list: list[tuple[str, Optional[datetime]]]) -> str:
    label = era_list[0][0]
    for name, start in era_list:
        if start is None or created_at >= start:
            label = name
    return label


def _norm_country(text: Optional[str]) -> str:
    return " ".join((text or "").split()).casefold()


def country_mismatch(card_country: Optional[str], tour_countries: Iterable[Optional[str]]) -> bool:
    """A tour using the card is in a country the card does not name (a border card "A / B" names both). Pure."""
    own = {_norm_country(p) for p in (card_country or "").split("/") if _norm_country(p)}
    tours = {_norm_country(c) for c in tour_countries if _norm_country(c)}
    return bool(own) and bool(tours - own)


@dataclass(frozen=True)
class Rules:
    """The values a draw uses (read once per job from the settings)."""
    now: datetime
    new_card_days: int
    thin_max_facts: int
    era_list: list = field(default_factory=lambda: list(ERA_STARTS))


def strata_of(card: dict, rules: Rules) -> list[str]:
    """Every stratum label of one frame row: its flags in :data:`FLAG_ORDER`, then its era. The first is the stratum
    it is drawn for. Pure."""
    from services.acp_shared import place_cards
    flags = []
    created = card["created_at"]
    if created >= rules.now - timedelta(days=rules.new_card_days):
        flags.append(NEW_CARD)
    if not (card.get("locality") or "").strip() or not (card.get("region") or "").strip():
        flags.append(IDENTITY_GAP)
    if country_mismatch(card.get("country"), card.get("tour_countries") or ()):
        flags.append(COUNTRY_MISMATCH)
    if place_cards.is_generic_name(card.get("display_name")):
        flags.append(GENERIC_NAME)
    if len(place_cards.stored_facts(card.get("facts"))) <= rules.thin_max_facts:
        flags.append(THIN_FACTS)
    return flags + [era_of(created, rules.era_list)]


def order_of(labels: Iterable[str]) -> list[str]:
    """The strata in draw order: the flags, then the eras newest first. Pure."""
    labels = set(labels)
    era_names = [name for name, _ in ERA_STARTS] + [ROUTE_ERA]
    flags = [f for f in FLAG_ORDER if f in labels]
    return flags + [e for e in reversed(era_names) if e in labels] + sorted(labels - set(FLAG_ORDER) - set(era_names))


def allocate(size: int, groups: dict[str, list[dict]], order: list[str]) -> dict[str, int]:
    """How many cards each stratum gives: one each in ``order`` while cards are left, then the rest by the strata's
    live-tour weight (largest remainder), never more than a stratum holds. Pure."""
    quota = {s: 0 for s in order}
    live = [s for s in order if groups.get(s)]
    left = max(0, int(size))
    for s in live:
        if left == 0:
            break
        quota[s], left = 1, left - 1
    while left > 0:
        open_ = [s for s in live if quota[s] < len(groups[s])]
        if not open_:
            break
        weight = {s: sum(max(1, int(c["live_tours"])) for c in groups[s]) for s in open_}
        total = sum(weight.values())
        share = {s: left * weight[s] / total for s in open_}
        give = {s: min(int(math.floor(share[s])), len(groups[s]) - quota[s]) for s in open_}
        rest = left - sum(give.values())
        for s in sorted(open_, key=lambda s: (-(share[s] - math.floor(share[s])), order.index(s))):
            if rest == 0:
                break
            if quota[s] + give[s] < len(groups[s]):
                give[s] += 1
                rest -= 1
        if not any(give.values()):
            break
        for s, n in give.items():
            quota[s] += n
        left = max(0, int(size)) - sum(quota.values())
    return quota


def weighted_pick(cards: list[dict], k: int, rng: random.Random) -> list[dict]:
    """``k`` cards without replacement, each with a chance growing with its live tours (Efraimidis-Spirakis). Pure for
    a given ``rng``; the cards are taken in card id order first so the draw does not depend on the SQL row order."""
    if k <= 0:
        return []
    keyed = []
    for c in sorted(cards, key=lambda c: c["card_id"]):
        w = max(1, int(c["live_tours"]))
        keyed.append((rng.random() ** (1.0 / w), c))
    keyed.sort(key=lambda t: t[0], reverse=True)
    return [c for _, c in keyed[:k]]


def _entry(card: dict, stratum: str, labels: list[str]) -> dict:
    return {"card_id": card["card_id"], "name": card.get("display_name"), "country": card.get("country"),
            "live_tours": int(card["live_tours"]), "stratum": stratum, "strata": labels}


def label_frame(frame: list[dict], rules: Rules) -> tuple[dict[str, list[dict]], dict[str, list[str]]]:
    """(cards grouped by the stratum each is drawn for, every card's labels). Pure."""
    groups: dict[str, list[dict]] = {}
    labels: dict[str, list[str]] = {}
    for c in frame:
        ls = strata_of(c, rules)
        labels[c["card_id"]] = ls
        groups.setdefault(ls[0], []).append(c)
    return groups, labels


def draw(frame: list[dict], rules: Rules, *, size: int, seed: str, exclude: Iterable[str] = (),
         extra_route_change: bool = False) -> dict:
    """The weekly draw from a frame. Returns {"cards": [...], "quota": {...}, "frame": {stratum: cards}}. Pure."""
    skip = set(exclude)
    groups, labels = label_frame([c for c in frame if c["card_id"] not in skip], rules)
    order = order_of(groups)
    quota = allocate(size, groups, order)
    rng = random.Random(seed)
    cards, taken = [], set()
    for s in order:
        for c in weighted_pick(groups[s], quota[s], rng):
            cards.append(_entry(c, s, labels[c["card_id"]]))
            taken.add(c["card_id"])
    extra = 0
    if extra_route_change:
        pool = [c for c in frame if c["card_id"] not in skip | taken and ROUTE_ERA in labels.get(c["card_id"], ())]
        for c in weighted_pick(pool, size, rng):
            cards.append(_entry(c, labels[c["card_id"]][0], labels[c["card_id"]]))
            extra += 1
    return {"cards": cards, "quota": {s: n for s, n in quota.items() if n}, "extra_route_change": extra,
            "frame": {s: len(groups[s]) for s in order}}


def baseline(frame: list[dict], rules: Rules, *, per_stratum: int) -> dict:
    """The baseline: the ``per_stratum`` highest-weight cards of every stratum (card id breaks ties). Pure."""
    groups, labels = label_frame(frame, rules)
    order = order_of(groups)
    cards, quota = [], {}
    for s in order:
        top = sorted(groups[s], key=lambda c: (-int(c["live_tours"]), c["card_id"]))[:per_stratum]
        quota[s] = len(top)
        cards += [_entry(c, s, labels[c["card_id"]]) for c in top]
    return {"cards": cards, "quota": quota, "extra_route_change": 0, "frame": {s: len(groups[s]) for s in order}}


def stratum_rates(verdicts: list[dict], *, min_n: int, error_pct: float) -> list[dict]:
    """Per stratum: checked cards, rejected cards, the rejected share and whether it is over the threshold (only with
    at least ``min_n`` checked cards). Pure."""
    by: dict[str, list[int]] = {}
    for v in verdicts:
        s = v.get("stratum") or "unknown"
        n_err = by.setdefault(s, [0, 0])
        n_err[0] += 1
        n_err[1] += 1 if v.get("status") == "rejected" else 0
    out = []
    for s in sorted(by):
        n, errors = by[s]
        pct = round(100.0 * errors / n, 2) if n else 0.0
        out.append({"stratum": s, "n": n, "errors": errors, "error_pct": pct,
                    "over": n >= min_n and pct > error_pct})
    return out


def identity_errors(verdicts: list[dict]) -> list[str]:
    """The cards whose latest sample verdict is a reject for a wrong identity. Pure."""
    return sorted({str(v["resource_id"]) for v in verdicts
                   if v.get("status") == "rejected" and v.get("error_kind") == "identity"})


def _result_dict(raw: Any) -> dict:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def sampled_ids(results: Iterable[Any]) -> set[str]:
    """Every card id of earlier samples' results. Pure."""
    out: set[str] = set()
    for r in results:
        for c in _result_dict(r).get("cards") or ():
            if isinstance(c, dict) and c.get("card_id"):
                out.add(str(c["card_id"]))
    return out


# ── database parts ──────────────────────────────────────────────────────────────────────────────────────────────────

async def load_frame(conn) -> list[dict]:
    return [dict(r) for r in await conn.fetch(FRAME_SQL)]


async def route_changed_at(conn) -> Optional[datetime]:
    return await conn.fetchval(ROUTE_CHANGE_SQL, list(STAGES))


async def member(conn, sample_id: str, card_id: str) -> Optional[dict]:
    """The card's entry in a sample (a succeeded ``place_card_sample`` job), else None."""
    raw = await conn.fetchval(MEMBER_SQL, sample_id, KIND)
    for c in _result_dict(raw).get("cards") or ():
        if isinstance(c, dict) and str(c.get("card_id")) == str(card_id):
            return c
    return None


LATEST_SAMPLE_SQL = """
SELECT id::text AS id, created_at, result FROM shared.job
 WHERE kind = $1 AND status = 'succeeded' AND jsonb_array_length(COALESCE(result->'cards', '[]'::jsonb)) > 0
 ORDER BY created_at DESC LIMIT 1
"""
SAMPLE_BY_ID_SQL = "SELECT id::text AS id, created_at, result FROM shared.job WHERE id = $1::uuid AND kind = $2 " \
                   "AND status = 'succeeded'"
SAMPLE_CARDS_SQL = """
SELECT pc.card_id::text AS card_id, pc.display_name, pc.locality, pc.region, pc.country, pc.status, pc.verified_by,
       pc.verified_at, pc.naming_note, pc.facts,
       (SELECT count(*) FROM acp_shared.atom_place_card a WHERE a.card_id = pc.card_id) AS atoms
  FROM acp_shared.place_card pc WHERE pc.card_id = ANY($1::uuid[])
"""
SAMPLE_VERDICTS_SQL = """
SELECT DISTINCT ON (resource_id) resource_id, details->>'status' AS status, details->>'error_kind' AS error_kind,
       actor, created_at
  FROM acp_shared.audit_log
 WHERE action = 'place_card.status' AND details->>'source' = $1 AND details->>'sample_id' = $2
 ORDER BY resource_id, created_at DESC
"""


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


async def read_sample(conn, sample_id: str = "latest") -> Optional[dict]:
    """A weekly sample for review: its id (the ``sample_id`` a verdict sends), week, mode and each card with its
    stratum, what the reviewer judges (naming note, facts, atoms), the card's current status and its latest sampled
    verdict. ``latest`` = the newest succeeded sample that
    drew cards (a week skipped by the kill switch draws none). None when there is no such sample. Raises
    :class:`VerdictError` for a malformed id."""
    from services.acp_shared import place_cards
    if str(sample_id).strip().lower() == "latest":
        job_row = await conn.fetchrow(LATEST_SAMPLE_SQL, KIND)
    else:
        try:
            sid = str(uuid.UUID(str(sample_id).strip()))
        except ValueError:
            raise VerdictError("sample_id must be 'latest' or a weekly sample id (uuid)")
        job_row = await conn.fetchrow(SAMPLE_BY_ID_SQL, sid, KIND)
    if job_row is None:
        return None
    result = _result_dict(job_row["result"])
    entries = [c for c in result.get("cards") or () if isinstance(c, dict) and c.get("card_id")]
    ids = []
    for c in entries:
        try:
            ids.append(str(uuid.UUID(str(c["card_id"]))))
        except ValueError:
            continue
    cards = {r["card_id"]: dict(r) for r in await conn.fetch(SAMPLE_CARDS_SQL, ids)} if ids else {}
    verdicts = {str(r["resource_id"]): dict(r) for r in await conn.fetch(SAMPLE_VERDICTS_SQL, SOURCE, job_row["id"])}
    out = []
    for c in entries:
        cid = str(c["card_id"])
        card, verdict = cards.get(cid) or {}, verdicts.get(cid)
        out.append({
            "card_id": cid, "stratum": c.get("stratum"), "strata": c.get("strata") or [],
            "display_name": card.get("display_name"), "locality": card.get("locality"), "region": card.get("region"),
            "country": card.get("country"), "status": card.get("status"), "verified_by": card.get("verified_by"),
            "verified_at": _iso(card.get("verified_at")), "naming_note": card.get("naming_note"),
            "facts": place_cards.stored_facts(card.get("facts")), "atoms": card.get("atoms") or 0,
            "sampled_verdict": None if verdict is None else {
                "status": verdict["status"], "error_kind": verdict["error_kind"], "actor": verdict["actor"],
                "at": _iso(verdict["created_at"])},
        })
    return {"sample_id": job_row["id"], "created_at": _iso(job_row["created_at"]), "mode": result.get("mode"),
            "week": result.get("week"), "quota": result.get("quota") or {}, "total": len(out),
            "checked": sum(1 for c in out if c["sampled_verdict"] is not None), "cards": out}


class VerdictError(ValueError):
    """A place card verdict the PATCH refuses (422)."""


STATUSES = ("verified", "rejected", "auto_checked")


async def verdict_details(conn, card_id: str, status: str, sample_id: Optional[str],
                          error_kind: Optional[str]) -> dict:
    """The checks of a place card verdict and, for a card of a weekly sample, the audit fields it adds
    (``source``, ``sample_id``, ``stratum`` read from the sample, ``error_kind``); {} for an ordinary verdict.
    Raises :class:`VerdictError` for a bad status, an error kind without a sample or not on a reject, a malformed sample
    id or a card that is not in that sample."""
    if status not in STATUSES:
        raise VerdictError("status must be verified, rejected or auto_checked")
    if error_kind is not None:
        if error_kind not in ERROR_KINDS:
            raise VerdictError("error_kind must be identity or fact")
        if sample_id is None or status != "rejected":
            raise VerdictError("error_kind goes only with a reject of a sampled card")
    if sample_id is None:
        return {}
    try:
        sid = str(uuid.UUID(str(sample_id).strip()))
    except ValueError:
        raise VerdictError("sample_id must be a weekly sample id (uuid)")
    entry = await member(conn, sid, card_id)
    if entry is None:
        raise VerdictError("This card is not in that weekly sample")
    out = {"source": SOURCE, "sample_id": sid, "stratum": entry.get("stratum")}
    return out | ({"error_kind": error_kind} if error_kind else {})


async def run_sample(pool, *, job_id: str, mode: str, week: Optional[str], now: Optional[datetime] = None) -> dict:
    """One sample: the kill switch, the frame, the draw (or the baseline), then the evaluation. Returns the job result
    (the sample record)."""
    now = now or datetime.now(timezone.utc)
    if not ps.enabled():
        logger.info("place_card_sample_skipped", job_id=job_id, reason="disabled")
        return {"skipped": "disabled", "mode": mode, "week": week, "cards": []}
    values = ps.snapshot()
    async with pool.acquire() as conn:
        changed = await route_changed_at(conn)
        frame = await load_frame(conn)
        since = now - timedelta(days=values["window_days"])
        earlier = [dict(r) for r in await conn.fetch(EARLIER_SQL, KIND, since, job_id)]
    rules = Rules(now=now, new_card_days=values["new_card_days"], thin_max_facts=values["thin_max_facts"],
                  era_list=eras(changed))
    if mode == "baseline":
        out = baseline(frame, rules, per_stratum=values["min_n"])
    else:
        last_at = earlier[0]["created_at"] if earlier else None
        extra = changed is not None and ROUTE_ERA in dict(rules.era_list) and (last_at is None or changed > last_at)
        out = draw(frame, rules, size=values["size_per_week"], seed=week_key(week or job_id),
                   exclude=sampled_ids(e["result"] for e in earlier), extra_route_change=extra)
    evaluation = await evaluate(pool, now=now)
    result = {"mode": mode, "week": week, "sample_id": job_id, "drawn": len(out["cards"]), "cards": out["cards"],
              "quota": out["quota"], "extra_route_change": out["extra_route_change"], "frame": out["frame"],
              "route_changed_at": changed.isoformat() if changed else None, "settings": values,
              "evaluation": evaluation}
    logger.info("place_card_sample_drawn", job_id=job_id, mode=mode, drawn=result["drawn"], quota=out["quota"],
                exceptions=evaluation.get("exceptions_raised"))
    return result


async def evaluate(pool, *, now: Optional[datetime] = None) -> dict:
    """The strata's error shares from the sample verdicts and the exceptions they raise (one admin bell per stratum
    over the threshold and ISO week; one per card with a wrong identity). Never enqueues a job, never calls a model."""
    now = now or datetime.now(timezone.utc)
    min_n, error_pct, window = ps.min_n(), ps.rebuild_error_pct(), ps.window_days()
    label, _start = iso_week(now)
    async with pool.acquire() as conn:
        rows = [dict(r) for r in await conn.fetch(VERDICTS_SQL, SOURCE, now - timedelta(days=window))]
        rates = stratum_rates(rows, min_n=min_n, error_pct=error_pct)
        wrong = identity_errors(rows)
        raised = []
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK_KEY)
            for r in rates:
                if not r["over"]:
                    continue
                payload = {"title": "Place card sample: a group has too many wrong cards",
                           "message": (f"{r['errors']} of {r['n']} checked cards in group {r['stratum']} are wrong "
                                       f"({r['error_pct']} %, over {error_pct} %). Decide whether to rebuild them; "
                                       "nothing is rebuilt automatically."),
                           "link": PAGE, "stratum": r["stratum"], "n": r["n"], "errors": r["errors"],
                           "error_pct": r["error_pct"], "threshold_pct": error_pct, "week": label}
                if await conn.fetchval(BELL_SQL, PLATFORM_TENANT_ID, EVENT_STRATUM, f"{r['stratum']}:{label}",
                                       json.dumps(payload), BELL_ROLES):
                    raised.append(f"{r['stratum']}:{label}")
            for card_id in wrong:
                payload = {"title": "Place card sample: a card names the wrong place",
                           "message": "A sampled place card was rejected for a wrong identity. Check where else the "
                                      "same draft rule may have failed; nothing is rebuilt automatically.",
                           "link": PAGE, "card_id": card_id}
                if await conn.fetchval(BELL_SQL, PLATFORM_TENANT_ID, EVENT_IDENTITY, f"identity:{card_id}",
                                       json.dumps(payload), BELL_ROLES):
                    raised.append(f"identity:{card_id}")
    return {"strata": rates, "identity_errors": wrong, "exceptions_raised": len(raised), "raised": raised,
            "min_n": min_n, "threshold_pct": error_pct, "window_days": window}


async def evaluate_safe(pool) -> Optional[dict]:
    """:func:`evaluate` after a sample verdict: best-effort, never fails the verdict."""
    try:
        return await evaluate(pool)
    except Exception as e:  # noqa: BLE001 — the verdict is stored; the next verdict or the weekly run evaluates again
        logger.warning("place_card_sample_evaluate_failed", error=f"{type(e).__name__}: {e}"[:200])
        return None


async def _main(argv=None) -> int:
    """Manual run (ECS exec, orchestrator): ``enqueue [--baseline] --confirm CONFIRM`` queues one sample ($0)."""
    import argparse

    import asyncpg

    from shared.secrets import get_database_url
    p = argparse.ArgumentParser(description="AA-1402 weekly place card sample")
    p.add_argument("cmd", choices=("enqueue",))
    p.add_argument("--baseline", action="store_true", help="the min_n highest-weight cards of every stratum")
    p.add_argument("--confirm", default=None, help="CONFIRM (queues one sample job; no model call)")
    a = p.parse_args(argv)
    if a.confirm != "CONFIRM":
        print("enqueue queues a sample job: add --confirm CONFIRM")
        return 2
    pool = await asyncpg.create_pool(get_database_url().strip(), ssl="require", min_size=1, max_size=2)
    try:
        from services.jobs import place_card_sample_job  # noqa: F401  (registers the kind)
        from shared.jobs.registry import enqueue
        job_id, created = await enqueue(pool, KIND, {"trigger": "manual",
                                                     "mode": "baseline" if a.baseline else "weekly"},
                                        created_by="cli:place-card-sample")
        print(json.dumps({"job_id": job_id, "created": created}))
        return 0
    finally:
        await pool.close()


__all__ = ["ERA_STARTS", "ERROR_KINDS", "EVENT_IDENTITY", "EVENT_STRATUM", "FLAG_ORDER", "KIND", "MODES",
           "ROUTE_ERA", "Rules", "SOURCE", "STATUSES", "TRIGGERS", "VerdictError", "allocate", "baseline",
           "country_mismatch", "draw", "due", "era_of", "eras", "evaluate", "evaluate_safe", "identity_errors",
           "iso_week", "label_frame", "load_frame", "member", "order_of", "route_changed_at", "run_sample",
           "sampled_ids", "strata_of", "stratum_rates", "verdict_details", "week_key", "weighted_pick"]

if __name__ == "__main__":
    import asyncio
    raise SystemExit(asyncio.run(_main()))
