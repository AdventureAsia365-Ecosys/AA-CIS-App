"""AA-1468 (S320, decision D6 b) — a day-oracle code enforces only on the tech lead's labelled precision.

A code of services/quality/day_oracle.py in ``enforce`` mode is an A1 hard-block code: it triggers the paid
haiku -> sonnet rewrite (AA-736), so a code that fires on good tours costs money and holds good tours. Before a code
acts, the tech lead labels samples of its hits (the samples of scripts/aa925/day_oracle_report.py), and the code may
enforce only when

    tech-lead labels >= setting cis.quality.day_oracle_enforce_min_labels   (default 30)
    right / labelled >= setting cis.quality.day_oracle_enforce_precision_floor  (default 0.70)

Labels an agent wrote ahead of the tech lead (``by: agent``) are shown as "not counted for TL-10" and never count.

The committed record of each code's labelled precision is :data:`RECORD_PATH` (counts only: the labelled samples,
which name tours, stay in the private root audit folder it cites). :func:`enforce_filter` is applied by
``day_oracle.enforced_codes()``: a code set to ``enforce`` without a passing record stays in shadow, and the unit test
tests/unit/test_aa1468_day_oracle_gate.py refuses such a change at CI.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Iterable, Optional

from services.quality import publish_gate_settings

RECORD_PATH = Path(__file__).with_name("day_oracle_precision.json")
TECH_LEAD, AGENT = "tech_lead", "agent"
NOT_COUNTED = "not counted for TL-10"


def records() -> dict[str, dict]:
    """{code: {tl_right, tl_labelled, agent_prelabels, labelled_on, evidence}} of the committed record file."""
    try:
        data = json.loads(RECORD_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    codes = data.get("codes") if isinstance(data, dict) else None
    return codes if isinstance(codes, dict) else {}


def wilson_lower(k: int, n: int, z: float = 1.96) -> Optional[float]:
    """Wilson score interval lower bound for k right in n (reported next to the precision, D5)."""
    if n <= 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return round((centre - margin) / denom, 4)


def count_labels(labels: Iterable[dict]) -> dict[str, dict[str, int]]:
    """Per code: tech-lead right / labelled and the agent pre-labels (never counted). A label is
    ``{code, correct: true|false|null, by: tech_lead|agent}``; an unlabelled sample (correct null) counts nowhere."""
    out: dict[str, dict[str, int]] = {}
    for lab in labels:
        code = str(lab.get("code") or "")
        if not code or lab.get("correct") is None:
            continue
        c = out.setdefault(code, {"tl_right": 0, "tl_labelled": 0, "agent_prelabels": 0})
        if lab.get("by") == TECH_LEAD:
            c["tl_labelled"] += 1
            c["tl_right"] += 1 if lab.get("correct") is True else 0
        else:
            c["agent_prelabels"] += 1
    return out


def verdict(code: str, record: Optional[dict] = None, *, floor: Optional[float] = None,
            min_labels: Optional[int] = None) -> dict[str, Any]:
    """Whether ``code`` may enforce, with the numbers it rests on (settings read at call time unless given)."""
    rec = record if record is not None else records().get(code) or {}
    floor = publish_gate_settings.precision_floor() if floor is None else float(floor)
    min_labels = publish_gate_settings.min_labels() if min_labels is None else int(min_labels)
    n = int(rec.get("tl_labelled") or 0)
    k = int(rec.get("tl_right") or 0)
    precision = round(k / n, 4) if n else None
    if n < min_labels:
        reason = f"{n} tech-lead labels, {min_labels} needed"
    elif precision is None or precision < floor:
        reason = f"precision {precision} below {floor:g}"
    else:
        reason = "ok"
    return {"code": code, "tl_right": k, "tl_labelled": n, "precision": precision,
            "wilson_lower_95": wilson_lower(k, n), "agent_prelabels": int(rec.get("agent_prelabels") or 0),
            "agent_prelabels_note": NOT_COUNTED, "floor": floor, "min_labels": min_labels,
            "may_enforce": reason == "ok", "reason": reason, "evidence": rec.get("evidence")}


def may_enforce(code: str) -> bool:
    return verdict(code)["may_enforce"]


def enforce_filter(codes: Iterable[str]) -> frozenset[str]:
    """The codes of ``codes`` whose labelled precision passes (the others stay in shadow)."""
    return frozenset(c for c in codes if may_enforce(c))


def expected_rewrites(hits: int, rows: int, wave_size: int) -> float:
    """Rewrites per wave of ``wave_size`` tours from a code's hit rate on ``rows`` stored tours."""
    return round(hits / rows * wave_size, 2) if rows > 0 else 0.0


__all__ = ["AGENT", "NOT_COUNTED", "RECORD_PATH", "TECH_LEAD", "count_labels", "enforce_filter", "expected_rewrites",
           "may_enforce", "records", "verdict", "wilson_lower"]
