"""AA-1428 slice 2 — the two copy guards of an A1 draft, for validate, the redraft route and the meta call. Pure, $0.

* ``source_wording``: the page names the text it was written from ("The source rates the day as moderate"). Fires
  FORBIDDEN_WORD: hard, held for review when a redraft does not clear it.
* ``meal_promise``: the page promises a meal the price leaves out ("plus lunch"). Recorded in ``quality_shadow`` as
  INCLUSION_CONTRADICTED (the code and the class the taxonomy has for it, mode shadow); never a hold.

Either one sends the first draft back to the writer once, with the sentences quoted (``s1_train.route_after_judge``).
Never on a tenant (T2) rewrite: its text follows the Master's, and the Masters written before this still hold both."""
from __future__ import annotations

from typing import Optional

from services.quality import meal_promise, source_wording

FORBIDDEN_WORD = "FORBIDDEN_WORD"
INCLUSION_CONTRADICTED = "INCLUSION_CONTRADICTED"


def _wording_issue(hits: list[dict]) -> str:
    return ("The page names the text it was written from; state the fact itself or leave it out: "
            + " | ".join(f'{h["field"]}: "{h["sentence"]}"' for h in hits))


def _meal_issue(hits: list[dict]) -> str:
    return ("The page promises a meal that is not included; write it as a stop, e.g. \"lunch stop (not included)\": "
            + " | ".join(f'{h["field"]}: "{h["sentence"]}" (not included: {h["exclusion"]})' for h in hits))


def check(state: dict, generated: dict) -> tuple[list[str], list[str], list[dict]]:
    """(issues, failure codes, quality_shadow findings) of the draft ``generated``."""
    if state.get("is_tenant_rewrite"):
        return [], [], []
    issues, fired, shadow = [], [], []
    wording = source_wording.find(generated)
    if wording:
        issues.append(_wording_issue(wording))
        fired.append(FORBIDDEN_WORD)
    meals = meal_promise.promised_meals(state.get("tour"), generated)
    if meals:
        issues.append(_meal_issue(meals))
        shadow.append({"code": INCLUSION_CONTRADICTED, "class_id": "fact.inclusion", "detector": "meal_promise",
                       "mode": "shadow", "detail": " | ".join(f'{m["field"]}: {m["sentence"]}' for m in meals)})
    return issues, fired, shadow


def names_source(state: dict) -> bool:
    return bool(not state.get("is_tenant_rewrite") and source_wording.find(state.get("generated")))


def wants_redraft(state: dict) -> bool:
    """True when the draft in ``state`` should go back to the writer for one of the two."""
    return names_source(state) or bool(not state.get("is_tenant_rewrite") and meal_promise.promised_meals(
        state.get("tour"), state.get("generated")))


def meta_problems(tour: Optional[dict], meta: dict) -> list[str]:
    """The same two on the meta call's answer ({seo_title, seo_meta}), for its one retry."""
    wording, meals = source_wording.find(meta), meal_promise.promised_meals(tour, meta)
    return ([_wording_issue(wording)] if wording else []) + ([_meal_issue(meals)] if meals else [])
