"""AA-828 — job kind `ops_alert_email`: send one operator alert e-mail through SES.

Queued by shared.ops_alerts.enqueue_spend_budget_email when the cost guard writes a spend budget bell
row (shared.cost_guard.maybe_alert). Payload: {"template": "spend_budget", "period", "threshold",
"alert_pct", "used_pct", "message", "budget": RunBudget.summary()}. AA-913: also {"template": "test",
"requested_by"} from "Send test e-mail" on Platform › Alert recipients (api/services/alert_recipients.py).
AA-845: {"template": "jev_credit_low" | "jev_credit_exhausted", "test", ...} from the Jev credit bells
(shared/jev_credit.py, shared/llm_client/decide.maybe_alert_jev_credit).
AA-1003 R2 added {"template": "inquiry_handoff_gap"} for the TP-03 hourly check; the R0 hotfix removed it with TP-03.
AA-1018: {"template": "llm_circuit_open", connection_key, error_class, models, open_until, ...} from the LLM breaker
when a connection circuit opens (shared/llm_client/breaker.alert_connection_open), once per connection, class and day.
AA-642 (S263 L2, B4): {"template": "dfs_balance_low", balance_usd, threshold_usd, ...} from the daily DataForSEO
balance check and {"template": "llm_cost_mismatch", window, mismatches, mismatch_count} from the nightly LLM cost
reconcile, each when its bell row was just written, once per UTC day.
AA-1025 B3 / B5: {"template": "provider_circuit_open", connection_key, label, error_class, ...} when a Jev /
DataForSEO / Geoapify circuit opens (shared/provider_circuit.alert_open), once per connection, class and day; and
{"template": "provider_credit_low", connection_key, estimated_left_usd, threshold_usd, ...} when a vendor API's
estimated credit falls under its threshold (shared/provider_credit.check_low_credit), once per connection and day.

Recipients (AA-913, shared/alert_recipients.ops_recipients): the confirmed rows of shared.alert_recipient plus
ALERT_EMAIL_TO, lower case, deduplicated; all in the To of one message (internal staff). When the alerts topic is
configured (ALERTS_TOPIC_ARN and ALERT_BOOTSTRAP_EMAIL set) the job first reconciles the table with SNS (one
ListSubscriptionsByTopic; a failure is logged and noted in the result, never fatal), so an address that unsubscribed
through an alert's link stops getting this mail too.

- SES_FROM_ADDRESS empty, or nobody to mail (no confirmed row and ALERT_EMAIL_TO empty) when the job runs ->
  succeeds as `skipped` with the reason.
- SES refusal a retry cannot fix (rejected address, sender not allowed, account paused) -> NonRetryable;
  throttling, network and 5xx errors are retried by the runner (backoff, MAX_ATTEMPTS).
- Delivery is at least once: a worker that dies after SES accepted the message but before the job is
  marked succeeded re-sends it when the reaper re-queues the job.
"""
from __future__ import annotations

from typing import Optional

import structlog

from shared import alert_recipients, ops_alerts, t2_rerun_alerts
from shared.aws_client import ses_mailer
from shared import mail_roles
from shared.jobs.registry import JobContext, NonRetryable, job_kind

logger = structlog.get_logger()

_RENDERERS = {
    ops_alerts.TEMPLATE_SPEND_BUDGET: ops_alerts.render_spend_budget,
    ops_alerts.TEMPLATE_TEST: ops_alerts.render_test,
    ops_alerts.TEMPLATE_PLACE_DEDUPE_HELD: ops_alerts.render_place_dedupe_held,   # AA-847
    ops_alerts.TEMPLATE_JEV_CREDIT_LOW: ops_alerts.render_jev_credit,              # AA-845
    ops_alerts.TEMPLATE_JEV_CREDIT_EXHAUSTED: ops_alerts.render_jev_credit,        # AA-845
    ops_alerts.TEMPLATE_WRITING_MEMORY_ROLLBACK: ops_alerts.render_writing_memory_rollback,   # AA-920
    ops_alerts.TEMPLATE_LLM_CIRCUIT_OPEN: ops_alerts.render_llm_circuit_open,         # AA-1018
    ops_alerts.TEMPLATE_DFS_BALANCE_LOW: ops_alerts.render_dfs_balance_low,           # AA-642 (S263 L2, B4)
    ops_alerts.TEMPLATE_LLM_COST_MISMATCH: ops_alerts.render_llm_cost_mismatch,       # AA-642 (S263 L2, B4)
    ops_alerts.TEMPLATE_PROVIDER_CIRCUIT_OPEN: ops_alerts.render_provider_circuit_open,   # AA-1025 B3
    ops_alerts.TEMPLATE_PROVIDER_CREDIT_LOW: ops_alerts.render_provider_credit_low,       # AA-1025 B5
    ops_alerts.TEMPLATE_SETTING_SELF_APPROVED: ops_alerts.render_setting_self_approved,   # S279 thresholds L1
    ops_alerts.TEMPLATE_SETTING_OUT_OF_BOUNDS: ops_alerts.render_setting_out_of_bounds,   # S279 thresholds L1
    t2_rerun_alerts.TEMPLATE_T2_RERUN_CAP: t2_rerun_alerts.render_t2_rerun_cap,     # AA-1442: agency copy cap
}
WORKER_ACTOR = f"job:{ops_alerts.KIND}"


async def _reconcile(ctx: JobContext) -> Optional[str]:
    """Best effort: bring the table in line with SNS before reading it. Returns the error code, or None."""
    cfg = alert_recipients.topic_config()
    if cfg is None:
        return None
    client = ctx.resources.get("sns") or alert_recipients.sns_client(cfg.region)
    try:
        await alert_recipients.reconcile(ctx.pool, client, cfg, actor=WORKER_ACTOR)
    except alert_recipients.SnsError as exc:
        logger.warning("ops_alert_email_reconcile_failed", job_id=ctx.job_id, code=exc.code)
        return exc.code
    except Exception as exc:  # noqa: BLE001 — DB / unexpected: the mail still goes to whoever the table already lists
        logger.warning("ops_alert_email_reconcile_failed", job_id=ctx.job_id, code=type(exc).__name__)
        return type(exc).__name__
    return None


@job_kind(ops_alerts.KIND, concurrency=1, max_attempts=ops_alerts.MAX_ATTEMPTS, expected_seconds=60)
async def run(ctx: JobContext) -> dict:
    template = ctx.payload.get("template")
    render = _RENDERERS.get(template)
    if render is None:
        raise NonRetryable(f"unknown ops alert template {template!r}")
    cfg = ses_mailer.sender_config()
    if cfg is None:
        logger.info("ops_alert_email_skipped", job_id=ctx.job_id, reason="SES_FROM_ADDRESS unset")
        return {"status": "skipped", "reason": "SES_FROM_ADDRESS unset"}
    reconcile_error = await _reconcile(ctx)
    to, read_error = await alert_recipients.ops_recipients(ctx.pool)
    notes = {k: v for k, v in (("reconcile_error", reconcile_error), ("recipients_error", read_error)) if v}
    if not to:
        reason = "no confirmed recipient and ALERT_EMAIL_TO unset"
        logger.info("ops_alert_email_skipped", job_id=ctx.job_id, reason=reason)
        return {"status": "skipped", "reason": reason, **notes}
    message = mail_roles.route(render(ctx.payload, to=tuple(to)), mail_roles.KIND_ROLES[ops_alerts.KIND])
    client = ctx.resources.get("ses") or ses_mailer.ses_client(cfg.region)
    try:
        message_id = await ses_mailer.send(client, message, sender=cfg.sender,
                                           configuration_set=cfg.configuration_set)
    except ses_mailer.MailError as e:
        logger.warning("ops_alert_email_ses_error", job_id=ctx.job_id, code=e.code, permanent=e.permanent)
        if e.permanent:
            raise NonRetryable(str(e)) from e
        raise
    logger.info("ops_alert_email_sent", job_id=ctx.job_id, template=template, message_id=message_id,
                recipients=len(to), threshold=ctx.payload.get("threshold"), period=ctx.payload.get("period"))
    return {"status": "sent", "message_id": message_id, "to": list(to), "recipients_count": len(to),
            "subject": message.subject, "configuration_set": cfg.configuration_set, **notes}
