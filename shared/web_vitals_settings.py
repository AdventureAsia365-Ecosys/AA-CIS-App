"""AA-1201 (S304, the Web Vitals slice; CIS 522) — the limits of the Web Vitals ingest and the thresholds of the admin
page Platform › Web Vitals, on Platform › Settings (area "web_vitals", the retention window in area "retention").

The ingest (``POST /content/web-vitals/v1/samples``, api/routers/web_vitals.py) reads the sample share, the per-minute
limits (per caller address and app, and for all callers together), the body and metric caps and the allowed site
hosts; the page (``GET /admin/platform/web-vitals``) lists at most ``max_routes_shown`` routes, colours the 75th
percentile of each metric with its good / poor pair and greys a value with fewer samples than ``min_samples``
(tech lead S279: a threshold or limit is a setting, never a code literal). The defaults are the web.dev Web Vitals
thresholds.

``shared.settings.get`` serves the last snapshot and the compiled default before the first refresh, so a read never
blocks a request and never fails. The keys equal the CIS 522 seed (tests/integration/test_aa1201_migration_522.py and
the settings-lint reader check, tests/unit/test_s279_settings_lint.py).
"""
from __future__ import annotations

from shared import settings

SAMPLE_PCT = "cis.web_vitals.sample_pct"
INGEST_REQUESTS_PER_MINUTE = "cis.web_vitals.ingest_requests_per_minute"
INGEST_GLOBAL_PER_MINUTE = "cis.web_vitals.ingest_global_per_minute"
MAX_BODY_BYTES = "cis.web_vitals.max_body_bytes"
MAX_METRICS_PER_REPORT = "cis.web_vitals.max_metrics_per_report"
ALLOWED_ORIGIN_HOSTS = "cis.web_vitals.allowed_origin_hosts"
MIN_SAMPLES = "cis.web_vitals.min_samples"
MAX_ROUTES_SHOWN = "cis.web_vitals.max_routes_shown"
LCP_GOOD_MS = "cis.web_vitals.lcp_good_ms"
LCP_POOR_MS = "cis.web_vitals.lcp_poor_ms"
INP_GOOD_MS = "cis.web_vitals.inp_good_ms"
INP_POOR_MS = "cis.web_vitals.inp_poor_ms"
CLS_GOOD = "cis.web_vitals.cls_good"
CLS_POOR = "cis.web_vitals.cls_poor"
FCP_GOOD_MS = "cis.web_vitals.fcp_good_ms"
FCP_POOR_MS = "cis.web_vitals.fcp_poor_ms"
TTFB_GOOD_MS = "cis.web_vitals.ttfb_good_ms"
TTFB_POOR_MS = "cis.web_vitals.ttfb_poor_ms"
RETENTION_DAYS = "cis.retention.web_vital_days"

METRICS = ("LCP", "INP", "CLS", "FCP", "TTFB")
# metric -> (good key, poor key, unit shown on the page)
THRESHOLD_KEYS: dict[str, tuple[str, str, str]] = {
    "LCP": (LCP_GOOD_MS, LCP_POOR_MS, "ms"),
    "INP": (INP_GOOD_MS, INP_POOR_MS, "ms"),
    "CLS": (CLS_GOOD, CLS_POOR, ""),
    "FCP": (FCP_GOOD_MS, FCP_POOR_MS, "ms"),
    "TTFB": (TTFB_GOOD_MS, TTFB_POOR_MS, "ms"),
}

ALL = (SAMPLE_PCT, INGEST_REQUESTS_PER_MINUTE, INGEST_GLOBAL_PER_MINUTE, MAX_BODY_BYTES, MAX_METRICS_PER_REPORT,
       ALLOWED_ORIGIN_HOSTS, MIN_SAMPLES, MAX_ROUTES_SHOWN,
       *(k for good, poor, _ in THRESHOLD_KEYS.values() for k in (good, poor)), RETENTION_DAYS)


def sample_pct() -> float:
    return float(settings.get(SAMPLE_PCT))


def ingest_requests_per_minute() -> int:
    return int(settings.get(INGEST_REQUESTS_PER_MINUTE))


def ingest_global_per_minute() -> int:
    """Reports accepted per minute from all callers together (bounds the rows a flood from many addresses writes)."""
    return int(settings.get(INGEST_GLOBAL_PER_MINUTE))


def max_body_bytes() -> int:
    return int(settings.get(MAX_BODY_BYTES))


def max_metrics_per_report() -> int:
    return int(settings.get(MAX_METRICS_PER_REPORT))


def allowed_origin_hosts() -> list[str]:
    """The host names (lower case, no leading dot) whose origin, or a sub-domain of it, may report."""
    raw = settings.get(ALLOWED_ORIGIN_HOSTS) or []
    return [str(h).strip().lower().lstrip(".") for h in raw if str(h).strip()]


def min_samples() -> int:
    return int(settings.get(MIN_SAMPLES))


def max_routes_shown() -> int:
    """The most routes the admin page lists (the busiest of the range)."""
    return int(settings.get(MAX_ROUTES_SHOWN))


def retention_days() -> int:
    return int(settings.get(RETENTION_DAYS))


def thresholds() -> dict[str, dict]:
    """metric -> {"good", "poor", "unit", "good_key", "poor_key"}; poor is never below good (a pair edited in the wrong
    order reads as one line)."""
    out = {}
    for metric, (good_key, poor_key, unit) in THRESHOLD_KEYS.items():
        good = float(settings.get(good_key))
        poor = max(good, float(settings.get(poor_key)))
        out[metric] = {"good": good, "poor": poor, "unit": unit, "good_key": good_key, "poor_key": poor_key}
    return out
