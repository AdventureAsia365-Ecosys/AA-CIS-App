"""AA-842 (S309 pilot, CIS 535) — the switches of the AI gateway's OpenTelemetry tracing, on Platform › Settings
(area "ai").

The gateway (``shared/llm_client/tracing.py``) opens one span per logical call and one child span per provider
attempt, metadata only (never prompt or reply text), and exports them to the X-Ray OTLP endpoint. Whether it does
so is policy, not code (tech lead S279: an administrator-edited setting, maker-checker and audited):

- ``tracing_enabled``: the master switch, off by default; off = no span is created and nothing is exported;
- ``tracing_stages``: the stages traced while the switch is on (the pilot: the S1 rewrite stages and ops assist).
  An entry ending in ``*`` is a prefix (``s1_*`` = every stage whose name starts with ``s1_``); empty = none;
- ``tracing_sample_pct``: the share of the allowed stages' logical calls that get a trace (0-100); the attempt spans
  of a sampled call are always kept, so a fallback chain is never cut in half.

``shared.settings.get`` serves the last snapshot (the compiled default before the first refresh), so a read never
blocks. A key the compiled defaults do not know yet (code deployed before CIS 535 is merged) and any read error mean
"off": tracing can only be turned on by the setting. The keys equal the CIS 535 seed
(tests/integration/test_aa842_migration_535.py and the settings-lint reader check,
tests/unit/test_s279_settings_lint.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import structlog

from shared import settings

logger = structlog.get_logger(__name__)

ENABLED = "cis.llm.tracing_enabled"
STAGES = "cis.llm.tracing_stages"
SAMPLE_PCT = "cis.llm.tracing_sample_pct"

KEYS = (ENABLED, STAGES, SAMPLE_PCT)


@dataclass(frozen=True)
class TracingPolicy:
    """The settings in force for one decision. ``enabled`` False = no span at all."""
    enabled: bool = False
    stages: tuple = ()
    sample_pct: float = 0.0

    def allows(self, stage: Optional[str]) -> bool:
        """True when ``stage`` is on the allow-list (exact name, or an entry ending in ``*`` as a prefix)."""
        if not self.enabled or not stage:
            return False
        for entry in self.stages:
            if entry.endswith("*"):
                prefix = entry[:-1]
                if prefix and stage.startswith(prefix):
                    return True
            elif entry == stage:
                return True
        return False


OFF = TracingPolicy()


def _read(key: str):
    # Keys passed as constants, never as literals: the code PR may deploy before the compiled defaults know them.
    return settings.get(key)


def policy() -> TracingPolicy:
    """The tracing settings in force now; ``OFF`` when the switch is off or any read fails. Never raises."""
    try:
        if _read(ENABLED) is not True:
            return OFF
        raw_stages = _read(STAGES)
        stages = tuple(s.strip() for s in (raw_stages or []) if isinstance(s, str) and s.strip())
        pct = float(_read(SAMPLE_PCT))
        pct = min(max(pct, 0.0), 100.0)          # the definition bounds it; a bad snapshot never samples beyond it
        return TracingPolicy(enabled=True, stages=stages, sample_pct=pct)
    except Exception as e:  # noqa: BLE001 — tracing is an observer: a settings problem turns it off, never a call
        logger.warning("llm_tracing_settings_read_failed", error=str(e)[:200])
        return OFF
