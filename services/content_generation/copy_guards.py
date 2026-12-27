"""AA-1428 slice 2 — the two copy guards of an A1 draft, for validate, the redraft route and the meta call. No
model, no database.

* ``source_wording``: the page names the text it was written from ("The source rates the day as moderate"). Fires
  FORBIDDEN_WORD: hard, held for review when a redraft does not clear it.
* ``meal_promise``: the page promises a meal the price leaves out ("plus lunch"). Recorded in ``quality_shadow`` as
  INCLUSION_CONTRADICTED (the code and the class the taxonomy has for it, mode shadow). AA-1468: in redraft mode a
  promise still on the FINAL page after the one redraft holds the version (graph.meal_promise_hold).

Either one sends the first draft back to the writer once, with the sentences quoted (``s1_train.route_after_judge``).
That is the seeded default of their settings (``services/quality/copy_guard_modes.py``). Set to ``shadow``, a guard only
records what it finds in ``quality_shadow``: no redraft, no hold. Set to ``off``, it does not run.
Never on a tenant (T2) rewrite: its text follows the Master's, and the Masters written before this still hold both."""
from __future__ import annotations

from typing import Optional

from services.quality import copy_guard_modes as modes
from services.quality import meal_promise, source_wording

FORBIDDEN_WORD = "FORBIDDEN_WORD"
INCLUSION_CONTRADICTED = "INCLUSION_CONTRADICTED"


def _wording_issue(hits: list[dict]) -> str:
    return ("The page names the text it was written from; state the fact itself or leave it out: "
            + " | ".join(f'{h["field"]}: "{h["sentence"]}"' for h in hits))


def _meal_issue(hits: list[dict]) -> str:
    return ("The page promises a meal that is not included; write it as a stop, e.g. \"lunch stop (not included)\": "
            + " | ".join(f'{h["field"]}: "{h["sentence"]}" (not included: {h["exclusion"]})' for h in hits))


def _recorded(code: str, class_id: str, detector: str, hits: list[dict]) -> dict:
    return {"code": code, "class_id": class_id, "detector": detector, "mode": "shadow",
            "detail": " | ".join(f'{h["field"]}: {h["sentence"]}' for h in hits)}


def check(state: dict, generated: dict) -> tuple[list[str], list[str], list[dict]]:
    """(issues, failure codes, quality_shadow findings) of the draft ``generated``."""
    if state.get("is_tenant_rewrite"):
        return [], [], []
    issues, fired, shadow = [], [], []
    wording_mode, meal_mode = modes.source_wording_mode(), modes.meal_promise_mode()
    wording = source_wording.find(generated) if wording_mode != modes.OFF else []
    if wording and wording_mode == modes.ENFORCE:
        issues.append(_wording_issue(wording))
        fired.append(FORBIDDEN_WORD)
    elif wording:
        shadow.append(_recorded(FORBIDDEN_WORD, "other.lexicon", "source_wording", wording))
    meals = meal_promise.promised_meals(state.get("tour"), generated) if meal_mode != modes.OFF else []
    if meals:
        if meal_mode == modes.REDRAFT:
            issues.append(_meal_issue(meals))
        shadow.append(_recorded(INCLUSION_CONTRADICTED, "fact.inclusion", "meal_promise", meals))
    return issues, fired, shadow


def _acting_hits(tour: Optional[dict], page: Optional[dict]) -> tuple[list[dict], list[dict]]:
    """(source wording, promised meals) of ``page``, each empty unless its mode acts on a draft."""
    return (source_wording.find(page) if modes.source_wording_mode() == modes.ENFORCE else [],
            meal_promise.promised_meals(tour, page) if modes.meal_promise_mode() == modes.REDRAFT else [])


def meal_promise_acts() -> bool:
    """AA-1468: the meal guard acts on a draft (redraft mode): a promise left on the final page is then held."""
    return modes.meal_promise_mode() == modes.REDRAFT


def promised_meals(tour: Optional[dict], page: Optional[dict]) -> list[dict]:
    """AA-1468: the meal promises of ``page`` (the pure rule, whatever the mode)."""
    return meal_promise.promised_meals(tour, page) if page else []


def names_source(state: dict) -> bool:
    """True when the draft in ``state`` names its source and that holds a tour."""
    return bool(not state.get("is_tenant_rewrite") and modes.source_wording_mode() == modes.ENFORCE
                and source_wording.find(state.get("generated")))


def wants_redraft(state: dict) -> bool:
    """True when the draft in ``state`` should go back to the writer for one of the two."""
    return not state.get("is_tenant_rewrite") and any(_acting_hits(state.get("tour"), state.get("generated")))


def meta_problems(tour: Optional[dict], meta: dict) -> list[str]:
    """The same two on the meta call's answer ({seo_title, seo_meta}), for its one retry."""
    wording, meals = _acting_hits(tour, meta)
    return ([_wording_issue(wording)] if wording else []) + ([_meal_issue(meals)] if meals else [])
