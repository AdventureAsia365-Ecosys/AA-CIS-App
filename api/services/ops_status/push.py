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

**Episode.** One ``acp_shared.ops_event`` row of kind ``status_push`` per item and episode (CIS 510 widens the kind
CHECK; no new table): created the first tick the item is at or above the floor, ``details`` keeps ``last_seen``,
``notified_at``, ``notified_severity`` and the e-mail outcome; ended (``ended_at``) once the item has been gone (or
below the floor) for ``cis.ops.status_push_clear_minutes``, so a tick that could not see a source does not start a new
episode. The row is also the timeline's "Notified" marker.

**Rules** (:func:`plan`, pure):
- an item at or above the floor (``cis.ops.status_push_floor``: sev2 = SEV1 and SEV2, sev1 = SEV1 only) that is
  ``open`` notifies once; acked / snoozed / muted items never notify while set aside (an ack that ends with the item
  still there notifies then, once);
- an item that escalates (SEV2 notified, now SEV1) notifies once more: a SEV1 is news even after a SEV2;
- ``cis.ops.status_push_enabled`` off: nothing is sent, open episodes still end on their clock.

The bell and the episode update share one transaction (``concurrency=1`` on the job kind as well), so a repeat tick
never sends twice. The e-mail is published after the commit; a failed publish is retried on the next ticks of the same
episode, at most ``EMAIL_ATTEMPTS`` times. ``ALERTS_TOPIC_ARN`` unset: bell only.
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


def plan(items: list[dict], episodes: list[dict], now: datetime, rules: dict) -> dict:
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
    out: dict[str, list] = {"create": [], "notify": [], "touch": [], "close": []}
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
    clear = timedelta(minutes=int(rules.get("clear_minutes") or 0))
    for ep in episodes:
        if ep["subject"] in present:
            continue
        seen = _aware(_details(ep.get("details")).get("last_seen")) or _aware(ep.get("occurred_at")) or now
        if now - seen >= clear:
            out["close"].append(ep)
    return out


def email_due(d: dict) -> bool:
    """An episode that notified but whose e-mail failed and has attempts left. Pure."""
    return bool(d.get("notified_at")) and d.get("email") == "failed" and int(d.get("email_attempts") or 0) < \
        EMAIL_ATTEMPTS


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
              "source": item.get("source")})
    return d


async def _items(pool: Any, redis: Any, now: datetime) -> tuple[list[dict], dict]:
    from api.services import ops_status
    from api.services.ops_overview import cache

    with cache.cache_only():
        status = await ops_status.build_status(pool, redis, range_key=RANGE_KEY, now=now)
    v = status.get("verdict") or {}
    return list(v.get("attention") or []), {"status": v.get("status"), "unknown": v.get("unknown") or []}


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
    elif email_due(d):
        mail = (item, d.get("escalated_from"), ep["event_id"])
    sev = item.get("severity") if item.get("severity") in SEV_RANK else ep["severity"]
    await conn.execute(UPDATE_SQL, ep["event_id"], json.dumps(d, default=str), sev,
                       title or ep.get("title") or _title(item))
    return mail


async def _apply(pool: Any, p: dict, now: datetime, job_id: Optional[str], out: dict) -> list[tuple]:
    """Write the plan in one advisory-locked transaction; the (item, escalated_from, event_id) to e-mail after it."""
    sent: list[tuple] = []
    notify_ids = {ep["event_id"] for _, ep in p["notify"]}
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK_KEY)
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
            for ep in p["close"]:
                await conn.execute(CLOSE_SQL, ep["event_id"], now)
                out["closed"] += 1
    return sent


async def _mail(pool: Any, sent: list[tuple], sns_client: Any, factory: Callable[[], Any]) -> list[str]:
    """Publish each e-mail and record its outcome on the episode (attempts counted)."""
    results = []
    for item, was, eid in sent:
        res = await _publish(item, was, sns_client, factory)
        results.append(res)
        try:
            row = await pool.fetchrow("SELECT details FROM acp_shared.ops_event WHERE event_id = $1", eid)
            d = _details(row["details"]) if row else {}
            d.update({"email": res, "email_attempts": int(d.get("email_attempts") or 0) + 1})
            await pool.execute("UPDATE acp_shared.ops_event SET details = $2::jsonb, updated_at = now() "
                               "WHERE event_id = $1", eid, json.dumps(d, default=str))
        except Exception as e:  # noqa: BLE001 — the bell is in; the e-mail state is a convenience
            logger.warning("ops_status_push_email_state_failed", event_id=eid, error=type(e).__name__)
    return results


async def run(pool: Any, redis: Any = None, *, now: Optional[datetime] = None, job_id: Optional[str] = None,
              items: Optional[list[dict]] = None, sns_client: Any = None,
              client_factory: Optional[Callable[[], Any]] = None) -> dict:
    """One push pass after a sampler tick. Never raises past a database error (the job logs it). ``items`` and
    ``sns_client`` are for tests (the verdict items and the SNS client)."""
    import asyncpg

    from shared.ops_checks import sns_client as default_factory

    now = _aware(now) or datetime.now(timezone.utc)
    rules = th.push()
    verdict: dict = {}
    if items is None:
        items, verdict = await _items(pool, redis, now)
    episodes = [dict(r) for r in await pool.fetch(OPEN_SQL)]
    p = plan(items, episodes, now, rules)
    out = {"status": "on" if rules["enabled"] else "off", "floor": rules["floor"], "created": 0, "notified": 0,
           "closed": 0, "verdict": verdict.get("status")}
    try:
        sent = await _apply(pool, p, now, job_id, out)
    except asyncpg.exceptions.CheckViolationError:
        # before CIS 510 the ops_event kind CHECK refuses 'status_push': nothing was written (one transaction)
        return {**out, "status": "not_migrated", "created": 0, "notified": 0, "closed": 0}
    emails = await _mail(pool, sent, sns_client, client_factory or default_factory)
    if emails:
        out["emails"] = emails
    if out["notified"]:
        logger.warning("ops_status_push", notified=out["notified"], floor=rules["floor"],
                       items=[i.get("id") for i, _, _ in sent][:10])
    return out
