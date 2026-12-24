"""AA-1352: the PII fence of the gateway's judge and filter calls, and the settings of the free-text scrub.

Why. A judge or filter call (a T2 judge, a FAQ filter, a brand audit ...) re-reads tenant content to score or sort it.
Once real agency content arrives, a traveller's passport number in a booking note must not reach a model through a
judge just because the scrub's patterns missed its spelling. The fence is a second, stricter look at the prompt after
the scrub (:mod:`shared.llm_client.free_text_scrub`), for the roles that only read content.

When it applies: the call's ledger role is one of ``cis.llm.pii_fence_roles`` (default judge, validate, guard) AND the
call carries tenant content: a free-text stage (``free_text_scrub.is_free_text_stage``: its registry row, or a ``t<n>_``
stage) or a call bound to a customer tenant (``call_log.current_tenant_id``: the job's tenant; the platform tenant binds
none). Such a call is scrubbed first even when its stage row is not marked free text.

What it looks for (:func:`traps`): every detector of the scrub whatever ``cis.llm.pii_scrub_types`` switched off, the
e-mail / ``+`` phone self-check, and a loose trap: an id or passport cue followed RIGHT AFTER (only filler between:
``no.``, ``number``, ``#``, ``:``, ``is``, ``on file``, a short parenthesis such as ``(old one)``) by a token with at
least five digits ("passport no. 12-34-567 89"), a spelling no detector takes. An amount or a measure ("Bring your
passport and 1.500.000 VND", "passport: 25 USD") and a date are never a loose trap, and a cue followed by other words
("passport check at 0800", "passport copy, 2 photos") is not either.

What it does with a trap, per stage (``cis.llm.pii_fence_stage_modes``, else ``cis.llm.pii_fence_mode``):

- ``refuse`` (default): the call is refused before any provider attempt (:class:`PiiFenceRefused`, a
  ``FreeTextScrubFailed``): one 0 USD ledger row (status ``refused``, error_class ``other``) whose
  ``quality_signal.pii_scrub.fence`` names the trap labels and counts, never a value;
- ``redact``: the trap spans become labels (``[passport]``, ``[redacted]`` for a loose trap) and the call goes on; the
  receipt counts them;
- ``off``: no fence for the stage (the scrub still runs on a free-text stage).

Settings (Platform › Settings › CIS › AI; every read goes through ``shared.settings``, never raises): an unreadable or
unseeded value reads as the safe default (every scrub type on, the default roles, ``refuse``). No stage is named in
code: the per-stage modes are a JSON object an administrator edits.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable, Optional

import structlog

from . import pii_extended, pii_patterns

logger = structlog.get_logger()

SCRUB_TYPES = "cis.llm.pii_scrub_types"
FENCE_ROLES = "cis.llm.pii_fence_roles"
FENCE_MODE = "cis.llm.pii_fence_mode"
FENCE_STAGE_MODES = "cis.llm.pii_fence_stage_modes"
ALL = (SCRUB_TYPES, FENCE_ROLES, FENCE_MODE, FENCE_STAGE_MODES)

# The scrub types an administrator may switch off: only the heuristic AA-1352 detectors, whose false hits on tour
# text are the reason for a switch. The floor stays on whatever the setting says (not listed, so not switchable):
# e-mail, phone and credentials (root ADR 0009 decision 10), and the CRM F3 kinds the AA-1113 scrub always redacted
# (cards, Vietnamese CCCD / national ids, passports, OTPs, signed links) with the AA-1352 passport and national id
# forms.
TYPE_KINDS = {
    "name": ("NAME",),
    "address": ("ADDRESS",),
}
SCRUB_TYPE_NAMES = tuple(TYPE_KINDS)
ROLES = ("writer", "judge", "validate", "embed", "decide", "data", "guard")
DEFAULT_ROLES = ("judge", "validate", "guard")

REFUSE = "refuse"
REDACT = "redact"
OFF = "off"
MODES = (REFUSE, REDACT, OFF)

LOOSE_LABEL = "[redacted]"
_LOOSE_CUE = re.compile(
    r"(?i:\b(?:passport|ho chieu|national id|id card|identity card|identity number|id number|id no|ssn"
    r"|social security|nric|aadhaar|aadhar|cccd|cmnd)|\b[Hh]ộ chiếu|\b[Cc]ăn cước)\b"
)
# Only filler between the cue and the number: "no.", "number", "#", ":", "is", "on file", "(old one)" ...
_LOOSE_FILLER = (r"(?:[ \t]*(?:\([^()\d\n]{1,20}\)|(?i:old|new|previous|expired|number|num|is|was|on file|on record)\b"
                 r"|(?i:no|nr)\b\.?|số\b|[#:=-]))*[ \t]*")
# A number with an optional short letter prefix, digits joined by single separators ("AB 12-345 67", "12.345.678").
_LOOSE = re.compile(_LOOSE_CUE.pattern + _LOOSE_FILLER + r"((?:[A-Za-z]{1,3}[ -]?)?\d(?:[ ./-]?\d)*)(?![A-Za-z0-9])")
# A date is not a number to hide here (an expiry or a trip date: the scrub leaves dates alone).
_DATE = re.compile(r"^\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4}$")
_LOOSE_MIN_DIGITS = 5   # technical-constant: fewer digits is a count or a day ("passport valid 6 months")


def _get(key: str) -> Any:
    """The value in force of ``key``, None when not seeded or unreadable. Never raises."""
    try:
        from shared import settings
        return settings.get(key)
    except KeyError:
        return None
    except Exception as e:  # noqa: BLE001 — a settings problem never breaks the call path
        logger.warning("llm_pii_setting_read_failed", key=key, error=str(e)[:200])
        return None


def scrub_types() -> frozenset[str]:
    """The switchable scrub types that are on (``cis.llm.pii_scrub_types``); every type when unreadable."""
    v = _get(SCRUB_TYPES)
    if not isinstance(v, list):
        return frozenset(SCRUB_TYPE_NAMES)
    return frozenset(t for t in v if t in TYPE_KINDS)


def kinds_of(types: Iterable[str]) -> frozenset[str]:
    """The detector kinds of the scrub types ``types`` (unknown names ignored)."""
    return frozenset(k for t in types for k in TYPE_KINDS.get(t, ()))


def fence_roles() -> frozenset[str]:
    v = _get(FENCE_ROLES)
    if not isinstance(v, list):
        return frozenset(DEFAULT_ROLES)
    return frozenset(r for r in v if r in ROLES)


def mode_for(stage: Optional[str]) -> str:
    """The fence mode of ``stage``: its entry in ``cis.llm.pii_fence_stage_modes``, else ``cis.llm.pii_fence_mode``,
    else ``refuse`` (an unknown value counts as missing)."""
    per_stage = _get(FENCE_STAGE_MODES)
    if isinstance(per_stage, dict) and stage and per_stage.get(stage) in MODES:
        return per_stage[stage]
    v = _get(FENCE_MODE)
    return v if v in MODES else REFUSE


def fence_mode(stage: Optional[str], role: Optional[str], tenant_content: bool) -> Optional[str]:
    """The mode of the fence for this call, or None when the fence does not apply (not a fenced role, no tenant
    content, or mode ``off``)."""
    if not tenant_content or role not in fence_roles():
        return None
    mode = mode_for(stage)
    return None if mode == OFF else mode


# ── the trap check ──────────────────────────────────────────────────────────────────────────────────────────────────

_EMAIL_LABEL = "[email]"
_PHONE_LABEL = "[phone]"
_F3_LABELS = {"LINK": "[link]", "SECRET": "[jwt]", "EMAIL": _EMAIL_LABEL, "CARD": "[card]",
              "NATIONAL_ID": "[national_id]", "PASSPORT": "[passport]", "PHONE": _PHONE_LABEL, "OTP": "[otp]"}


def _loose(text: str) -> list[tuple[int, int, str]]:
    out = []
    for m in _LOOSE.finditer(text):
        start, end = m.span(1)
        token = m.group(1)
        if (sum(c.isdigit() for c in token) >= _LOOSE_MIN_DIGITS and not _DATE.match(token)
                and not pii_extended.is_amount(text, start, end)):
            out.append((start, end, LOOSE_LABEL))
    return out


def traps(text: str) -> list[tuple[int, int, str]]:
    """``(start, end, label)`` of every trap left in ``text``, non-overlapping, sorted. Pure, no value logged."""
    if not text:
        return []
    found: list[tuple[int, int, str]] = []
    found += [(s.start, s.end, _F3_LABELS[s.kind]) for s in pii_patterns.find(text) if s.kind in _F3_LABELS]
    found += [(s.start, s.end, pii_extended.LABELS[s.kind]) for s in pii_extended.find(text)]
    found += _loose(text)
    chosen: list[tuple[int, int, str]] = []
    for span in sorted(found, key=lambda s: (s[0], -(s[1] - s[0]))):
        if not chosen or span[0] >= chosen[-1][1]:
            chosen.append(span)
    return chosen


def redact(text: str, counts: Counter) -> str:
    """``text`` with every trap replaced by its label; ``counts`` gains one per trap."""
    spans = traps(text)
    if not spans:
        return text
    out, pos = [], 0
    for start, end, label in spans:
        out.append(text[pos:start])
        out.append(label)
        counts[label] += 1
        pos = end
    out.append(text[pos:])
    return "".join(out)


__all__ = ["ALL", "DEFAULT_ROLES", "FENCE_MODE", "FENCE_ROLES", "FENCE_STAGE_MODES", "LOOSE_LABEL", "MODES", "OFF",
           "REDACT", "REFUSE", "ROLES", "SCRUB_TYPES", "SCRUB_TYPE_NAMES", "TYPE_KINDS", "fence_mode", "fence_roles",
           "kinds_of", "mode_for", "redact", "scrub_types", "traps"]
