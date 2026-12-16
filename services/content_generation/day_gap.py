"""The source-vs-output day check of a tour page (moved from graph.py, AA-1428): does every day the supplier source
describes reach the written itinerary? One function for validate_node, the final day guard, the S1 final contract and
the reviewer's day checks, so they can never disagree on a lost day. ``source_day_texts`` is the per-day source the
grounding check judges a written day against."""
from __future__ import annotations

from typing import Optional

from services.quality.day_source_claim import denied_days

from .day_parse import source_days, written_day_word_counts
from .itinerary_utils import generated_day_word_counts
from .prompts import parse_source_day_word_counts


def source_day_texts(itineraries: str, duration: str = "") -> tuple[dict[int, str], bool]:
    """({day: source text}, used_fallback) of ``parse_source_day_word_counts`` with every block of a repeated day.

    AA-1428: the splitter keeps the LAST block of a repeated day while the writer v2 reads them all
    (``day_parse.source_days``), so grounding judged a correct sentence from another block unsupported. A day whose
    words differ between the two takes the writer's text; every other day keeps the splitter's exact string, which is
    hashed into the subject_key of the verdicts and reviewer labels already logged."""
    parsed = parse_source_day_word_counts(itineraries, duration)
    texts = dict(parsed["day_text"])
    if not parsed["used_fallback"]:
        for d in source_days(itineraries):
            full = " ".join(d.text.split())
            if d.day in texts and full.casefold() != " ".join(texts[d.day].split()).casefold():
                texts[d.day] = full
    return texts, parsed["used_fallback"]


def itinerary_day_gap(tour: dict, itinerary, *, any_form: bool = False) -> Optional[dict]:
    """AA-329a, the one source-vs-output day check (validate_node and final_day_guard): the source itinerary's
    "Day N" blocks (``parse_source_day_word_counts``, the splitter the writer v2 day plan and the day oracle read)
    against the written itinerary's canonical "Day N — Title" blocks. None when the source has no reliable day
    markers (the splitter fell back to an even split): nothing trustworthy to compare. Otherwise
    {"source_day_words", "generated_day_words", "missing": sorted source days absent from the output, "denied":
    [{"day", "quote"}] written days that say the source has no details while it describes them (AA-1428,
    ``day_source_claim.denied_days``)}.

    AA-1049 (S273 review): ``any_form=True`` (validate_node on a T2 tenant rewrite) reads the written side with
    ``day_parse.written_day_word_counts`` — the shared written-day reader of the T2 final contract and the T2 slot
    check — because T3 and the linear orchestrator validate the dash-fixed "Day N: Title" text, which the canonical
    reader read as no day (a phantom ITINERARY_DAY_COUNT_MISMATCH on every multi-day T2 candidate). S1 / A1 (where
    the code is hard on writer v2) and the final day guard stay on the canonical reader: it is S1's storage contract.
    With ``any_form`` the ``denied`` list is always empty: a tenant rewrite's source is the Master text, whose own "the
    source gives no details" (a day the supplier left empty) would read as the description of that day."""
    src_raw = (tour or {}).get('itineraries') or (tour or {}).get('itinerary') or ""
    parsed = parse_source_day_word_counts(src_raw, (tour or {}).get('duration'))
    if parsed["used_fallback"]:
        return None
    source_day_words = parsed["day_word_counts"]
    # AA-990 (S253): both sides count a ranged heading as every day it covers — the source's "Days 12-15:" marker
    # (day_word_counts keys a block by its first day) and the output's "Day 12-15 —" block
    # (generated_day_word_counts expands it). Before, the source range counted as day 12 only, so an output that
    # folded days 13-15 away was not missing anything. Only TRUSTED ranges count (``day_ranges``,
    # day_parse.trusted_day_ranges: a separator after the range end, cut at the next marker and the duration):
    # this is a hard block on writer v2, and "Day 3 - 5 temples of Hue" in a 3-day source is day 3, not days 3-5.
    marked_days = sorted({d for first, last in (parsed.get("day_ranges") or {}).items()
                          for d in range(first, last + 1)} | set(source_day_words))
    if any_form:
        generated_day_words = written_day_word_counts(itinerary)
        denied: list[dict] = []
    else:
        written = itinerary if isinstance(itinerary, str) else str(itinerary or "")
        generated_day_words = generated_day_word_counts(written)
        denied = denied_days(src_raw, written)
    missing = sorted(set(marked_days) - set(generated_day_words))
    return {"source_day_words": source_day_words, "source_days": marked_days,
            "generated_day_words": generated_day_words, "missing": missing, "denied": denied}


def day_gap_issue(gap: Optional[dict]) -> str:
    """What is wrong with the days of a page, for the writer's retry and the reviewer; "" when nothing is."""
    if gap is None:
        return ""
    out = []
    missing = gap["missing"]
    if missing:
        n_source = len(gap.get("source_days") or gap["source_day_words"])
        out.append(f"Itinerary missing {len(missing)} day(s) vs source "
                   f"({n_source} source days -> {len(gap['generated_day_words'])} output days): "
                   f"day {'/'.join(str(d) for d in missing)}")
    out += [denied_day_issue(d) for d in gap["denied"]]
    return "; ".join(out)


def denied_day_issue(denied: dict) -> str:
    return (f"Day {denied['day']} says the source has no details (\"{denied['quote']}\"), but the source describes "
            f"that day: write what it says")
