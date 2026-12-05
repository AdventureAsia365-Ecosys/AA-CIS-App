"""AA-825 — the retention policies (data standards DM-7 retention table, windows approved in E3).

One TableSpec per job kind. A spec has one or more parts (shared.job keeps succeeded and failed rows
for different windows); each part is "rows of this table whose retention column is older than the
window and that match `where`". Rows referenced by a foreign key are never candidates: the runner
adds a NOT EXISTS per referencing column it finds in pg_constraint (shared.job is referenced by
acp_shared.content_piece, gold_aa_internal.tenant_tour_versions and its own parent_job_id).

Changing a window is a DM-7.5 decision (Nghiệp approves) and makes the next scheduled run a DRY RUN
again (the job compares windows with the last live run).

S279 thresholds L1: the windows of llm_call_log, tenant_api_usage and shared.job are settings (Platform › Settings,
cis.retention.*; WINDOW_SETTINGS), and so is the AI reply cassette's (AA-1186, cis.retention.llm_cassette_days), and
so are the status samples', events' and external check results' (S299, cis.retention.ops_sample_days /
ops_event_days / ops_external_check_days). SPECS holds their compiled defaults (the migration seed); `current()` /
`current_specs()` apply the values in force, and the job and the status page read those. A window in WINDOW_FLOORS
never goes below the settings it names (the readers' own windows).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

from shared import ops_status_thresholds, settings, web_vitals_settings
from shared.llm_client.decide import CACHE_MAX_AGE_DAYS

# The archive bucket is the bronze bucket: shared.aws_client.bronze.bronze_bucket() (AA-902).
ARCHIVE_PREFIX = "archive"

ROLLUP_LLM_DAILY = "llm_call_daily"
ROLLUP_TENANT_USAGE_MONTHLY = "tenant_api_usage_monthly"


@dataclass(frozen=True)
class Part:
    name: str
    window_days: int
    archive: bool
    where: str = ""              # extra predicate on alias `t`, no bind parameters


@dataclass(frozen=True)
class TableSpec:
    kind: str                    # job kind name
    table: str                   # schema-qualified table
    archive_name: str            # S3 prefix segment: archive/<archive_name>/yyyy/mm/
    ts_col: str                  # retention column (indexed, with id, for the keyset)
    id_type: str                 # SQL type of the id column ('uuid' | 'bigint')
    parts: tuple[Part, ...]
    rollup: Optional[str] = None
    id_col: str = "id"           # the unique row id the keyset and the deletes use (S299: ops_sample's is sample_id)

    def windows(self) -> dict[str, int]:
        return {p.name: p.window_days for p in self.parts}


# Jev verdict cache (shared/llm_client/decide.py): a verdict older than CACHE_MAX_AGE_DAYS is never
# reused, so decision_log rows past it are history only. Rows with a human outcome (AA-756 truth
# labels, read up to 365 days by /admin/decisions/outcomes/summary) are kept.
DECISION_LOG_WINDOW_DAYS = max(180, CACHE_MAX_AGE_DAYS)

# AA-969 (root ADR 0019 d16): clean-up jobs skip the pilot tenant (shared.tenants.is_pilot, CIS 354). Added to every
# part of a table that holds tenant rows. The windows (90 / 180 days) are longer than the pilot (at most 8 weeks), so
# this only matters for a manual_override run (21 days); after the pilot (the marker cleared) the rows age out as usual.
NOT_PILOT = "NOT EXISTS (SELECT 1 FROM shared.tenants p WHERE p.tenant_id = t.tenant_id AND p.is_pilot)"

# (kind, part) -> the setting that holds the part's window (days).
WINDOW_SETTINGS: dict[tuple[str, str], str] = {
    ("retention_llm_call_log", "raw"): "cis.retention.llm_call_log_days",
    ("retention_tenant_api_usage", "raw"): "cis.retention.tenant_api_usage_days",
    ("retention_job", "succeeded"): "cis.retention.job_succeeded_days",
    ("retention_job", "failed"): "cis.retention.job_failed_days",
    ("retention_llm_cassette", "raw"): "cis.retention.llm_cassette_days",
    ("retention_ops_sample", "raw"): "cis.retention.ops_sample_days",
    ("retention_ops_event", "closed"): "cis.retention.ops_event_days",
    ("retention_ops_external_check", "raw"): "cis.retention.ops_external_check_days",
    ("retention_web_vital_sample", "raw"): web_vitals_settings.RETENTION_DAYS,
}

# (kind, part) -> settings (days) the part's window never goes below: the windows its readers read. S299: the status
# page counts the partner CRM's error budget from its app_health samples over cis.ops.status_slo_window_days
# (api/services/ops_status/slo.py) and lets a custom range start cis.ops.status_history_days back
# (api/services/ops_status/ranges.py), so retention_ops_sample keeps the largest of the three. The event timeline and
# the external strip of a range read ops_event / ops_external_check over that same custom range (store.EVENTS_SQL,
# external.RANGE_SQL / LATEST_SQL); nothing reads them over the error budget window. The assistant reads events of at
# most one day back (cis.ops.assist_changes_window_min, assist_lookup_windows_min), below every window here.
WINDOW_FLOORS: dict[tuple[str, str], tuple[str, ...]] = {
    ("retention_ops_sample", "raw"): (ops_status_thresholds.SLO_WINDOW_DAYS, ops_status_thresholds.HISTORY_DAYS),
    ("retention_ops_event", "closed"): (ops_status_thresholds.HISTORY_DAYS,),
    ("retention_ops_external_check", "raw"): (ops_status_thresholds.HISTORY_DAYS,),
}

# An incident's timeline (api/services/ops_status/incidents.py EVENTS_SQL) shows the ops events from
# cis.ops.status_incident_lookback_min before it was declared until it was resolved (or now), and incidents are kept
# for good, so those events are kept with them. The guard uses the largest lookback the setting allows (its definition
# bound, not the value in force: a later raise of the lookback still finds its events) and every app (a few extra rows
# kept beat a timeline with holes).
INCIDENT_LOOKBACK_BOUND_MIN = int(settings.definition(ops_status_thresholds.INCIDENT_LOOKBACK_MIN).max_value)
IN_INCIDENT_TIMELINE = (
    "NOT EXISTS (SELECT 1 FROM acp_shared.ops_incident i "
    f"WHERE t.occurred_at >= i.declared_at - make_interval(mins => {INCIDENT_LOOKBACK_BOUND_MIN}) "
    "AND t.occurred_at <= coalesce(i.resolved_at, now()))")


def _seed(kind: str, part: str) -> int:
    """The compiled default of a window setting (the migration seed)."""
    return int(settings.definition(WINDOW_SETTINGS[(kind, part)]).default_value)


SPECS: dict[str, TableSpec] = {s.kind: s for s in (
    TableSpec(
        kind="retention_llm_call_log", table="shared.llm_call_log", archive_name="llm_call_log",
        ts_col="created_at", id_type="uuid",
        parts=(Part("raw", _seed("retention_llm_call_log", "raw"), archive=True, where=NOT_PILOT),),
        rollup=ROLLUP_LLM_DAILY,
    ),
    TableSpec(
        kind="retention_tenant_api_usage", table="shared.tenant_api_usage",
        archive_name="tenant_api_usage", ts_col="called_at", id_type="uuid",
        parts=(Part("raw", _seed("retention_tenant_api_usage", "raw"), archive=True, where=NOT_PILOT),),
        rollup=ROLLUP_TENANT_USAGE_MONTHLY,
    ),
    TableSpec(
        kind="retention_job", table="shared.job", archive_name="job",
        ts_col="finished_at", id_type="uuid",
        parts=(
            Part("succeeded", _seed("retention_job", "succeeded"), archive=False, where="t.status = 'succeeded'"),
            # stopped_budget is a failure for retention purposes (it did not finish its work).
            Part("failed", _seed("retention_job", "failed"), archive=True,
                 where="t.status IN ('failed', 'cancelled', 'stopped_budget')"),
        ),
    ),
    TableSpec(
        kind="retention_decision_log", table="shared.decision_log", archive_name="decision_log",
        ts_col="created_at", id_type="bigint",
        parts=(Part("unlabelled", DECISION_LOG_WINDOW_DAYS, archive=True, where="t.outcome IS NULL"),),
    ),
    TableSpec(
        # Readers take the newest fetch per (account, service, day) (cost_explorer._RANGE_ROWS_SQL),
        # so a row with a strictly newer fetch of the same key is never read again. Fetches from the
        # last day are left alone so the page and an in-flight refresh see the same rows.
        kind="retention_cost_explorer_snapshot", table="shared.cost_explorer_snapshot",
        archive_name="cost_explorer_snapshot", ts_col="fetched_at", id_type="uuid",
        parts=(Part("superseded", 1, archive=False, where=(
            "EXISTS (SELECT 1 FROM shared.cost_explorer_snapshot n "
            "WHERE n.account_id = t.account_id AND n.service = t.service "
            "AND n.period_start = t.period_start AND n.fetched_at > t.fetched_at)")),),
    ),
    TableSpec(
        # AA-1186 (S295 audit): the raw model replies of the AI gateway (CIS 385) for 30 days (DM-7.1), then gone: no
        # archive, no rollup (a replay older than the window re-runs the call). No pilot guard on purpose: a cassette
        # row is a replay cache, not tenant state (services/tenant_backup/catalogue.py), and the window is a privacy
        # promise that the pilot does not suspend.
        kind="retention_llm_cassette", table="shared.llm_cassette", archive_name="llm_cassette",
        ts_col="created_at", id_type="uuid",
        parts=(Part("raw", _seed("retention_llm_cassette", "raw"), archive=False),),
    ),
    TableSpec(
        # S299 (C4.3 W49 finding 7): the 5-minute status samples of the Ecosystem status page (CIS 475, job kind
        # ops_status_sample), up to ~4,000 rows a day, kept for ever until now. No archive, no rollup (ops history, no
        # tenant column, nothing bills from it), no pilot guard (no tenant rows). Window: the setting, floored by the
        # status page's own windows (WINDOW_FLOORS). Keyset on (sampled_at, sample_id); index ops_sample_sampled_at_idx.
        kind="retention_ops_sample", table="acp_shared.ops_sample", archive_name="ops_sample",
        ts_col="sampled_at", id_type="bigint", id_col="sample_id",
        parts=(Part("raw", _seed("retention_ops_sample", "raw"), archive=False),),
    ),
    TableSpec(
        # S299 (AA-838, CIS 507): the status page's event timeline (CIS 475: deploys, failed rollouts, alarm periods,
        # service drops), a few hundred rows a month. The retention column is ended_at, so an event is kept for the
        # window after it ENDED (a long alarm stays on every range it overlaps) and an open event (ended_at NULL) is
        # never a candidate. Events inside an incident's timeline are kept (IN_INCIDENT_TIMELINE). No archive, no
        # rollup, no pilot guard (no tenant column). Keyset on (ended_at, event_id); index ops_event_ended_at_idx.
        kind="retention_ops_event", table="acp_shared.ops_event", archive_name="ops_event",
        ts_col="ended_at", id_type="bigint", id_col="event_id",
        parts=(Part("closed", _seed("retention_ops_event", "closed"), archive=False, where=IN_INCIDENT_TIMELINE),),
    ),
    TableSpec(
        # S299 (AA-838, CIS 507): the external check results (CIS 485 / 492, about 800 rows a day from the worker and
        # the GitHub workflow). No archive, no rollup, no pilot guard. Window floored by the status page's longest
        # range (WINDOW_FLOORS). Keyset on (checked_at, check_id); index ops_external_check_checked_at_idx.
        kind="retention_ops_external_check", table="acp_shared.ops_external_check", archive_name="ops_external_check",
        ts_col="checked_at", id_type="bigint", id_col="check_id",
        parts=(Part("raw", _seed("retention_ops_external_check", "raw"), archive=False),),
    ),
    TableSpec(
        # AA-1201 (S304, CIS 522): the Web Vitals samples of the four Next.js apps (one row per metric value of a
        # sampled page view). No archive, no rollup (the admin page reads at most the window back), no pilot guard (no
        # tenant column, no personal data). Window: cis.retention.web_vital_days, which is also the longest range the
        # page offers. Keyset on (received_at, sample_id); index web_vital_sample_received_at_idx.
        kind="retention_web_vital_sample", table="acp_shared.web_vital_sample", archive_name="web_vital_sample",
        ts_col="received_at", id_type="bigint", id_col="sample_id",
        parts=(Part("raw", _seed("retention_web_vital_sample", "raw"), archive=False),),
    ),
)}


def window_days(kind: str, part: Part) -> int:
    """The window in force of one part: its setting (or compiled window), never below the settings of WINDOW_FLOORS."""
    key = WINDOW_SETTINGS.get((kind, part.name))
    days = int(settings.get(key)) if key else part.window_days
    floors = [int(settings.get(f)) for f in WINDOW_FLOORS.get((kind, part.name), ())]
    return max([days, *floors])


def current(spec: TableSpec) -> TableSpec:
    """``spec`` with the windows in force (the settings of WINDOW_SETTINGS; other parts unchanged)."""
    parts = tuple(replace(p, window_days=window_days(spec.kind, p)) for p in spec.parts)
    return replace(spec, parts=parts)


def current_specs() -> dict[str, TableSpec]:
    return {kind: current(s) for kind, s in SPECS.items()}


def spec_for(kind: str) -> TableSpec:
    try:
        return current(SPECS[kind])
    except KeyError:
        raise ValueError(f"unknown retention kind {kind!r}; one of {sorted(SPECS)}")
