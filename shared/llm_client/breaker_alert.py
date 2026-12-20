"""AA-1018 — the alert when a connection circuit opens (admin bell + ops e-mail), moved out of ``breaker`` unchanged
(AA-1460: breaker.py stays within its code-health line budget). ``breaker`` re-exports every public name here and calls
``alert_connection_open`` from its default ``on_connection_open``."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING

import structlog

from .errors import ACCESS_DENIED, QUOTA_EXHAUSTED, redact_ids

if TYPE_CHECKING:
    from .breaker import Health

logger = structlog.get_logger()

CIRCUIT_ALERT_EVENT = "llm_circuit_open"
_PLATFORM_TENANT_ID = "00000000-0000-0000-0000-000000000001"
_RECENT_ALERT_SQL = ("SELECT 1 FROM shared.notifications WHERE event_type = $1 AND entity_id = $2 AND is_read = FALSE "
                     "AND created_at >= now() - interval '24 hours' LIMIT 1")
_INSERT_ALERT_SQL = ("INSERT INTO shared.notifications (tenant_id, actor_type, event_type, entity_type, entity_id, "
                     "payload, target_roles) VALUES ($1::uuid, 'system', $2, 'llm_connection', $3, $4::jsonb, "
                     "ARRAY['admin'])")
_CLASS_WORDS = {"credential": "its key cannot be read", QUOTA_EXHAUSTED: "the provider refuses for lack of credit",
                ACCESS_DENIED: "the account is refused on several models"}


def circuit_alert_details(h: "Health", models: list[str]) -> dict:
    """The bell payload / e-mail details of an opened connection circuit: keys, classes, times and the last provider
    answer with its ARNs and account IDs masked (``errors.redact_ids``: an IAM / STS refusal names both accounts and
    their roles; the alert goes to every recipient and stays in shared.notifications)."""
    from .breaker import ERROR_CHARS  # lazy: breaker imports this module

    words = _CLASS_WORDS.get(h.last_error_class or "", "account-wide refusals")
    until = h.circuit_open_until.isoformat() if h.circuit_open_until else None
    return {"connection_key": h.connection_key, "error_class": h.last_error_class, "models": list(models),
            "open_until": until, "opened_at": h.opened_at.isoformat() if h.opened_at else None,
            "last_error": redact_ids((h.last_error or "")[:ERROR_CHARS]) or None,
            "message": (f"LLM connection {h.connection_key} paused: {words} ({h.last_error_class}). Calls skip it "
                        f"until {until or 'the next probe'}; routes fall back where they can.")}


async def alert_connection_open(conn, h: "Health", models: list[str]) -> bool:
    """One admin bell for an opened connection circuit, at most one unread per connection per 24 h, and the ops
    e-mail when a bell row was written. True when a bell was written. ``conn`` is an asyncpg connection."""
    entity = f"llm_connection:{h.connection_key}"
    if await conn.fetchval(_RECENT_ALERT_SQL, CIRCUIT_ALERT_EVENT, entity):
        return False
    details = circuit_alert_details(h, models)
    await conn.execute(_INSERT_ALERT_SQL, _PLATFORM_TENANT_ID, CIRCUIT_ALERT_EVENT, entity, json.dumps(details))
    try:
        from shared import ops_alerts  # lazy: keeps the LLM client import-light

        await ops_alerts.enqueue_llm_circuit_email(conn, details=details)
    except Exception as e:  # noqa: BLE001 — the bell row stays
        logger.warning("llm_circuit_email_enqueue_failed", connection=h.connection_key, error=str(e)[:200])
    return True
