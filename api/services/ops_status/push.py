"""AA-1198 (item 1) — the SEV1 / SEV2 push of the Ecosystem status page: when a Needs-attention item first reaches the
severity floor, tell people through the existing alert path, the admin bell (``shared.notifications``, roles admin)
and one e-mail on the alerts SNS topic (``ALERTS_TOPIC_ARN``, the topic and recipients of the in-app ops checks,
``shared/ops_checks.py``), at most once per item per episode.

Run by the job kind ``ops_status_sample`` after each 5-minute tick (services/jobs/ops_status_sample_job.py), on the
worker. It builds the SAME verdict the page shows (``build_status``, the page's default range 24 h) inside
:func:`api.services.ops_overview.cache.cache_only`: the CloudWatch sections come from the page's own Redis cache when a
viewer opened the page in the last 5 minutes and are left out otherwise, so the push never adds an AWS read ($0). The
items it always sees: health checks, ECS services and failed rollouts, alarm events of the sampler, the job queue, the
database rows, AI spend caps, SLO / external check items when cached, delivery. A CloudWatch alarm already e-mails its
own topic in real time, so an item that depends on CloudWatch alone is not lost when the cache is cold.

**Episode.** One ``acp_shared.ops_event`` row of kind ``status_push`` per item and episode (CIS 509 widens the kind
CHECK; no new table): created the first tick the item is at or above the floor, ``details`` keeps ``last_seen``,
``notified_at``, ``notified_severity`` and the e-mail outcome; ended (``ended_at``) once the item has been gone (or
below the floor) for ``cis.ops.status_push_clear_minutes``. An episode whose item comes from a source this tick could
not see (:func:`blind`: a CloudWatch section the cache-only build left out, or a section that did not answer) is
neither closed nor its clock advanced, so a persisting SEV2 is not notified again each time a viewer warms the cache.
When the item's source is seen again and the item is absent, the clear clock restarts at that first visible tick (no
early close after a blind spell). Rows the tick could not see inside an answering section (a service or health check
with no fresh sample, a queue that did not answer) and the verdict's own ``unknown`` sources count as blind too.
The row is also the timeline's "Notified" marker.

**Rules** (:func:`plan`, pure):
- an item at or above the floor (``cis.ops.status_push_floor``: sev2 = SEV1 and SEV2, sev1 = SEV1 only) that is
  ``open`` notifies once; acked / snoozed / muted items never notify while set aside (an ack that ends with the item
  still there notifies then, once);
- an item that escalates (SEV2 notified, now SEV1) notifies once more: a SEV1 is news even after a SEV2;
- ``cis.ops.status_push_enabled`` off: nothing is sent, open episodes still end on their clock.

Fail closed: when the ack / snooze / mute read failed (``acks.read_ok`` false), the pass sends nothing that tick.

The open episodes are read after taking an advisory lock, and the bell and the episode update share that transaction
(``concurrency=1`` on the job kind as well), so two passes never both notify one item. The e-mail is published after
the commit. Delivery is at least once: each attempt is counted ("sending") before the publish; a failed publish is
retried on the next ticks, at most ``EMAIL_ATTEMPTS`` attempts; one left "pending" (never attempted) is retried; one
left "sending" (published, or not, before the pass was cut off or its state write failed) is retried at most once, so
an e-mail is sent at most twice. ``ALERTS_TOPIC_ARN`` unset: bell only.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

import structlog

from shared import ops_status_thresholds as th

logger = structlog.get_logger()

KIND = "status_push"
EVENT_TYPE = "platform.ops_status.push"   # NOT platform.ops_check.*: the page reads those bells as SEV3 items
RANGE_KEY = "24h"   # the page's default range (ranges.DEFAULT_PRESET): its cache is the one viewers warm
EMAIL_ATTEMPTS = 3  # technical-constant: e-mail retries of one episode on later ticks
EMAIL_PENDING_S = 120  # technical-constant: a "pending" e-mail older than this was cut off before its publish
# Where an item comes from (its id prefix): the section of build_status that must have answered for its absence to
# mean "resolved". CloudWatch-backed items also need the cache-only read to have hit (CW_PREFIXES).
SECTION_OF = (("health-", "apps"), ("errors-", "signals"), ("p95-", "signals"), ("4xx-", "signals"),
              ("svc-", "runtimes"), ("queue-", "jobs"), ("res-", "resources"), ("ai-", "ai"),
              ("forecast-", "forecast"), ("anomaly-", "anomaly"), ("slo-", "slo"), ("external-", "external"),
              ("guard-", "delivery"), ("main-", "delivery"), ("alarm-", "events"), ("rollout-", "events"),
              ("drill-", "events"), ("check-", "events"))
CW_PREFIXES = ("errors-", "p95-", "4xx-", "res-", "slo-", "forecast-rds_free")
SEV_RANK = {"sev1": 0, "sev2": 1, "sev3": 2}
PAGE = "/admin/overview"
_LOCK_KEY = 1_198_000_001   # technical-constant: advisory lock of one push run

OPEN_SQL = """
    SELECT event_id, subject, severity, title, occurred_at, details FROM acp_shared.ops_event
     WHERE kind = 'status_push' AND ended_at IS NULL
"""
INSERT_SQL = """
    INSERT INTO acp_shared.ops_event (occurred_at, ended_at, kind, severity, app, subject, title, detail, details,
                                      dedupe_key, job_id)
    VALUES ($1, NULL, 'status_push', $2, $3, $4, $5, NULL, $6::jsonb, $7, $8::uuid)
    ON CONFLICT (dedupe_key) DO NOTHING
    RETURNING event_id
"""
UPDATE_SQL = """
    UPDATE acp_shared.ops_event SET details = $2::jsonb, severity = $3, title = $4, updated_at = now()
     WHERE event_id = $1 AND ended_at IS NULL
"""
CLOSE_SQL = """
    UPDATE acp_shared.ops_event SET ended_at = greatest($2::timestamptz, occurred_at), updated_at = now()
     WHERE event_id = $1 AND ended_at IS NULL
"""


def _aware(t: Any) -> Optional[datetime]:
    if isinstance(t, datetime):
        return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    if isinstance(t, str) and t:
        try:
            return _aware(datetime.fromisoformat(t.replace("Z", "+00:00")))
        except ValueError:
            return None
    return None


def _details(v: Any) -> dict:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return {}
    return dict(v) if isinstance(v, dict) else {}


def at_floor(severity: Optional[str], floor: str) -> bool:
    """The item's severity is at or above the floor (sev1 outranks sev2). Pure."""
    return SEV_RANK.get(severity or "", 9) <= SEV_RANK.get(floor, 0)


def blind(item_id: str, unseen: set[str], cache_missed: bool, ids: frozenset | set = frozenset()) -> bool:
    """True when this tick could not see the source of ``item_id``: its section did not answer (``unseen``), its own row
    was not measured (``ids``), or it is CloudWatch-backed and the cache-only read missed. An unknown prefix is blind
    when any section was unseen. Pure."""
    if item_id in ids or (cache_missed and item_id.startswith(CW_PREFIXES)):
        return True
    for prefix, section in SECTION_OF:
        if item_id.startswith(prefix):
            return section in unseen
    return bool(unseen)


def plan(items: list[dict], episodes: list[dict], now: datetime, rules: dict,
         is_blind: Optional[Callable[[str], bool]] = None) -> dict:
    """What this tick does. ``items``: the verdict's attention list; ``episodes``: the open ``status_push`` rows
    ({event_id, subject, severity, occurred_at, details}). Returns {create: [item], notify: [(item, episode or None)],
    touch: [(episode, item)], close: [episode]}. Pure.

    ``create`` items with ``notify`` true are notified in the same step (their episode does not exist yet)."""
    now = _aware(now) or datetime.now(timezone.utc)
    floor = rules.get("floor") or "sev1"
    by_item = {e["subject"]: e for e in episodes}
    present: dict[str, dict] = {}
    for i in items:
        if at_floor(i.get("severity"), floor) and i.get("id") and i["id"] not in present:
            present[i["id"]] = i
    out: dict[str, list] = {"create": [], "notify": [], "touch": [], "close": [], "blind": [], "restart": []}
    enabled = bool(rules.get("enabled"))
    for iid, item in present.items():
        ep = by_item.get(iid)
        is_open = item.get("status") == "open"
        if ep is None:
            out["create"].append({**item, "_notify": enabled and is_open})
            continue
        out["touch"].append((ep, item))
        d = _details(ep.get("details"))
        if not (enabled and is_open):
            continue
        was = d.get("notified_severity")
        if was is None or SEV_RANK.get(item.get("severity") or "", 9) < SEV_RANK.get(was, 9):
            out["notify"].append((item, ep))
    _absent([ep for ep in episodes if ep["subject"] not in present], now, rules, is_blind, out)
    return out


def _absent(episodes: list[dict], now: datetime, rules: dict, is_blind: Optional[Callable[[str], bool]],
            out: dict) -> None:
    """The open episodes whose item is not on the page this tick: blind (kept, clock unchanged), restart (first
    visible tick after a blind spell: the clear clock starts now) or close (gone for the clear minutes). Pure."""
    clear = timedelta(minutes=int(rules.get("clear_minutes") or 0))
    for ep in episodes:
        d = _details(ep.get("details"))
        if is_blind and is_blind(ep["subject"]):
            out["blind"].append(ep)
        elif d.get("blind"):
            out["restart"].append(ep)
        elif now - (_aware(d.get("last_seen")) or _aware(ep.get("occurred_at")) or now) >= clear:
            out["close"].append(ep)


def email_due(d: dict, now: Optional[datetime] = None) -> bool:
    """An episode that notified but whose e-mail failed, or stayed "pending" longer than ``EMAIL_PENDING_S`` (the pass
    was cut off between its commit and the publish), with attempts left. Pure."""
    attempts = int(d.get("email_attempts") or 0)
    if not d.get("notified_at") or attempts >= EMAIL_ATTEMPTS:
        return False
    if d.get("email") == "failed":
        return True
    at = _aware(d.get("notified_at"))
    old = now is not None and at is not None and (_aware(now) - at).total_seconds() > EMAIL_PENDING_S
    # "pending": never attempted (safe to send); "sending": maybe sent already, one retry only (at most two e-mails)
    return old and ((d.get("email") == "pending" and attempts == 0) or (d.get("email") == "sending" and attempts < 2))


def admin_link(item: dict) -> str:
    from shared.ops_checks import admin_base_url
    from urllib.parse import urlencode

    q = {"range": RANGE_KEY, "sev": item.get("severity") or ""}
    if item.get("app") and item["app"] != "shared":
        q["apps"] = item["app"]
    return f"{admin_base_url()}{PAGE}?{urlencode(q)}"


def render(item: dict, escalated_from: Optional[str] = None, environment: Optional[str] = None) -> tuple[str, str]:
    """(subject, text) of the e-mail: subject <= 100 ASCII characters (SNS limit). Pure but for the env defaults."""
    env = environment or os.environ.get("ENVIRONMENT", "dev")
    sev = str(item.get("severity") or "").upper()
    subject = f"[AA-CIS {env}] {sev} on the status page: {item.get('title') or item.get('id')}"[:100]
    lines = [f"{sev} {item.get('title') or item.get('id')}" + (f" (was {escalated_from.upper()})" if escalated_from
                                                                   else ""), ""]
    if item.get("detail"):
        lines += [str(item["detail"])[:1000], ""]
    lines += [f"App: {item.get('app') or 'shared'}", f"Since: {item.get('since') or 'this check'}",
              f"Source: {item.get('source') or '-'}", "", f"Open: {admin_link(item)}",
              "Acknowledge, snooze or mute it on the page; the push sends once per item and episode (AA-1198, "
              "settings cis.ops.status_push_*). The same alert is in the admin notification bell."]
    return subject.encode("ascii", "replace").decode("ascii"), "\n".join(lines)


def _bell_payload(item: dict, escalated_from: Optional[str]) -> str:
    sev = str(item.get("severity") or "").upper()
    title = f"{sev}: {item.get('title') or item.get('id')}"[:200]
    msg = (f"Needs attention on the status page{f' (was {escalated_from.upper()})' if escalated_from else ''}. "
           "Open Ecosystem status to acknowledge it.")
    return json.dumps({"title": title, "message": msg, "item_id": item.get("id"), "severity": item.get("severity"),
                       "app": item.get("app"), "link": PAGE}, default=str)


def _episode_details(item: dict, now: datetime, prev: Optional[dict] = None) -> dict:
    d = dict(prev or {})
    d.update({"item_id": item.get("id"), "last_seen": now.isoformat(), "status": item.get("status"),
              "source": item.get("source"), "blind": False})
    return d


def view_of(status: dict, misses: list) -> dict:
    """What the push needs from a cache-only build: the items, whether acks were read, which sections did not answer
    and whether a cache-only read missed. Pure."""
    v = status.get("verdict") or {}
    secs = status.get("sections") or {}
    unseen = {k for k, sec in secs.items() if not (isinstance(sec, dict) and sec.get("status") == "ok")}
    unseen |= set(v.get("unknown") or [])
    return {"items": list(v.get("attention") or []), "status": v.get("status"),
            "acks_ok": bool((status.get("acks") or {}).get("read_ok")), "unseen": unseen,
            "cache_missed": bool(misses), "blind_ids": unseen_rows(secs)}


def _data(secs: dict, name: str) -> Any:
    sec = secs.get(name)
    return sec.get("data") if isinstance(sec, dict) and sec.get("status") == "ok" else None


def unseen_rows(secs: dict) -> set[str]:
    """The item ids whose own row was not measured inside an answering section: a service with no fresh sample, an
    app health check with no fresh sample, a job queue that did not answer. Pure."""
    out: set[str] = set()
    for r in (_data(secs, "runtimes") or {}).get("rows") or []:
        if r.get("kind") == "ecs_service" and r.get("state") not in ("ok", "warn", "degraded", "down"):
            out.add(f"svc-{r.get('subject')}")
    for a in _data(secs, "apps") or []:
        if (a.get("health") or {}).get("state") not in ("ok", "degraded", "down"):
            out.add(f"health-{a.get('app')}")
    for q in (_data(secs, "jobs") or {}).get("queues") or []:
        if q.get("status") != "ok":
            out.add(f"queue-{q.get('id')}")
    return out


async def _items(pool: Any, redis: Any, now: datetime) -> dict:
    from api.services import ops_status
    from api.services.ops_overview import cache

    with cache.cache_only() as misses:
        status = await ops_status.build_status(pool, redis, range_key=RANGE_KEY, now=now)
    return view_of(status, misses)


async def _notify_in_tx(conn: Any, item: dict, now: datetime, details: dict, escalated_from: Optional[str]) -> dict:
    from shared.ops_checks import BELL_ROLES, BELL_SQL, PLATFORM_TENANT_ID

    bell_id = await conn.fetchval(BELL_SQL, PLATFORM_TENANT_ID, EVENT_TYPE, str(item["id"])[:200],
                                  _bell_payload(item, escalated_from), BELL_ROLES)
    return {**details, "notified_at": now.isoformat(), "notified_severity": item.get("severity"), "bell_id": bell_id,
            "notifications": int(details.get("notifications") or 0) + 1, "email": "pending",
            "email_attempts": 0, "escalated_from": escalated_from}


def _title(item: dict) -> str:
    return f"Notified: {str(item.get('severity') or '').upper()} {item.get('title') or item.get('id')}"[:300]


async def _publish(item: dict, escalated_from: Optional[str], client: Any,
                   client_factory: Callable[[], Any]) -> str:
    from shared.ops_checks import topic_arn

    arn = topic_arn()
    if not arn:
        logger.info("ops_status_push_email_not_configured", item=item.get("id"), hint="set ALERTS_TOPIC_ARN")
        return "not_configured"
    subject, text = render(item, escalated_from)
    try:
        sns = client if client is not None else await asyncio.to_thread(client_factory)
        await asyncio.to_thread(sns.publish, TopicArn=arn, Subject=subject, Message=text)
    except Exception as e:  # noqa: BLE001 — retried on the next ticks of the episode
        logger.warning("ops_status_push_email_failed", item=item.get("id"), error=type(e).__name__)
        return "failed"
    return "sent"


async def _create(conn: Any, item: dict, now: datetime, job_id: Optional[str]) -> Optional[int]:
    """A new episode (notified in the same step when ``item["_notify"]``). Returns its event id."""
    d = _episode_details(item, now)
    if item.get("_notify"):
        d = await _notify_in_tx(conn, item, now, d, None)
    sev = str(item.get("severity") or "").upper()
    title = _title(item) if item.get("_notify") else f"Watching: {sev} {item.get('title') or item['id']}"[:300]
    key = f"status_push:{item['id']}:{now.isoformat()}"[:300]
    return await conn.fetchval(INSERT_SQL, now, item.get("severity"), item.get("app") or "shared",
                               str(item["id"])[:255], title, json.dumps(d, default=str), key, job_id)


async def _touch(conn: Any, ep: dict, item: dict, now: datetime, notify: bool) -> Optional[tuple]:
    """Refresh an open episode; notify it when ``notify``. Returns (item, escalated_from, event_id) to e-mail, or
    None."""
    d = _episode_details(item, now, _details(ep.get("details")))
    title, mail = None, None
    if notify:
        was = d.get("notified_severity")
        d = await _notify_in_tx(conn, item, now, d, was)
        mail, title = (item, was, ep["event_id"]), _title(item)
    elif email_due(d, now):
        mail = (item, d.get("escalated_from"), ep["event_id"])
    sev = item.get("severity") if item.get("severity") in SEV_RANK else ep["severity"]
    await conn.execute(UPDATE_SQL, ep["event_id"], json.dumps(d, default=str), sev,
                       title or ep.get("title") or _title(item))
    return mail


MARK_SQL = """
    UPDATE acp_shared.ops_event SET details = details || $2::jsonb, updated_at = now()
     WHERE event_id = $1 AND ended_at IS NULL
"""


async def _mark(conn: Any, p: dict, now: datetime) -> None:
    """A blind episode is marked (once); the first visible tick after it restarts the clear clock."""
    for ep in p["blind"]:
        if not _details(ep.get("details")).get("blind"):
            await conn.execute(MARK_SQL, ep["event_id"], json.dumps({"blind": True}))
    for ep in p["restart"]:
        await conn.execute(MARK_SQL, ep["event_id"], json.dumps({"blind": False, "last_seen": now.isoformat()}))


async def _apply(pool: Any, view: dict, rules: dict, now: datetime, job_id: Optional[str],
                 out: dict) -> list[tuple]:
    """Under the advisory lock: read the open episodes, plan, write, in one transaction; the (item, escalated_from,
    event_id) to e-mail after it."""
    sent: list[tuple] = []
    unseen, missed = set(view.get("unseen") or ()), bool(view.get("cache_missed"))
    ids = frozenset(view.get("blind_ids") or ())
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK_KEY)
            episodes = [dict(r) for r in await conn.fetch(OPEN_SQL)]
            p = plan(view["items"], episodes, now, rules, lambda iid: blind(iid, unseen, missed, ids))
            notify_ids = {ep["event_id"] for _, ep in p["notify"]}
            for item in p["create"]:
                eid = await _create(conn, item, now, job_id)
                out["created"] += 1
                if item.get("_notify") and eid:
                    sent.append((item, None, eid))
                    out["notified"] += 1
            for ep, item in p["touch"]:
                mail = await _touch(conn, ep, item, now, ep["event_id"] in notify_ids)
                if mail:
                    sent.append(mail)
                    out["notified"] += int(ep["event_id"] in notify_ids)
            await _mark(conn, p, now)
            for ep in p["close"]:
                await conn.execute(CLOSE_SQL, ep["event_id"], now)
                out["closed"] += 1
    return sent


EMAIL_STATE_SQL = """
    UPDATE acp_shared.ops_event
       SET details = details || jsonb_build_object(
               'email', $2::text, 'email_attempts', coalesce((details->>'email_attempts')::int, 0) + $3),
           updated_at = now()
     WHERE event_id = $1
"""


async def _mail(pool: Any, sent: list[tuple], sns_client: Any, factory: Callable[[], Any]) -> list[str]:
    """Publish each e-mail and record its outcome on the episode (attempts counted)."""
    results = []
    for item, was, eid in sent:
        try:   # count the attempt first: a crash after the publish then retries at most once ("sending")
            await pool.execute(EMAIL_STATE_SQL, eid, "sending", 1)
        except Exception as e:  # noqa: BLE001 — without the count the publish could repeat: skip it this tick
            logger.warning("ops_status_push_email_state_failed", event_id=eid, error=type(e).__name__)
            continue
        res = await _publish(item, was, sns_client, factory)
        results.append(res)
        try:
            await pool.execute(EMAIL_STATE_SQL, eid, res, 0)
        except Exception as e:  # noqa: BLE001 — the bell is in; "sending" is retried at most once
            logger.warning("ops_status_push_email_state_failed", event_id=eid, error=type(e).__name__)
    return results


async def run(pool: Any, redis: Any = None, *, now: Optional[datetime] = None, job_id: Optional[str] = None,
              view: Optional[dict] = None, sns_client: Any = None,
              client_factory: Optional[Callable[[], Any]] = None) -> dict:
    """One push pass after a sampler tick. Never raises past a database error (the job logs it). ``view`` (the
    :func:`view_of` shape) and ``sns_client`` are for tests."""
    import asyncpg

    from shared.ops_checks import sns_client as default_factory

    now = _aware(now) or datetime.now(timezone.utc)
    rules = th.push()
    if view is None:
        view = await _items(pool, redis, now)
    out = {"status": "on" if rules["enabled"] else "off", "floor": rules["floor"], "created": 0, "notified": 0,
           "closed": 0, "verdict": view.get("status"), "blind": sorted(view.get("unseen") or ())[:12],
           "cache_missed": bool(view.get("cache_missed"))}
    if not view.get("acks_ok"):
        # fail closed: with the ack / snooze / mute state unknown every item looks open; send nothing this tick
        logger.warning("ops_status_push_acks_unavailable")
        return {**out, "status": "acks_unavailable"}
    try:
        sent = await _apply(pool, view, rules, now, job_id, out)
    except asyncpg.exceptions.CheckViolationError:
        # before CIS 509 the ops_event kind CHECK refuses 'status_push': nothing was written (one transaction)
        return {**out, "status": "not_migrated", "created": 0, "notified": 0, "closed": 0}
    emails = await _mail(pool, sent, sns_client, client_factory or default_factory)
    if emails:
        out["emails"] = emails
    if out["notified"]:
        logger.warning("ops_status_push", notified=out["notified"], floor=rules["floor"],
                       items=[i.get("id") for i, _, _ in sent][:10])
    return out
