"""AA-1377 (S305; tech lead approved option A of the S304 Review Queue decision, "no two-person approval") — the one
gate a human-edited tour version passes before it goes to Master Content.

Before: a human-edited version needed ``revalidate_passed = TRUE`` (AA-234: the AI judge, the brand audit and Jev ran
again and the score cleared the floor), checked in three places with three copies of the rule (the Review Queue approve,
the promote of a version, the publish of a draft). Now one function, :func:`cleared`, answers for all three:

* a version nobody edited is not this gate's business (True; the approve keeps its own checks for an AI version);
* a passing re-validation still clears it (the AI path, unchanged);
* while ``cis.content.human_attest_publish`` is on (CIS 523, :func:`attest_on`), a person's attestation clears it: the
  version carries ``metadata.human_attest`` {by, at, text_sha, confirmed, review_id, base_version_num} written by the
  human-attest publish after the structural checks (services/quality/review_days.publish_check) passed, and its
  ``text_sha`` still equals the hash of the version's text (an edit after the attestation needs a new one).

``revalidate_passed`` is never written TRUE by an attestation: the versions page reads it as "the AI checks passed".

The switch is read in the caller's transaction (fail closed = off: the stricter, re-validation gate), and so is the
list of findings a tick may clear (``cis.content.human_attest_confirm_codes``, :func:`confirmable`; fail closed = an
empty list: every such finding blocks). No LLM, no I/O besides those reads.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Optional

import structlog

from services.quality.human_attest_settings import CONFIRMABLE, HUMAN_ATTEST_CONFIRM_CODES, HUMAN_ATTEST_PUBLISH

logger = structlog.get_logger()

METADATA_KEY = "human_attest"
# The text fields the hash covers (tour_draft.DRAFT_FIELDS: every field a person may edit and the publish copies).
HASHED_FIELDS = ("aa_name", "aa_subtitle", "aa_summary", "aa_description", "aa_highlights", "aa_itineraries",
                 "mobile_card_text", "seo_title", "seo_meta", "seo_keywords_used", "og_tags")

_SWITCH_SQL = """
    SELECT value::text AS value_text FROM shared.setting_value
     WHERE key = $1 AND tenant_id IS NULL AND status = 'approved' AND effective_from <= now()
     ORDER BY effective_from DESC, version DESC LIMIT 1
"""


def _get(row: Any, key: str) -> Any:
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


def _norm(value: Any) -> Any:
    """A stored value in one shape whatever the driver returned (JSONB columns arrive as text)."""
    if isinstance(value, str):
        s = value.strip()
        if s[:1] in ("[", "{"):
            try:
                return json.loads(s)
            except ValueError:
                return value
    return value


def text_sha(fields: Mapping[str, Any]) -> str:
    """sha256 of the version's text fields (canonical JSON), the stamp a stale attestation is caught by."""
    canon = {f: _norm(_get(fields, f)) for f in HASHED_FIELDS}
    raw = json.dumps(canon, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def stamp(*, actor: str, fields: Mapping[str, Any], confirmed: Iterable[str], review_id: Optional[str],
          base_version_num: Optional[int]) -> dict:
    return {"by": actor, "at": datetime.now(timezone.utc).isoformat(), "text_sha": text_sha(fields),
            "confirmed": sorted(set(confirmed or ())), "review_id": review_id, "base_version_num": base_version_num}


def stamp_of(metadata: Any) -> Optional[dict]:
    meta = _norm(metadata)
    value = meta.get(METADATA_KEY) if isinstance(meta, dict) else None
    return value if isinstance(value, dict) else None


def valid_stamp(row: Any) -> bool:
    """The row's attestation covers its current text."""
    s = stamp_of(_get(row, "metadata"))
    return bool(s) and s.get("text_sha") == text_sha(row)


def cleared(row: Any, *, attest_on: bool) -> bool:
    """May this version go live as far as the human-edit rule goes? ``row`` carries human_edited, revalidate_passed,
    metadata and the text fields."""
    if not _get(row, "human_edited"):
        return True
    if _get(row, "revalidate_passed") is True:
        return True
    return bool(attest_on) and valid_stamp(row)


async def cleared_in(conn: Any, row: Any) -> bool:
    """:func:`cleared` with the switch read in ``conn`` only when it decides (a human-edited version without a passing
    re-validation)."""
    if not _get(row, "human_edited") or _get(row, "revalidate_passed") is True:
        return True
    return cleared(row, attest_on=await attest_on(conn))


async def claim_args(conn: Any, row: Any) -> tuple[bool, Any]:
    """(attested, edited_at) for the Review Queue approve (api/routers/v1_pipeline.approve_review): ``attested`` = a
    human-edited version without a passing re-validation is cleared by its attestation; its claim UPDATE re-checks it
    in the WHERE only while ``edited_at`` is the one read here (an edit in between voids it)."""
    if row is None or not _get(row, "human_edited") or _get(row, "revalidate_passed") is True:
        return False, None
    ok = await cleared_in(conn, row)
    return ok, (_get(row, "edited_at") if ok else None)


_UNREAD = object()


def _default(key: str) -> Any:
    try:
        from shared import settings
        return settings.definition(key).default_value
    except Exception:  # noqa: BLE001 — no definition compiled in (CIS 523 not built): the caller's stricter path
        return None


async def _read(conn: Any, key: str) -> Any:
    """The approved platform value of ``key`` read in the caller's transaction (JSON-decoded), the definition's
    default when no value was ever approved, :data:`_UNREAD` on a read error or a value that is not JSON."""
    try:
        async with conn.transaction():       # a savepoint: a failed read leaves the caller's transaction usable
            row = await conn.fetchrow(_SWITCH_SQL, key)
    except Exception as exc:  # noqa: BLE001 — the caller fails closed
        if type(exc).__name__ == "UndefinedTableError":
            return _default(key)
        logger.warning("human_attest_setting_read_failed", key=key, error=repr(exc)[:200])
        return _UNREAD
    if row is None:
        return _default(key)
    try:
        return json.loads(row["value_text"])
    except (TypeError, ValueError):
        return _UNREAD


async def attest_on(conn: Any) -> bool:
    """Is the human-attest publish open, read in the caller's transaction. Fails closed (False) on a read error or a
    value that is not a boolean; the definition's default when no value was ever approved."""
    return await _read(conn, HUMAN_ATTEST_PUBLISH) is True


async def confirmable(conn: Any) -> tuple[str, ...]:
    """The findings a tick may clear at publish (lowercase codes, services/quality/review_days), read in the caller's
    transaction. Fails closed (an empty tuple: every such finding blocks) on a read error or a value that is not a
    list; values outside the setting's allowed list are dropped."""
    value = await _read(conn, HUMAN_ATTEST_CONFIRM_CODES)
    if not isinstance(value, list):
        return ()
    return tuple(c for c in CONFIRMABLE if c in value)
