"""AA-1140 (S289, the Ecosystem status page; CIS 475) — the limits the status page draws and judges against, on
Platform › Settings (area "ops").

The page (``/admin/overview``, ``GET /admin/overview/status``, ``api/services/ops_status/``) colours every app, chart,
tile and queue from these values and draws them as its warn / critical lines (tech lead S279: a threshold is a setting,
maker-checker and audited, with the S285 advisory value as the seeded default). Two warn values are the in-app check
settings of CIS 469 (``cis.ops.role_connections_pct``, ``cis.ops.xid_age_limit``, :mod:`shared.ops_thresholds`), so a
tile and its alert never disagree; the critical value next to them is new here. A signal with a CloudWatch alarm keeps
the alarm's own limit as the authority (S287 D2); these values only colour the page.

``shared.settings.get`` serves the last snapshot and the compiled default before the first refresh, so a read never
blocks the endpoint and never fails. The keys equal the CIS 475 seed (tests/integration/test_aa1140_migration_475.py and
the settings-lint reader check, tests/unit/test_s279_settings_lint.py).
"""
from __future__ import annotations

from shared import ops_thresholds, settings

ERROR_RATE_WARN_PCT = "cis.ops.status_error_rate_warn_pct"
ERROR_RATE_CRIT_PCT = "cis.ops.status_error_rate_crit_pct"
CLIENT_ERROR_WARN_PCT = "cis.ops.status_client_error_warn_pct"
P95_WARN_MS = "cis.ops.status_p95_warn_ms"
P95_CRIT_MS = "cis.ops.status_p95_crit_ms"
LAMBDA_P95_LIMIT_MS = "cis.ops.status_lambda_p95_limit_ms"
MIN_REQUESTS = "cis.ops.status_min_requests"
QUEUE_WAIT_WARN_MIN = "cis.ops.status_queue_wait_warn_min"
QUEUE_WAIT_CRIT_MIN = "cis.ops.status_queue_wait_crit_min"
RDS_CPU_WARN_PCT = "cis.ops.status_rds_cpu_warn_pct"
RDS_CPU_CRIT_PCT = "cis.ops.status_rds_cpu_crit_pct"
RDS_CONNECTIONS_WARN_PCT = "cis.ops.status_rds_connections_warn_pct"
RDS_CONNECTIONS_CRIT_PCT = "cis.ops.status_rds_connections_crit_pct"
ROLE_CONNECTIONS_CRIT_PCT = "cis.ops.status_role_connections_crit_pct"
RDS_FREE_STORAGE_WARN_GIB = "cis.ops.status_rds_free_storage_warn_gib"
RDS_FREE_STORAGE_CRIT_GIB = "cis.ops.status_rds_free_storage_crit_gib"
# CIS 477: free storage as a share of the allocated storage; the GiB pair above is the fallback (size unknown)
RDS_FREE_WARN_PCT = "cis.ops.status_rds_free_warn_pct"
RDS_FREE_CRIT_PCT = "cis.ops.status_rds_free_crit_pct"
XID_AGE_CRIT = "cis.ops.status_xid_age_crit"
UPTIME_SLO_PCT = "cis.ops.status_uptime_slo_pct"
STALE_FACTOR = "cis.ops.status_stale_factor"
HISTORY_DAYS = "cis.ops.status_history_days"
GUARD_STALE_HOURS = "cis.ops.status_guard_stale_hours"
# CIS 483 (AA-1141, the P1 features of the page): alert ack / snooze / mute, the cost anomaly banner, the capacity
# forecast. Every window, factor, floor and limit below is a setting (tech lead S279), never a code literal.
ACK_REASON_MIN_CHARS = "cis.ops.status_ack_reason_min_chars"
ACK_HOURS = "cis.ops.status_ack_hours"
MUTE_MAX_DAYS = "cis.ops.status_mute_max_days"
SNOOZE_TOMORROW_HOUR = "cis.ops.status_snooze_tomorrow_hour"
SNOOZE_CHOICES_HOURS = "cis.ops.status_snooze_choices_hours"
COST_ANOMALY_FACTOR = "cis.ops.status_cost_anomaly_factor"
COST_ANOMALY_BASELINE_DAYS = "cis.ops.status_cost_anomaly_baseline_days"
COST_ANOMALY_FLOOR_USD_H = "cis.ops.status_cost_anomaly_floor_usd_h"
FORECAST_WINDOW_DAYS = "cis.ops.status_forecast_window_days"
FORECAST_WARN_DAYS = "cis.ops.status_forecast_warn_days"
FORECAST_CRIT_DAYS = "cis.ops.status_forecast_crit_days"
# CIS 486 (AA-1142, the P2 features of the page): the availability objective, its budget-left warn line and its burn
# rate alerts, the certificate limits of the external checks, the incident timeline lookback and the per-agency ranking
# size.
SLO_TARGET_PCT = "cis.ops.status_slo_target_pct"
SLO_WINDOW_DAYS = "cis.ops.status_slo_window_days"
SLO_BUDGET_WARN_PCT = "cis.ops.status_slo_budget_warn_pct"
BURN_FAST_WINDOW_MIN = "cis.ops.status_burn_fast_window_min"
BURN_FAST_FACTOR = "cis.ops.status_burn_fast_factor"
BURN_SLOW_WINDOW_HOURS = "cis.ops.status_burn_slow_window_hours"
BURN_SLOW_FACTOR = "cis.ops.status_burn_slow_factor"
CERT_WARN_DAYS = "cis.ops.status_cert_warn_days"
CERT_CRIT_DAYS = "cis.ops.status_cert_crit_days"
INCIDENT_LOOKBACK_MIN = "cis.ops.status_incident_lookback_min"
TENANT_TOP_N = "cis.ops.status_tenant_top_n"
# CIS 509 (AA-1198, the leftovers of the page): the SEV1/2 push (switch, severity floor, how long an item must be gone
# before its episode ends) and the GitHub Actions cache source (per-repo limit, how often it is read).
PUSH_ENABLED = "cis.ops.status_push_enabled"
PUSH_FLOOR = "cis.ops.status_push_floor"
PUSH_CLEAR_MINUTES = "cis.ops.status_push_clear_minutes"
ACTIONS_CACHE_LIMIT_GB = "cis.ops.status_actions_cache_limit_gb"
ACTIONS_CACHE_EVERY_MINUTES = "cis.ops.status_actions_cache_every_minutes"
# AA-1300: how many Needs-attention rows the Now tab lists before "Show all" (its headline counts every item).
NOW_ITEMS = "cis.ops.status_now_items"

ALL = (ERROR_RATE_WARN_PCT, ERROR_RATE_CRIT_PCT, CLIENT_ERROR_WARN_PCT, P95_WARN_MS, P95_CRIT_MS, LAMBDA_P95_LIMIT_MS,
       MIN_REQUESTS, QUEUE_WAIT_WARN_MIN, QUEUE_WAIT_CRIT_MIN, RDS_CPU_WARN_PCT, RDS_CPU_CRIT_PCT,
       RDS_CONNECTIONS_WARN_PCT, RDS_CONNECTIONS_CRIT_PCT, ROLE_CONNECTIONS_CRIT_PCT, RDS_FREE_STORAGE_WARN_GIB,
       RDS_FREE_STORAGE_CRIT_GIB, RDS_FREE_WARN_PCT, RDS_FREE_CRIT_PCT, XID_AGE_CRIT, UPTIME_SLO_PCT, STALE_FACTOR,
       HISTORY_DAYS, GUARD_STALE_HOURS, ACK_REASON_MIN_CHARS, ACK_HOURS, MUTE_MAX_DAYS, SNOOZE_TOMORROW_HOUR,
       SNOOZE_CHOICES_HOURS, COST_ANOMALY_FACTOR, COST_ANOMALY_BASELINE_DAYS, COST_ANOMALY_FLOOR_USD_H,
       FORECAST_WINDOW_DAYS, FORECAST_WARN_DAYS, FORECAST_CRIT_DAYS, SLO_TARGET_PCT, SLO_WINDOW_DAYS,
       SLO_BUDGET_WARN_PCT, BURN_FAST_WINDOW_MIN, BURN_FAST_FACTOR, BURN_SLOW_WINDOW_HOURS, BURN_SLOW_FACTOR,
       CERT_WARN_DAYS, CERT_CRIT_DAYS, INCIDENT_LOOKBACK_MIN, TENANT_TOP_N, PUSH_ENABLED, PUSH_FLOOR,
       PUSH_CLEAR_MINUTES, ACTIONS_CACHE_LIMIT_GB, ACTIONS_CACHE_EVERY_MINUTES, NOW_ITEMS)
PUSH_FLOORS = ("sev1", "sev2")


def _num(key: str) -> float:
    return float(settings.get(key))


def _pair(warn_key: str, crit_key: str, *, below: bool = False) -> dict:
    """{warn, crit, warn_key, crit_key, dir}: a critical value on the wrong side of its warn is moved to the warn
    value (the stricter of the two wins), so a pair edited out of order never hides the warn line."""
    warn, crit = _num(warn_key), _num(crit_key)
    crit = min(crit, warn) if below else max(crit, warn)
    return {"warn": warn, "crit": crit, "warn_key": warn_key, "crit_key": crit_key,
            "dir": "below" if below else "above"}


def error_rate() -> dict:
    return _pair(ERROR_RATE_WARN_PCT, ERROR_RATE_CRIT_PCT)


def p95_ms() -> dict:
    return _pair(P95_WARN_MS, P95_CRIT_MS)


def queue_wait_min() -> dict:
    return _pair(QUEUE_WAIT_WARN_MIN, QUEUE_WAIT_CRIT_MIN)


def rds_cpu_pct() -> dict:
    return _pair(RDS_CPU_WARN_PCT, RDS_CPU_CRIT_PCT)


def rds_connections_pct() -> dict:
    return _pair(RDS_CONNECTIONS_WARN_PCT, RDS_CONNECTIONS_CRIT_PCT)


def rds_free_storage_gib() -> dict:
    """The deprecated fallback (CIS 475): fixed GiB limits, used only while the allocated storage is unknown."""
    return _pair(RDS_FREE_STORAGE_WARN_GIB, RDS_FREE_STORAGE_CRIT_GIB, below=True)


def rds_free_storage_pct() -> dict:
    """Free storage limits as a share (%) of the allocated storage (CIS 477)."""
    return _pair(RDS_FREE_WARN_PCT, RDS_FREE_CRIT_PCT, below=True)


def rds_free_storage(allocated_gib: float | None) -> dict:
    """The free storage limits in GiB for a volume of ``allocated_gib``: the CIS 477 share of it (``basis`` pct, with
    ``warn_pct`` / ``crit_pct`` and ``allocated_gib`` so the page can say "20 % = 4 GiB"), or the CIS 475 GiB pair
    (``basis`` gib) while the size is unknown. A share follows the volume as storage autoscaling grows it."""
    if not allocated_gib or allocated_gib <= 0:
        return {**rds_free_storage_gib(), "basis": "gib"}
    pct = rds_free_storage_pct()
    size = float(allocated_gib)
    return {"warn": round(size * pct["warn"] / 100.0, 2), "crit": round(size * pct["crit"] / 100.0, 2),
            "warn_pct": pct["warn"], "crit_pct": pct["crit"], "allocated_gib": size,
            "warn_key": RDS_FREE_WARN_PCT, "crit_key": RDS_FREE_CRIT_PCT, "dir": "below", "basis": "pct"}


def role_connections_pct() -> dict:
    """Warn = the in-app check value (cis.ops.role_connections_pct, CIS 469), critical = this page's value."""
    warn = ops_thresholds.role_connections_pct()
    crit = max(_num(ROLE_CONNECTIONS_CRIT_PCT), warn)
    return {"warn": warn, "crit": crit, "warn_key": ops_thresholds.ROLE_CONNECTIONS_PCT,
            "crit_key": ROLE_CONNECTIONS_CRIT_PCT, "dir": "above"}


def xid_age() -> dict:
    """Warn = the in-app check value (cis.ops.xid_age_limit, CIS 469), critical = this page's value."""
    warn = float(ops_thresholds.xid_age_limit())
    crit = max(_num(XID_AGE_CRIT), warn)
    return {"warn": warn, "crit": crit, "warn_key": ops_thresholds.XID_AGE_LIMIT, "crit_key": XID_AGE_CRIT,
            "dir": "above"}


def client_error_warn_pct() -> float:
    return _num(CLIENT_ERROR_WARN_PCT)


def lambda_p95_limit_ms() -> float:
    return _num(LAMBDA_P95_LIMIT_MS)


def min_requests() -> int:
    return int(settings.get(MIN_REQUESTS))


def uptime_slo_pct() -> float:
    return _num(UPTIME_SLO_PCT)


def stale_factor() -> float:
    return _num(STALE_FACTOR)


def history_days() -> int:
    return int(settings.get(HISTORY_DAYS))


def guard_stale_hours() -> float:
    return _num(GUARD_STALE_HOURS)


def ack_reason_min_chars() -> int:
    return int(settings.get(ACK_REASON_MIN_CHARS))


def ack_hours() -> int:
    return int(settings.get(ACK_HOURS))


def mute_max_days() -> int:
    return int(settings.get(MUTE_MAX_DAYS))


def snooze_tomorrow_hour() -> int:
    return int(settings.get(SNOOZE_TOMORROW_HOUR))


def snooze_choices_hours() -> list[int]:
    """The snooze lengths (hours) the page offers next to "until tomorrow", ascending, each once (the setting's allowed
    values bound each one)."""
    return sorted({int(h) for h in settings.get(SNOOZE_CHOICES_HOURS) or []})


def cost_anomaly() -> dict:
    """{factor, baseline_days, floor_usd_h}: an hour's AI spend of one app x provider x route is abnormal above
    ``max(factor x its median hour over baseline_days, floor_usd_h)``."""
    return {"factor": _num(COST_ANOMALY_FACTOR), "baseline_days": int(settings.get(COST_ANOMALY_BASELINE_DAYS)),
            "floor_usd_h": _num(COST_ANOMALY_FLOOR_USD_H), "factor_key": COST_ANOMALY_FACTOR,
            "baseline_days_key": COST_ANOMALY_BASELINE_DAYS, "floor_key": COST_ANOMALY_FLOOR_USD_H}


def forecast() -> dict:
    """{window_days, warn, crit}: the trend window of the capacity forecast and its days-left limits (fewer days left
    is worse: a critical value above its warn value is moved to the warn value)."""
    warn = _num(FORECAST_WARN_DAYS)
    return {"window_days": int(settings.get(FORECAST_WINDOW_DAYS)), "warn": warn,
            "crit": min(_num(FORECAST_CRIT_DAYS), warn), "warn_key": FORECAST_WARN_DAYS,
            "crit_key": FORECAST_CRIT_DAYS, "window_key": FORECAST_WINDOW_DAYS, "dir": "below"}


def acks() -> dict:
    """The ack / snooze / mute rules: the shortest reason, how long an Ack lasts, the longest mute, the snooze lengths
    offered (hours) and the hour of the viewer's clock "until tomorrow" ends at."""
    return {"reason_min_chars": ack_reason_min_chars(), "ack_hours": ack_hours(), "mute_max_days": mute_max_days(),
            "snooze_hours": snooze_choices_hours(), "snooze_tomorrow_hour": snooze_tomorrow_hour(),
            "reason_key": ACK_REASON_MIN_CHARS, "ack_hours_key": ACK_HOURS, "mute_max_days_key": MUTE_MAX_DAYS,
            "snooze_hours_key": SNOOZE_CHOICES_HOURS, "snooze_tomorrow_hour_key": SNOOZE_TOMORROW_HOUR}


def slo() -> dict:
    """The availability objective of every app and its burn rate alerts: {target_pct, window_days, budget_warn_pct,
    fast: {window_min, factor}, slow: {window_hours, factor}, min_requests} (the CIS 475 minimum of requests a window
    needs). ``budget_warn_pct``: the error budget left (%) at or under which the page colours the budget amber."""
    return {"target_pct": _num(SLO_TARGET_PCT), "window_days": int(settings.get(SLO_WINDOW_DAYS)),
            "budget_warn_pct": _num(SLO_BUDGET_WARN_PCT), "budget_warn_key": SLO_BUDGET_WARN_PCT,
            "fast": {"window_min": int(settings.get(BURN_FAST_WINDOW_MIN)), "factor": _num(BURN_FAST_FACTOR)},
            "slow": {"window_hours": int(settings.get(BURN_SLOW_WINDOW_HOURS)), "factor": _num(BURN_SLOW_FACTOR)},
            "min_requests": min_requests(), "target_key": SLO_TARGET_PCT, "window_key": SLO_WINDOW_DAYS,
            "fast_window_key": BURN_FAST_WINDOW_MIN, "fast_factor_key": BURN_FAST_FACTOR,
            "slow_window_key": BURN_SLOW_WINDOW_HOURS, "slow_factor_key": BURN_SLOW_FACTOR,
            "min_requests_key": MIN_REQUESTS}


def cert_days() -> dict:
    """The certificate days-left limits of the external checks (fewer days left is worse: a critical value above its
    warn value is moved to the warn value)."""
    warn = _num(CERT_WARN_DAYS)
    return {"warn": warn, "crit": min(_num(CERT_CRIT_DAYS), warn), "warn_key": CERT_WARN_DAYS,
            "crit_key": CERT_CRIT_DAYS, "dir": "below"}


def incident_lookback_min() -> int:
    return int(settings.get(INCIDENT_LOOKBACK_MIN))


def tenant_top_n() -> int:
    return int(settings.get(TENANT_TOP_N))


def now_items() -> int:
    return int(settings.get(NOW_ITEMS))


def push() -> dict:
    """AA-1198: the SEV1/2 push rules: {enabled, floor ("sev1" | "sev2"), clear_minutes}. A floor outside the allowed
    values (the setting's own list bounds it) reads as "sev1", the narrower one."""
    floor = str(settings.get(PUSH_FLOOR) or "sev1").strip().lower()
    return {"enabled": bool(settings.get(PUSH_ENABLED)), "floor": floor if floor in PUSH_FLOORS else "sev1",
            "clear_minutes": int(settings.get(PUSH_CLEAR_MINUTES)), "enabled_key": PUSH_ENABLED,
            "floor_key": PUSH_FLOOR, "clear_minutes_key": PUSH_CLEAR_MINUTES}


def actions_cache() -> dict:
    """AA-1198: the GitHub Actions cache source: {limit_gb, every_minutes} (the per-repo cache limit the forecast
    measures against, and how often the sampler reads the usage)."""
    return {"limit_gb": _num(ACTIONS_CACHE_LIMIT_GB), "every_minutes": int(settings.get(ACTIONS_CACHE_EVERY_MINUTES)),
            "limit_key": ACTIONS_CACHE_LIMIT_GB, "every_minutes_key": ACTIONS_CACHE_EVERY_MINUTES}


def snapshot() -> dict:
    """Every limit the page draws, in one dict (the endpoint's ``thresholds`` block; the page links each key to
    Platform › Settings)."""
    return {
        "error_rate_pct": error_rate(),
        "client_error_warn_pct": {"warn": client_error_warn_pct(), "warn_key": CLIENT_ERROR_WARN_PCT, "dir": "above"},
        "p95_ms": p95_ms(),
        "lambda_p95_limit_ms": {"warn": lambda_p95_limit_ms(), "warn_key": LAMBDA_P95_LIMIT_MS, "dir": "above"},
        "min_requests": {"value": min_requests(), "key": MIN_REQUESTS},
        "queue_wait_min": queue_wait_min(),
        "rds_cpu_pct": rds_cpu_pct(),
        "rds_connections_pct": rds_connections_pct(),
        "role_connections_pct": role_connections_pct(),
        "rds_free_storage_gib": rds_free_storage_gib(),
        "rds_free_storage_pct": rds_free_storage_pct(),
        "xid_age": xid_age(),
        "uptime_slo_pct": {"value": uptime_slo_pct(), "key": UPTIME_SLO_PCT},
        "stale_factor": {"value": stale_factor(), "key": STALE_FACTOR},
        "history_days": {"value": history_days(), "key": HISTORY_DAYS},
        "guard_stale_hours": {"value": guard_stale_hours(), "key": GUARD_STALE_HOURS},
        "app_spend_near_pct": {"warn": ops_thresholds.app_spend_near_ratio() * 100.0,
                               "warn_key": ops_thresholds.APP_SPEND_NEAR_PCT, "dir": "above"},
        "acks": acks(),
        "cost_anomaly": cost_anomaly(),
        "forecast": forecast(),
        "slo": slo(),
        "cert_days": cert_days(),
        "incident_lookback_min": {"value": incident_lookback_min(), "key": INCIDENT_LOOKBACK_MIN},
        "tenant_top_n": {"value": tenant_top_n(), "key": TENANT_TOP_N},
        "status_now_items": {"value": now_items(), "key": NOW_ITEMS},
        "push": push(),
        "actions_cache": actions_cache(),
    }
