"""AA-1442 — the operator e-mail of the agency copy refresh cap (services/quality/t2_follow.py), a template of the
``ops_alert_email`` job (services/jobs/ops_alert_email_job.py) kept out of shared/ops_alerts.py (file size limit).

The caller writes the admin bell first (one per UTC month and threshold) and queues this e-mail only for a new bell;
the idempotency key keeps it to one e-mail per month and threshold.
"""
from __future__ import annotations

import html
import os
from typing import Optional

import structlog

from shared.ops_alerts import (
    KIND, MAX_ATTEMPTS, SETTINGS_PAGE_PATH, Message, Recipients, _jev_rows_html, _usd, admin_base_url, sender_config,
)

logger = structlog.get_logger()

TEMPLATE_T2_RERUN_CAP = "t2_rerun_cap"


def t2_rerun_cap_key(month: str, threshold: str) -> str:
    return f"{KIND}:{TEMPLATE_T2_RERUN_CAP}:{month}:{threshold}"


async def enqueue_t2_rerun_cap_email(conn, *, details: dict) -> Optional[str]:
    """Queue the operator e-mail of an agency copy refresh budget alert (``details``: month, threshold alert | cap,
    cap_usd, alert_pct, spent_usd, committed_usd, used_pct, over_cap, message). None when e-mail is not configured or
    this month's e-mail of the threshold is queued already."""
    if sender_config() is None:
        logger.info("ops_alert_email_not_configured", template=TEMPLATE_T2_RERUN_CAP)
        return None
    from shared.jobs import queue  # lazy: shared.jobs.worker imports shared.cost_guard

    month, threshold = str(details.get("month") or ""), str(details.get("threshold") or "")
    payload = {"template": TEMPLATE_T2_RERUN_CAP, "period": month, **details}
    job_id, created = await queue.enqueue(conn, KIND, payload, max_attempts=MAX_ATTEMPTS,
                                          idempotency_key=t2_rerun_cap_key(month, threshold), created_by="t2_follow")
    logger.info("ops_alert_email_queued" if created else "ops_alert_email_already_queued",
                job_id=job_id, template=TEMPLATE_T2_RERUN_CAP, period=month, threshold=threshold)
    return job_id if created else None


def render_t2_rerun_cap(payload: dict, *, to: Recipients, base_url: Optional[str] = None,
                        environment: Optional[str] = None) -> Message:
    """AA-1442: the agency copy refresh reached its alert share or its monthly cap."""
    env = environment or os.environ.get("ENVIRONMENT", "dev")
    link = f"{base_url or admin_base_url()}{SETTINGS_PAGE_PATH}"
    capped = payload.get("threshold") == "cap"
    used = payload.get("used_pct")
    headline = "monthly cap used" if capped else (f"{float(used):.0f}% of the monthly cap" if used is not None
                                                  else "alert")
    subject = f"[AA-CIS {env}] Agency copy refresh: {headline}"
    rows = [("Month", f"{payload.get('period')} (UTC)"),
            ("Spent", f"{_usd(payload.get('spent_usd'))} of the cap {_usd(payload.get('cap_usd'))}"),
            ("Committed (spent + queued)", f"{_usd(payload.get('committed_usd'))}"
                                           + (f" ({float(used):.1f}%)" if used is not None else "")),
            ("Alert at", f"{payload.get('alert_pct')}% of the cap"),
            ("Copies waiting", str(payload.get("over_cap") or 0))]
    action = ("Past the cap the agencies' copies of a tour whose facts changed are only marked out of date and their "
              "agencies are told. Raise cis.content.t2_rerun_monthly_cap_usd on Platform / Settings to refresh more "
              "this month." if capped else
              "The automatic refresh goes on until the cap; raise or keep cis.content.t2_rerun_monthly_cap_usd.")
    footer = "The same alert is in the admin notification bell. One e-mail per threshold and UTC month."
    text = "\n".join(["The automatic refresh of the agencies' tour copies is near or at its monthly cap.", ""]
                     + [f"{k}: {v}" for k, v in rows] + ["", action, "", f"Settings: {link}", footer])
    body = ("<div style=\"font-family:Arial,sans-serif;font-size:14px;color:#222\">"
            "<p><strong>Agency copy refresh</strong></p>"
            f"<table style=\"border-collapse:collapse\">{_jev_rows_html(rows)}</table>"
            f"<p>{html.escape(action)}</p>"
            f"<p><a href=\"{html.escape(link)}\">Open Platform / Settings</a></p>"
            f"<p style=\"color:#777;font-size:12px\">{html.escape(footer)}</p></div>")
    return Message(to=to, subject=subject, text=text, html=body)
