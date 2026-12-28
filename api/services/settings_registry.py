"""S279 thresholds L1 — the settings registry service behind Platform › Settings (CIS 407; router
api/routers/admin_settings_registry.py; reader shared/settings).

- ``list_settings``: every definition of an app (CIS: the compiled defaults, equal to the migration seed) with the value
  in force and where it comes from (env / tenant / platform / default), its bounds, the last approved change, the open
  proposals (every scope, each with its ``tenant_id``), the "overridden by env" and "not enforced yet" flags, and (a
  tenant-scoped key) ``tenant_overrides``: the approved tenant value in force of each tenant (AA-1096, S280). S280 UX
  fix round: ``approved_version`` (the approved platform version in force, 0 = none: the change form's base version,
  apart from the resolved ``version``, which is None under an env override or a refused stored value) and
  ``scheduled`` (approved rows of every scope whose ``effective_from`` is still ahead).
- ``history``: every value row of a key, newest first, each with the approved value it replaced (the page's diff).
- ``propose``: a new value (validated against the definition first: 422 with the reason), optimistic lock on the
  approved version the person saw (409 when it moved), one open proposal per key and scope (409). ``apply=True`` also
  approves it in the same transaction when the caller may. ``effective_from`` may not lie in the past (422
  ``effective_in_past``; a time within ``PAST_GRACE_S`` counts as now: the form's minute picker); a tenant value is
  refused while the key's env override is in force (409 ``env_override_active``: the env var wins over every tenant).
- ``approve`` / ``reject``: decide an open proposal. maker_checker: the approver is not the proposer, unless the
  setting ``cis.settings.two_person_approval`` is off (dev phase, tech lead S279 Q2): then the administrator may approve
  their own change (``self_approved``), and a high-impact one queues an e-mail to the tech lead (ops recipients).
  The newest decision wins (S280 UX fix round): an approval whose ``effective_from`` has come supersedes every other
  approved row of its scope (also one that came into force after the proposal was made, and a scheduled one, which
  would otherwise replace it later); a future-dated approval supersedes the scheduled rows dated at or after it. An
  approval re-checks the value against its definition and, for a quality key, the rules between keys against the
  approved rows read in its transaction (409 ``cross_check``; S279 L2 review).

Every write leaves one acp_shared.audit_log row in its transaction (settings.value_proposed / _approved / _rejected,
tenant_id = the row's tenant or NULL, details: before / after / reason / evidence). The reader of this process is
invalidated after an approval; other processes see it within one cache window (30 s). AA-1372 (S304): an approved
change of the agency approval switch also enqueues a TripPlanner purge (``_after_approved``), so the agency's cached
tour pages follow it in seconds rather than within TripPlanner's 30-minute bound.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

import asyncpg
import structlog

from services.acp_shared.audit_log import PlatformAuditAction, write_audit_log
from services.tenant_account.agency_approval_settings import T2_REQUIRES_AGENCY_APPROVAL
from shared import admin_limits, settings
from shared.settings.reader import Definition

logger = structlog.get_logger()

RESOURCE = "setting"
TWO_PERSON_KEY = "cis.settings.two_person_approval"
# AA-1190: the app tabs whose proposals Platform › Settings lists from this table (the My work tile counts those)
PAGE_APPS = ("cis", "tripplanner")
APPS = ("cis", "tripplanner", "booking", "crm")
NOT_MIGRATED = "The settings registry is not available yet: the database update (CIS 407) is not applied"
PAST_GRACE_S = 300  # technical-constant: clock skew and the form's minute picker; an older time is refused


class SettingsError(Exception):
    def __init__(self, status: int, detail: str, code: str = "refused") -> None:
        super().__init__(status, detail, code)
        self.status, self.detail, self.code = status, detail, code

    def __str__(self) -> str:
        return self.detail


def _iso(v: Any) -> Optional[str]:
    return v.astimezone(timezone.utc).isoformat() if isinstance(v, datetime) else v


def _json(text: Optional[str]) -> Any:
    return None if text is None else json.loads(text)


def _definition_out(d: Definition) -> dict:
    return {"key": d.key, "app": d.app, "area": d.area, "label": d.label, "description": d.description,
            "value_type": d.value_type, "unit": d.unit, "min_value": d.min_value, "max_value": d.max_value,
            "allowed_values": list(d.allowed_values) if d.allowed_values is not None else None,
            "default_value": d.default_value, "scope_kind": d.scope_kind, "impact": d.impact, "approval": d.approval,
            "evidence_required": d.evidence_required, "env_override": d.env_override, "cache_s": d.cache_s,
            "enforced": d.enforced, "guide": settings.guide(d.key), **_loosen_rule(d)}


def _loosen_rule(d: Definition) -> dict:
    """AA-1410 (S313 live finding): ``second_person_to_loosen`` tells the change dialog that its proposer may never
    approve a raise of this key alone (:func:`_loosens_money_limit`, 409 ``second_person_required``), and
    ``loosen_order`` the order of an enum's values from strict to loose. The dialog then offers no self-approval for a
    raise; the API still decides."""
    from services.content_generation import s1_custom_role_settings as s1_keys

    if d.key not in s1_keys.SECOND_PERSON_TO_LOOSEN:
        return {"second_person_to_loosen": False, "loosen_order": None}
    return {"second_person_to_loosen": True,
            "loosen_order": list(s1_keys.MODES) if d.key == s1_keys.AUTO_PUBLISH else None}


def _row_out(r: Any) -> dict:
    return {"id": str(r["id"]), "key": r["key"], "tenant_id": r["tenant_id"], "value": _json(r["value_text"]),
            "version": r["version"], "status": r["status"], "effective_from": _iso(r["effective_from"]),
            "proposed_by": r["proposed_by"], "proposed_at": _iso(r["proposed_at"]), "reason": r["reason"],
            "evidence_ref": r["evidence_ref"], "self_approved": r["self_approved"], "decided_by": r["decided_by"],
            "decided_at": _iso(r["decided_at"]), "decision_note": r["decision_note"]}


_ROW_COLS = """v.id, v.key, v.tenant_id::text AS tenant_id, v.value::text AS value_text, v.version, v.status,
               v.effective_from, v.proposed_by, v.proposed_at, v.reason, v.evidence_ref, v.self_approved,
               v.decided_by, v.decided_at, v.decision_note"""

_LATEST_SQL = f"""
    SELECT DISTINCT ON (v.key) {_ROW_COLS}
      FROM shared.setting_value v
     WHERE v.key LIKE $1 AND v.tenant_id IS NULL AND v.status IN ('approved', 'superseded')
     ORDER BY v.key, v.decided_at DESC
"""
# The open proposals the page lists (one WHERE for the list and the My work tile, AA-1190).
OPEN_WHERE = "v.key LIKE $1 AND v.status = 'proposed'"
_OPEN_SQL = f"SELECT {_ROW_COLS} FROM shared.setting_value v WHERE {OPEN_WHERE} ORDER BY v.proposed_at"
OPEN_SUMMARY_SQL = (f"SELECT v.key, v.proposed_by, v.proposed_at, v.value::text AS value_text "
                    f"FROM shared.setting_value v WHERE {OPEN_WHERE}")
# AA-1096 (S280): the approved tenant values in force of every tenant-scoped key, one row per (key, tenant): the page
# counts them on the row and names each tenant's value (the reader's own resolution order: latest in force wins).
_TENANT_SQL = """
    SELECT DISTINCT ON (v.key, v.tenant_id) v.key, v.tenant_id::text AS tenant_id, v.value::text AS value_text,
           v.version, v.effective_from
      FROM shared.setting_value v
     WHERE v.tenant_id IS NOT NULL AND v.status = 'approved' AND v.effective_from <= now()
     ORDER BY v.key, v.tenant_id, v.effective_from DESC, v.version DESC
"""
# S280 UX fix round: the approved platform version in force of every key (the change form's base version, also under an
# env override or a refused stored value, where the resolved version is None) and the scheduled approvals (every scope).
_IN_FORCE_SQL = """
    SELECT DISTINCT ON (v.key) v.key, v.version
      FROM shared.setting_value v
     WHERE v.key LIKE $1 AND v.tenant_id IS NULL AND v.status = 'approved' AND v.effective_from <= now()
     ORDER BY v.key, v.effective_from DESC, v.version DESC
"""
_SCHEDULED_SQL = """
    SELECT v.key, v.tenant_id::text AS tenant_id, v.value::text AS value_text, v.version, v.effective_from
      FROM shared.setting_value v
     WHERE v.key LIKE $1 AND v.status = 'approved' AND v.effective_from > now()
     ORDER BY v.key, v.effective_from, v.version
"""
_HISTORY_SQL = f"""
    SELECT {_ROW_COLS} FROM shared.setting_value v
     WHERE v.key = $1 AND v.tenant_id IS NOT DISTINCT FROM $2::uuid
     ORDER BY v.version DESC
     LIMIT 200
"""
_CURRENT_VERSION_SQL = """
    SELECT version, value::text AS value_text FROM shared.setting_value
     WHERE key = $1 AND tenant_id IS NOT DISTINCT FROM $2::uuid AND status = 'approved' AND effective_from <= now()
     ORDER BY effective_from DESC, version DESC LIMIT 1
"""
_MAX_VERSION_SQL = "SELECT coalesce(max(version), 0) FROM shared.setting_value " \
                   "WHERE key = $1 AND tenant_id IS NOT DISTINCT FROM $2::uuid"
_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtextextended($1, 407))"
# The two-person flag in force, read inside the decision transaction (never the 30 s process cache): the latest
# approved platform row in force, else the definition's default.
_TWO_PERSON_SQL = """
    SELECT value::text AS value_text FROM shared.setting_value
     WHERE key = $1 AND tenant_id IS NULL AND status = 'approved' AND effective_from <= now()
     ORDER BY effective_from DESC, version DESC LIMIT 1
"""


# AA-1096 l23: the page shows who proposed / decided a value by name (the rows keep admin:<uuid>, CIS 407). One read of
# the staff rows the page shows; an actor that is not an admin uuid (a migration, a script) keeps its id.
ADMIN_ACTOR = re.compile(r"^admin:([0-9a-fA-F-]{36})$")
_NAMES_SQL = """
    SELECT id::text AS id, coalesce(nullif(btrim(display_name), ''), email, username) AS name
      FROM shared.admin_users WHERE id = ANY($1::uuid[])
"""


async def _actor_names(conn: Any, rows: list[dict]) -> None:
    """Add ``proposed_by_name`` / ``decided_by_name`` (None = no staff row) to each row, in place."""
    ids = {m.group(1).lower() for r in rows for a in (r.get("proposed_by"), r.get("decided_by"))
           if a and (m := ADMIN_ACTOR.match(a))}
    names = {r["id"]: r["name"] for r in await conn.fetch(_NAMES_SQL, sorted(ids))} if ids else {}
    for r in rows:
        for field in ("proposed_by", "decided_by"):
            m = ADMIN_ACTOR.match(r.get(field) or "")
            r[f"{field}_name"] = names.get(m.group(1).lower()) if m else None


async def _tenant_values(conn: Any, defs: list[Definition]) -> dict[str, list[dict]]:
    """key -> the approved tenant values in force (tenant_id, value, version, effective_from); read only when the app
    has a tenant-scoped key."""
    out: dict[str, list[dict]] = {}
    if not any(d.tenant_scoped for d in defs):
        return out
    for r in await conn.fetch(_TENANT_SQL):
        out.setdefault(r["key"], []).append({"tenant_id": r["tenant_id"], "value": _json(r["value_text"]),
                                             "version": r["version"], "effective_from": _iso(r["effective_from"])})
    return out


def _app_definitions(app: Optional[str], area: Optional[str]) -> list[Definition]:
    out = []
    for key in settings.READER.keys():
        d = settings.definition(key)
        if (app is None or d.app == app) and (area is None or d.area == area):
            out.append(d)
    return out


def _by_key(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["key"], []).append(r)
    return out


async def _list_rows(conn: Any, defs: list[Definition]) -> dict[str, dict]:
    """The stored rows the list shows, by kind and key."""
    latest = {r["key"]: _row_out(r) for r in await conn.fetch(_LATEST_SQL, "%")}
    open_rows = _by_key([_row_out(r) for r in await conn.fetch(_OPEN_SQL, "%")])
    await _actor_names(conn, [*latest.values(), *(r for rs in open_rows.values() for r in rs)])
    scheduled = _by_key([{"key": r["key"], "tenant_id": r["tenant_id"], "value": _json(r["value_text"]),
                          "version": r["version"], "effective_from": _iso(r["effective_from"])}
                         for r in await conn.fetch(_SCHEDULED_SQL, "%")])
    return {"latest": latest, "open": open_rows, "tenants": await _tenant_values(conn, defs), "scheduled": scheduled,
            "in_force": {r["key"]: r["version"] for r in await conn.fetch(_IN_FORCE_SQL, "%")}}


async def list_settings(pool: Any, *, app: Optional[str] = "cis", area: Optional[str] = None) -> dict:
    if app is not None and app not in APPS:
        raise SettingsError(422, f"app must be one of {list(APPS)}", "bad_app")
    defs = _app_definitions(app, area)
    try:
        await settings.READER.refresh(force=True, pool=pool)
        async with pool.acquire() as conn:
            stored = await _list_rows(conn, defs)
    except asyncpg.exceptions.UndefinedTableError:
        raise SettingsError(503, NOT_MIGRATED, "not_migrated") from None
    rows = []
    for d in defs:
        res = settings.resolve(d.key)
        env_value, env_ignored, env_set = settings.READER.env_value(d)
        rows.append({
            **_definition_out(d),
            "value": res.value, "source": res.source, "version": res.version,
            "approved_version": stored["in_force"].get(d.key, 0),
            "overridden_by_env": res.source == "env", "env_ignored": env_ignored if env_set else None,
            "refused": res.refused, "last_change": stored["latest"].get(d.key),
            "proposals": stored["open"].get(d.key, []), "scheduled": stored["scheduled"].get(d.key, []),
            "tenant_overrides": stored["tenants"].get(d.key, []) if d.tenant_scoped else [],
        })
    areas = sorted({d.area for d in defs})
    return {"app": app, "areas": areas, "settings": rows, "two_person_approval": bool(settings.get(TWO_PERSON_KEY)),
            "reader_error": settings.READER.last_error}


async def open_proposals_summary(conn: Any, *, viewer: Optional[str] = None) -> dict:
    """AA-1190 My work: the open proposals a checker may decide, by app tab of Platform › Settings (the page lists
    the same rows: ``OPEN_WHERE``, keys of the compiled defaults only). ``viewer``'s own proposal is left out exactly
    when the approve route refuses it (:func:`_own_refused`, the rule of :func:`_decide`): a ``maker_checker`` key while
    two-person approval is on, or the content publish switch while that switch is on; a ``single`` key, or a
    ``maker_checker`` key while both are off (a recorded self-approval), counts. ``viewer`` = ``admin:<id>`` of a
    verified sign-in, None for any other caller (nothing is left out). One read of a table of a few dozen rows; each
    switch is read at most once, and only when the viewer has a proposal it decides."""
    by_app: dict[str, int] = {}
    oldest: dict[str, datetime] = {}
    for r, d in await open_proposals(conn, viewer=viewer):
        by_app[d.app] = by_app.get(d.app, 0) + 1
        if d.app not in oldest or r["proposed_at"] < oldest[d.app]:
            oldest[d.app] = r["proposed_at"]
    first = min(oldest, key=lambda a: (oldest[a], a)) if oldest else None
    return {"count": sum(by_app.values()), "oldest_at": oldest.get(first) if first else None, "by_app": by_app,
            "app": first}


async def open_proposals(conn: Any, *, viewer: Optional[str] = None) -> list[tuple[Any, Definition]]:
    """The open proposals :func:`open_proposals_summary` counts, each with its definition (AA-1254: Today lists the
    oldest of them by name). Same filter: registry keys of the page's apps, without ``viewer``'s own refused ones."""
    switches: dict[str, bool] = {}
    out: list[tuple[Any, Definition]] = []
    for r in await conn.fetch(OPEN_SUMMARY_SQL, "%"):
        try:
            d = settings.definition(r["key"])
        except KeyError:            # not a registry key: the page does not show it either
            continue
        if d.app not in PAGE_APPS:  # the Booking tab links to Booking's own page; the CRM keeps its own registry
            continue
        if viewer is not None and r["proposed_by"] == viewer and await _own_refused(
                conn, d, switches, value=_proposed_value(r)):
            continue
        out.append((r, d))
    return out


_UNKNOWN = object()


def _proposed_value(r: Any) -> Any:
    """The proposed value of an open-proposal row (``value_text``), or :data:`_UNKNOWN` when the row has none."""
    try:
        raw = r["value_text"]
    except (KeyError, IndexError):
        return _UNKNOWN
    return _json(raw) if raw is not None else _UNKNOWN


async def _value_in_force(conn: Any, d: Definition) -> Any:
    """The approved platform value of ``d`` in force, read in the caller's transaction (the definition's default when
    none); :data:`_UNKNOWN` on a read error (the caller fails closed)."""
    try:
        async with conn.transaction():
            row = await conn.fetchrow(_TWO_PERSON_SQL, d.key)
    except Exception as exc:  # noqa: BLE001 — fail closed
        logger.warning("settings_value_in_force_read_failed", key=d.key, error=repr(exc)[:200])
        return _UNKNOWN
    return _json(row["value_text"]) if row is not None else d.default_value


async def _loosens_money_limit(conn: Any, d: Definition, value: Any) -> bool:
    """AA-1410: does this proposal raise a money limit of the custom-role S1 runs (a higher tours / USD / auto-publish
    count, or the auto-publish switch toward 'on')? Then its proposer may never approve it alone, whatever
    cis.settings.two_person_approval says; lowering stays a recorded self-approval (stopping spend must be easy). An
    unknown proposed value or an unreadable value in force counts as a raise (fail closed)."""
    from services.content_generation import s1_custom_role_settings as s1_keys

    if d.key not in s1_keys.SECOND_PERSON_TO_LOOSEN:
        return False
    if value is _UNKNOWN:
        return True
    before = await _value_in_force(conn, d)
    return before is _UNKNOWN or s1_keys.loosens(d.key, before, value)


_SCHEDULED_SQL = """
    SELECT value::text AS value_text FROM shared.setting_value
     WHERE key = $1 AND tenant_id IS NULL AND status = 'approved' AND effective_from > now()
"""


async def _widens_staff_right(conn: Any, d: Definition, value: Any) -> bool:
    """AA-1110: does this proposal add a role to the ones the business owner may hand out (she is an administrator, so
    she may propose it)? Then a second administrator approves it, whatever cis.settings.two_person_approval says;
    removing a role stays a recorded self-approval. Compared with the value in force and with every approved later one
    (an earlier wide value must not come back over a scheduled narrower one). Unreadable = widens (fail closed)."""
    from api.services import staff_delegate

    if d.key != staff_delegate.DELEGATE_ROLES_KEY:
        return False
    if value is _UNKNOWN:
        return True
    before = await _value_in_force(conn, d)
    if before is _UNKNOWN or staff_delegate.widens(before, value):
        return True
    try:
        async with conn.transaction():
            scheduled = await conn.fetch(_SCHEDULED_SQL, d.key)
        return any(staff_delegate.widens(_json(r["value_text"]), value) for r in scheduled)
    except Exception as exc:  # noqa: BLE001 — fail closed
        logger.warning("settings_scheduled_values_read_failed", key=d.key, error=repr(exc)[:200])
        return True


async def _own_refused(conn: Any, d: Definition, switches: dict[str, bool], *, value: Any = _UNKNOWN) -> bool:
    """Would :func:`_decide` refuse its proposer's approval of ``d`` (409 second_person_required)? The same predicate;
    ``switches`` caches the two switch reads for one summary. ``value``: the proposed value (AA-1410, the money limits
    of :func:`_loosens_money_limit`)."""
    if d.approval != "maker_checker":
        return False
    if "two_person" not in switches:
        switches["two_person"] = await two_person_on(conn)
    if switches["two_person"]:
        return True
    if await _loosens_money_limit(conn, d, value) or await _widens_staff_right(conn, d, value):
        return True
    if d.key != _PUBLISH_TWO_PERSON_KEY:
        return False
    if "publish" not in switches:
        switches["publish"] = await _content_switch_on(conn)
    return switches["publish"]


async def history(pool: Any, key: str, tenant_id: Optional[str] = None) -> dict:
    d = _definition(key)
    try:
        async with pool.acquire() as conn:
            rows = [_row_out(r) for r in await conn.fetch(_HISTORY_SQL, key, tenant_id)]
            await _actor_names(conn, rows)
    except asyncpg.exceptions.UndefinedTableError:
        raise SettingsError(503, NOT_MIGRATED, "not_migrated") from None
    # the page's diff: each row against the approved value in force before it (oldest first walk)
    previous: Any = d.default_value
    for row in reversed(rows):
        row["previous_value"] = previous
        if row["status"] in ("approved", "superseded"):
            previous = row["value"]
    return {"key": key, "tenant_id": tenant_id, "definition": _definition_out(d), "history": rows}


def _definition(key: str) -> Definition:
    try:
        return settings.definition(key)
    except KeyError:
        raise SettingsError(404, f"Unknown setting {key}", "unknown_setting") from None


def shape_problem(key: str, value: Any) -> Optional[str]:
    """Why ``value`` breaks the shape its key needs beyond the generic value-type check (None = fine). A json key with a
    structured value names its check here: ``cis.content.ai_disclosure`` (AA-1168, CIS 463): an English line, every
    line non-empty and one line, one hashtag; the disclosure can be reworded, never blanked.
    ``cis.spend.fixed_plan_costs_usd`` (AA-1197, CIS 503): plans with usd 0..100000 and a from / to month window.
    ``cis.spend.aws_monthly_budgets_usd`` / ``aws_app_monthly_budgets_usd`` / ``aws_credits_usd`` (AA-1197 item 4,
    CIS 506): known account keys or well-formed App tags, a credit entry ``{"usd", "expires_on"}``.
    ``cis.spend.llm_reconcile_billing_view_changes`` (AA-1279, CIS 524): connection keys with a ``changed_on`` date and
    an optional ``trust_after_days``. ``cis.platform.mail_role_mailboxes`` (AA-1384, CIS 529): one plain address per
    role (technical, agency, supplier) and copy_roles a list of those roles.
    ``cis.content.review.policy_reword_hint`` (AA-1404, CIS 537): one line per two-letter language, English required.
    ``cis.content.s1.custom_role_auto_publish`` (AA-1410, CIS 538): 'on' is refused while it is locked.
    ``cis.photos.match_weights`` (AA-1414, CIS 549): the four parts, each 0 to 1, sum 1.
    ``cis.platform.role_tabs`` (AA-1431): built-in non-admin roles to lists of known tab ids.
    ``cis.content.sku.format`` / ``cis.content.sku.place_codes`` (AA-1482): the four parts of a SKU in their order;
    one three-letter code per place and country.
    ``tripplanner.shared_trip.wording`` (AA-1347): the eight lines of TripPlanner's shared trip page."""
    from api.core import role_tabs
    from api.services import aws_budget_settings, cost_statement_settings, tp_shared_trip_setting
    from shared import mail_roles
    from services.acp_content_writing import ai_disclosure_setting
    from services.llm_cost import reconcile_settings
    from services.content_generation import s1_custom_role_auto, s1_custom_role_settings
    from services.content_workspace import sku_format
    from services.photos import policy as photo_policy
    from services.quality import policy_reword, review_settings

    checks = {ai_disclosure_setting.KEY: ai_disclosure_setting.value_problem,
              cost_statement_settings.KEY: cost_statement_settings.value_problem,
              reconcile_settings.VIEW_CHANGES: reconcile_settings.value_problem,
              mail_roles.KEY: mail_roles.value_problem,
              review_settings.POLICY_REWORD_HINT: policy_reword.hint_problem,
              s1_custom_role_settings.AUTO_PUBLISH: s1_custom_role_auto.shadow_problem,
              photo_policy.MATCH_WEIGHTS_KEY: photo_policy.weights_problem,
              role_tabs.KEY: role_tabs.value_problem,
              sku_format.FORMAT_KEY: sku_format.format_problem,
              sku_format.PLACE_CODES_KEY: sku_format.place_codes_problem,
              tp_shared_trip_setting.KEY: tp_shared_trip_setting.value_problem,
              **{k: (lambda v, k=k: aws_budget_settings.value_problem(k, v)) for k in aws_budget_settings.ALL}}
    check = checks.get(key)
    return check(value) if check else None


def _check_value(d: Definition, value: Any) -> Any:
    problem = settings.validate(d, value) or shape_problem(d.key, value)
    if problem:
        raise SettingsError(422, f"{d.label}: {problem}", "out_of_bounds")
    # S279 L2: the rules between quality keys (a cap under the pass line, a band's minimum under its maximum, an aim
    # inside the meta band, a Channel bar's fields), checked against the other values in force
    from services.quality import quality_settings

    problem = quality_settings.cross_problem(d.key, value)
    if problem:
        raise SettingsError(422, f"{d.label}: {problem}", "cross_check")
    return value


# S279 L2 review: the rules between quality keys are re-checked when a proposal is approved, against the approved
# platform rows read in the decision transaction (never the 30 s process cache): the values in force now
# ($3 = false) and the values once every future-dated approval is in force ($3 = true). One advisory lock serializes
# the approvals of quality keys, so two approvals of related keys cannot each miss the other.
_CROSS_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtextextended('cis.quality.cross', 407))"
_APPROVED_SQL = """
    SELECT DISTINCT ON (key) key, value::text AS value_text FROM shared.setting_value
     WHERE key = ANY($1::text[]) AND tenant_id IS NULL AND status = 'approved' AND id <> $2::uuid
       AND ($3 OR effective_from <= now())
     ORDER BY key, effective_from DESC, version DESC
"""


async def _recheck_on_approval(conn: Any, d: Definition, proposal: dict) -> None:
    """Refuse (409) an approval whose value no longer fits its definition or that breaks a rule between quality keys
    with the other approved values, now or once a future-dated approval takes effect."""
    value = proposal["value"]
    problem = settings.validate(d, value) or shape_problem(d.key, value)
    if problem:
        raise SettingsError(409, f"{d.label}: {problem}", "out_of_bounds")
    from services.quality import quality_settings, settings_keys

    if not quality_settings.governs(d.key):
        return
    await conn.execute(_CROSS_LOCK_SQL)
    keys = list(settings_keys.ALL_KEYS)
    for eventual in (False, True):
        rows = {r["key"]: _json(r["value_text"]) for r in await conn.fetch(_APPROVED_SQL, keys, proposal["id"],
                                                                           eventual)}
        problem = quality_settings.cross_problem(
            d.key, value, get=lambda k, rows=rows: rows[k] if k in rows else settings.definition(k).default_value)
        if problem:
            when = "once the approved future-dated changes take effect" if eventual else "with the values in force"
            raise SettingsError(409, f"{d.label}: {problem} ({when}); propose a value that fits", "cross_check")


def _resource_id(key: str, tenant_id: Optional[str]) -> str:
    return key if tenant_id is None else f"{key}@{tenant_id}"


def effective_start(effective_from: Optional[datetime], *, now: Optional[datetime] = None) -> Optional[datetime]:
    """The ``effective_from`` a change is stored with (S280 UX fix round): None = from the moment it is approved; a time
    within ``PAST_GRACE_S`` before now counts as now (None); an older time is refused (422 ``effective_in_past``), since
    the reader would rank it under the value in force and the approval would never take effect. A time without a zone
    is UTC. The CRM relay applies the same rule before it relays a change (crm_settings_relay.propose)."""
    if effective_from is None:
        return None
    if effective_from.tzinfo is None:
        effective_from = effective_from.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    if effective_from > now:
        return effective_from
    if (now - effective_from).total_seconds() <= PAST_GRACE_S:
        return None
    raise SettingsError(422, "Effective from is in the past: leave it empty to apply the change when it is approved, "
                             "or pick a later time", "effective_in_past")


def _check_tenant_scope(d: Definition, tenant_id: Optional[str]) -> None:
    """A tenant value needs a tenant-scoped key, and has no effect while the key's env override is in force (the reader
    puts env before tenant): refuse it then (409 ``env_override_active``, the CRM rule)."""
    if tenant_id is None:
        return
    if not d.tenant_scoped:
        raise SettingsError(422, f"{d.label} has no per-tenant value", "not_tenant_scoped")
    res = settings.resolve(d.key)
    if res.source == "env":
        raise SettingsError(409, f"{d.label}: the env var {res.env_name} overrides every tenant's value in this "
                                 "environment; remove it from the environment first", "env_override_active")


def _check_evidence(d: Definition, value: Any, evidence_ref: Optional[str]) -> Optional[str]:
    """The proposal's evidence, trimmed (None when empty): required when the definition says so (422
    ``evidence_required``); AA-788: a value that lets a measured check hold content must cite its passing measurement
    record (quality_settings.evidence_problem, 422 ``evidence_mismatch``)."""
    from services.quality import quality_settings

    evidence_ref = (evidence_ref or "").strip() or None
    if d.evidence_required and not evidence_ref:
        raise SettingsError(422, f"{d.label} needs an evidence link (an eval or replay run)", "evidence_required")
    problem = quality_settings.evidence_problem(d.key, value, evidence_ref)
    if problem:
        raise SettingsError(422, f"{d.label}: {problem}", "evidence_mismatch")
    return evidence_ref


async def propose(pool: Any, key: str, *, value: Any, reason: str, actor: str, base_version: Optional[int],
                  evidence_ref: Optional[str] = None, effective_from: Optional[datetime] = None,
                  tenant_id: Optional[str] = None, apply: bool = False, can_approve: bool = False,
                  system_reason: bool = False) -> dict:
    """``system_reason``: the code wrote the reason, not a person, so the reason-length setting does not apply to it."""
    d = _definition(key)
    _check_value(d, value)
    reason = (reason or "").strip()
    least = admin_limits.setting_reason_min(system_reason)
    if len(reason) < least:
        raise SettingsError(422, f"Give a reason of at least {least} characters", "reason_too_short")
    evidence_ref = _check_evidence(d, value, evidence_ref)
    _check_tenant_scope(d, tenant_id)
    effective_from = effective_start(effective_from)
    if apply and not can_approve:
        raise SettingsError(403, "You may propose this change, not approve it", "approve_not_allowed")
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(_LOCK_SQL, _resource_id(key, tenant_id))
                current = await conn.fetchrow(_CURRENT_VERSION_SQL, key, tenant_id)
                current_version = current["version"] if current else 0
                if (base_version or 0) != current_version:
                    raise SettingsError(409, f"{d.label} changed since you opened it (version {current_version}); "
                                             "reload and try again", "stale_version")
                version = int(await conn.fetchval(_MAX_VERSION_SQL, key, tenant_id)) + 1
                try:
                    row = await conn.fetchrow(
                        f"""INSERT INTO shared.setting_value AS v
                                (key, tenant_id, value, version, effective_from, proposed_by, reason, evidence_ref)
                            VALUES ($1, $2::uuid, $3::jsonb, $4, coalesce($5, now()), $6, $7, $8)
                            RETURNING {_ROW_COLS}""",
                        key, tenant_id, json.dumps(value), version, effective_from, actor, reason, evidence_ref)
                except asyncpg.exceptions.UniqueViolationError:
                    raise SettingsError(409, f"{d.label} already has an open proposal: approve or reject it first",
                                        "open_proposal") from None
                out = _row_out(row)
                before = _json(current["value_text"]) if current else d.default_value
                audits = [(PlatformAuditAction.SETTING_PROPOSED,
                           {"value_id": out["id"], "version": version, "before": before, "after": value,
                            "reason": reason, "evidence_ref": evidence_ref, "effective_from": out["effective_from"]})]
                if apply:
                    out, decided = await _decide(conn, d, out, actor=actor, approve=True, note=None)
                    audits.append(decided)
                # QRY-4: the audit rows go last (the chain trigger holds a transaction-scoped lock)
                for action, details in audits:
                    await write_audit_log(conn, tenant_id=tenant_id, actor=actor, action=action,
                                          resource_type=RESOURCE, resource_id=_resource_id(key, tenant_id),
                                          details=details)
    except asyncpg.exceptions.UndefinedTableError:
        raise SettingsError(503, NOT_MIGRATED, "not_migrated") from None
    if out["status"] == "approved":
        settings.READER.invalidate()
        await _after_approved(pool, out)
    return out


async def decide(pool: Any, value_id: str, *, actor: str, approve: bool, note: Optional[str] = None) -> dict:
    try:
        value_id = str(uuid.UUID(str(value_id)))
    except ValueError:
        raise SettingsError(404, "Unknown proposal", "unknown_proposal") from None
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(f"SELECT {_ROW_COLS} FROM shared.setting_value v WHERE v.id = $1::uuid "
                                          "FOR UPDATE", value_id)
                if row is None:
                    raise SettingsError(404, "Unknown proposal", "unknown_proposal")
                proposal = _row_out(row)
                if proposal["status"] != "proposed":
                    raise SettingsError(409, f"This proposal is already {proposal['status']}", "already_decided")
                d = _definition(proposal["key"])
                out, (action, details) = await _decide(conn, d, proposal, actor=actor, approve=approve, note=note)
                await write_audit_log(conn, tenant_id=out["tenant_id"], actor=actor, action=action,
                                      resource_type=RESOURCE, resource_id=_resource_id(out["key"], out["tenant_id"]),
                                      details=details)
    except asyncpg.exceptions.UndefinedTableError:
        raise SettingsError(503, NOT_MIGRATED, "not_migrated") from None
    if out["status"] == "approved":
        settings.READER.invalidate()
        await _after_approved(pool, out)
    return out


# AA-1372 (S304): keys whose approved change alters what an agency's TripPlanner site serves -> the TripPlanner purge
# reason. The database reads the value itself at once; TripPlanner's cached pages need the purge.
_TRIPPLANNER_PURGE_KEYS = {T2_REQUIRES_AGENCY_APPROVAL: "approval_setting"}


async def _after_approved(pool: Any, out: dict) -> None:
    """After an approved change (committed): one TripPlanner purge job for a key in _TRIPPLANNER_PURGE_KEYS (the
    tenant of the value, None = the platform value: every agency). Best effort, never raises."""
    reason = _TRIPPLANNER_PURGE_KEYS.get(out.get("key"))
    if reason is None:
        return
    try:
        from services.jobs.tripplanner_purge_job import enqueue_tenant_text

        await enqueue_tenant_text(pool, out.get("tenant_id"), reason=reason, ref=str(out["id"]),
                                  trigger="setting_change", created_by=f"system:{RESOURCE}"[:64])
    except Exception as exc:  # noqa: BLE001 - the change is committed; TripPlanner's 30-min bound still holds
        logger.warning("settings_tripplanner_purge_failed", key=out.get("key"), error=type(exc).__name__)


_PUBLISH_TWO_PERSON_KEY = "cis.content.publish_two_person"   # api/services/content_publish_gate.py


async def _content_switch_on(conn: Any) -> bool:
    from api.services import content_publish_gate
    return await content_publish_gate.switch_on(conn)


async def two_person_on(conn: Any) -> bool:
    """Is two-person approval on, read in the caller's transaction (S279 review: the process cache could be empty or
    up to one cache window old, which failed open). Fails closed: an unreadable row or a value that is not a boolean
    counts as on."""
    try:
        async with conn.transaction():          # a savepoint: a failed read leaves the decision transaction usable
            row = await conn.fetchrow(_TWO_PERSON_SQL, TWO_PERSON_KEY)
    except asyncpg.exceptions.UndefinedTableError:
        raise
    except Exception as exc:  # fail closed
        logger.warning("settings_two_person_read_failed", error=repr(exc)[:200])
        return True
    if row is None:
        return settings.definition(TWO_PERSON_KEY).default_value is not False
    try:
        value = json.loads(row["value_text"])
    except (TypeError, ValueError):
        return True
    return value is not False


def _second_person_why(d: Definition) -> str:
    from api.services import staff_delegate
    from services.content_generation import s1_custom_role_settings as s1_keys

    if d.key in s1_keys.SECOND_PERSON_TO_LOOSEN:
        return "raising a daily AI limit or the automatic publishing switch needs a second administrator"
    if d.key == staff_delegate.DELEGATE_ROLES_KEY:
        return "adding a role the business owner may hand out needs a second administrator"
    return "two-person approval is on"


async def _decide(conn: Any, d: Definition, proposal: dict, *, actor: str, approve: bool,
                  note: Optional[str]) -> tuple[dict, tuple[str, dict]]:
    """Decide ``proposal`` inside the caller's transaction; returns the row and the audit row (action, details) the
    caller writes last."""
    note = (note or "").strip() or None
    if not approve and admin_limits.reason_too_short(note):
        raise SettingsError(422, f"Say why the proposal is rejected (at least {admin_limits.reason_min()} characters)",
                            "note_required")
    if approve:
        await _recheck_on_approval(conn, d, proposal)
    self_approved = False
    if approve and actor == proposal["proposed_by"] and d.approval == "maker_checker":
        # The flag itself is maker_checker (CIS 407): while it is on, the one person it checks cannot turn it off.
        # AA-1146 D1 (S285): the content publish switch is the same: while it is on, changing it needs a second person
        # whatever cis.settings.two_person_approval says. AA-1190: one predicate with the My work tile (_own_refused).
        if await _own_refused(conn, d, {}, value=proposal["value"]):
            raise SettingsError(409, f"{d.label} needs a second person to approve ({_second_person_why(d)})",
                                "second_person_required")
        self_approved = True
    status = "approved" if approve else "rejected"
    row = await conn.fetchrow(
        f"""UPDATE shared.setting_value AS v SET status = $2, decided_by = $3, decided_at = now(), decision_note = $4,
                   self_approved = $5
             WHERE v.id = $1::uuid AND v.status = 'proposed'
            RETURNING {_ROW_COLS}""",
        proposal["id"], status, actor, note, self_approved)
    if row is None:
        raise SettingsError(409, "This proposal was decided meanwhile", "already_decided")
    out = _row_out(row)
    before = None
    superseded: list = []
    if approve:
        prior = await conn.fetchrow(
            """SELECT value::text AS value_text FROM shared.setting_value
                WHERE key = $1 AND tenant_id IS NOT DISTINCT FROM $2::uuid AND status = 'approved' AND id <> $3::uuid
                  AND effective_from <= now() ORDER BY effective_from DESC, version DESC LIMIT 1""",
            out["key"], out["tenant_id"], out["id"])
        before = _json(prior["value_text"]) if prior else d.default_value
        superseded = await _supersede(conn, out, row["effective_from"])
        if self_approved and d.impact == "high":
            from shared import ops_alerts

            await ops_alerts.enqueue_setting_self_approved_email(conn, details={
                "key": d.key, "label": d.label, "value_id": out["id"], "before": before, "after": out["value"],
                "reason": out["reason"], "actor": actor, "effective_from": out["effective_from"]})
    logger.info("setting_value_decided", key=out["key"], status=status, version=out["version"],
                self_approved=self_approved)
    action = PlatformAuditAction.SETTING_APPROVED if approve else PlatformAuditAction.SETTING_REJECTED
    details = {"value_id": out["id"], "version": out["version"], "before": before, "after": out["value"],
               "self_approved": self_approved, "note": note, "proposed_by": out["proposed_by"],
               **_superseded_details(superseded)}
    return out, (action, details)


def _superseded_details(superseded: list) -> dict:
    """The audit details of the rows an approval superseded (none: no field)."""
    if not superseded:
        return {}
    return {"superseded_versions": [r["version"] for r in superseded],
            "cancelled_scheduled_versions": [r["version"] for r in superseded if r["scheduled"]]}


# S280 UX fix round: the newest decision wins. An approval in force now (its effective_from has come) supersedes every
# other approved row of its scope: the rows in force (also one that came into force after the proposal was made, which
# the reader would otherwise rank above it) and the scheduled ones (which would replace it on their date). A
# future-dated approval supersedes the scheduled rows dated at or after it; the earlier ones stay and give way on its
# date (the reader picks the latest effective_from in force).
_SUPERSEDE_SQL = """
    UPDATE shared.setting_value SET status = 'superseded'
     WHERE key = $1 AND tenant_id IS NOT DISTINCT FROM $2::uuid AND status = 'approved' AND id <> $3::uuid
       AND ($4::timestamptz <= now() OR effective_from >= $4::timestamptz)
    RETURNING version, effective_from > now() AS scheduled
"""


async def _supersede(conn: Any, out: dict, effective_from: datetime) -> list:
    return list(await conn.fetch(_SUPERSEDE_SQL, out["key"], out["tenant_id"], out["id"], effective_from))


# ── tighten-only (tech lead S279 Q1) ─────────────────────────────────────────────────────────────────────────────
# The delegated pages keep their roles (ai_ops: AI gateway budgets; customer_success: a tenant's RPM and publish limit),
# but a role without settings.write may only tighten a cap there: lower it, add one, or turn a hard stop on; never
# raise, remove or soften it. The administrator (settings.write) may do both.

TIGHTEN_ONLY = ("Your role may only tighten this cap (lower it or turn the hard stop on); ask an administrator to "
                "raise it")


def tighten_only(role: Optional[str]) -> bool:
    """True for a staff role that may only tighten caps (not the administrator; the machine credential is not a role
    and keeps its own route checks)."""
    from api.core.staff_authz import SETTINGS_WRITE, has_perm

    return isinstance(role, str) and bool(role) and not has_perm(role, SETTINGS_WRITE)


def loosened(before: Optional[dict], after: dict, *, caps: tuple = (), stops: tuple = (),
             up_is_looser: tuple = (), down_is_looser: tuple = ()) -> list[str]:
    """The fields ``after`` loosens against ``before`` (a row or None = no row yet). ``caps``: a money / count cap
    where None = no cap (None after a value, or a higher value, loosens); ``stops``: booleans where True is the strict
    side (True -> False loosens); ``up_is_looser``: thresholds where a higher number acts later (alert / approval
    percentages, a retry count); ``down_is_looser``: alert floors where a lower number (or None = no alert) acts later
    (a low-balance alert). No row before: only a missing stop flag counts (a new cap can only tighten). Pure."""
    if before is None:
        return [f for f in stops if after.get(f) is False]
    out = []
    for f in caps:
        old, new = before.get(f), after.get(f)
        if old is not None and (new is None or float(new) > float(old)):
            out.append(f)
    for f in stops:
        if bool(before.get(f)) and after.get(f) is False:
            out.append(f)
    for f in up_is_looser:
        old, new = before.get(f), after.get(f)
        if old is not None and new is not None and float(new) > float(old):
            out.append(f)
    for f in down_is_looser:
        old, new = before.get(f), after.get(f)
        if old is not None and (new is None or float(new) < float(old)):
            out.append(f)
    return out


def refuse_loosening(role: Optional[str], before: Optional[dict], after: dict, **kinds: tuple) -> None:
    """Raise PermissionError (the routes answer 403) when ``role`` is tighten-only and ``after`` loosens ``before``
    (``kinds``: the ``loosened`` field groups). The administrator and the machine pass."""
    if not tighten_only(role):
        return
    worse = loosened(before, after, **kinds)
    if worse:
        raise PermissionError(f"{TIGHTEN_ONLY}: {', '.join(worse)}")


__all__ = ["APPS", "NOT_MIGRATED", "PAST_GRACE_S", "RESOURCE", "SettingsError", "TIGHTEN_ONLY", "TWO_PERSON_KEY",
           "decide", "effective_start", "history", "list_settings", "loosened", "propose", "refuse_loosening",
           "tighten_only", "two_person_on"]
