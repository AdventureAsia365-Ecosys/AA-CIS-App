"""services.acp_content_writing.pipeline_words — AA-1169 r4 (S300): the writer naming its own inputs or the writing
process in reader copy ("the source describes ...", "the seed's own", "the brief asks", "according to the itinerary",
"X is described as ...", "no other stops are listed").

Why. The S300 agent panel on the W5 T9 re-measure w5-t9-r3 counted contract text in 2 of 12 blogs, both the writer
naming its input ("the source", "the seed"), and softer attributions in 3 more ("the itinerary describes it as",
"is described as"). A text search found such phrases in 5 of 12 r3 outputs against 1 of 12 in r2: a side effect of the
t9_write v11 claim lines. The existing F13_leak source-notes words (hygiene.LEAK_RE) catch "the seed" and
"the itinerary says / names / calls" but not "the source describes", the brief, the angle, the keyword or the passive
attribution.

Where it counts.
- The T9 gate (``leak_result``, called by quality_gates.gate_leak): F13_leak, the contract-text class. A body finding
  blocks and goes to the one-sentence repair (route table: F13_leak repair_sentence, parse quoted); a finding only in
  the blog's title or meta description is a warning (prefix "title " / "meta ", owned by the SEO fields, as F12_scope).
  A sentence the older LEAK_RE words already quote is not quoted twice. Kill switch: the setting
  ``cis.t9.pipeline_words_check`` (CIS 513, bool, default on, a quality key); an unreadable value counts as on.
  The older F13_leak words have no shadow mode, so these are enforced directly (tech lead go, S300 r4).
- The eval instrument's deterministic pre-check (``qa_codes``, called by writing_memory.eval_checks.qa_artefacts for
  the t9_blog writer): ``pipeline:<label>`` QA traces, hard stop 3 of the R2 runner. It never reads the setting (the
  instrument stays fixed while an administrator flips the gate).

Precision. Every pattern needs the input noun in its pipeline role: "the source" with a saying verb or a possessive
(never "the source of the river", "a water source"), "the brief" as a noun (never "a brief stop", "the brief, steep
climb"), "the angle" with "brief" or a saying verb (never "the angle of the light"), "the itinerary" with "describes"
or "lists / names / gives ... as" (never "your itinerary includes", "our itinerary lists three nights as well as ..."),
and the bare passive "is / are / was / were described as" unless it gives a place's general standing ("described as
one of ...", "among ...", a superlative); "is often described as" and "has been described as" never match. Pure: no I/O
except the setting read in ``enabled``.

Replay ($0): scripts/aa1169/pipeline_words_replay.py. Guard: tests/unit/test_aa1169_pipeline_words.py.
"""
from __future__ import annotations

import re
from typing import Optional

import structlog

from services.quality import registry as qr
from services.quality import settings_keys

logger = structlog.get_logger()

KEY = settings_keys.T9_PIPELINE_WORDS_CHECK   # "cis.t9.pipeline_words_check" (CIS 513)
DEFAULT_ON = True                              # the CIS 513 seed default; served whenever the setting cannot be read
# The writers whose eval output the QA-trace pre-check reads for these words (the R2 runner, hard stop 3).
QA_WRITERS = frozenset({"t9_blog"})
# The sentence kinds the gate reads (the ones hygiene.find_issues reads LEAK_RE on).
BODY_KINDS = ("prose", "bullet", "faq_a", "faq_q")
QUOTE_MAX = 200

_DET = r"(?:the|this|that|our)\s+"
# verbs of saying or describing: the input noun as the speaker
_SAY = (r"(?:describes?|depicts?|characteri[sz]es?|calls?(?!\s+for\b)|lists?|says?|notes?|mentions?|states?"
        r"|records?|gives?|puts?|frames?|presents?|names?|labels?|suggests?|adds?|confirms?|refers?\s+to"
        r"|asks?(?:\s+for)?|wants?|specifies|requires?|is\s+silent|(?:does|do)\s+not\s+(?:say|state|mention|give)"
        r"|(?:doesn|don)['’]t\s+(?:say|state|mention|give))")
# 'the brief' as a noun is ambiguous with the adjective ('the brief calls of a gibbon', 'the brief notes of a flute'),
# so it gets the unambiguous verbs only
_BRIEF_SAY = r"(?:says|asks(?:\s+for)?|wants|describes|requires|specifies|suggests|mentions|states|calls\s+for)"
_AS_NOT_COMPARE = r"as\b(?!\s+(?:well|much|many|long|soon|far|such|follows|if|though)\b)"
_INPUT_NOUNS = (r"(?:sources?|(?:content\s+)?seed|(?:angle\s+)?brief|angle|(?:seo\s+|search\s+)?keyword|notes|facts"
                r"|fact\s+list|trip\s+facts|itinerary|input)")

PATTERNS: tuple[tuple[str, re.Pattern], ...] = tuple((label, re.compile(rx, re.I)) for label, rx in (
    # 'the source describes the bay as calm', "the source's wording" — never 'the source of the river'
    ("source", rf"\b{_DET}sources?(?:['’]s?(?=\s)|\s+(?:text|notes?|lines?|data|itinerary|facts?)\b|\s+{_SAY}\b)"),
    # "the seed's own", 'the seed lists' (the older LEAK_RE has the bare 'the seed' for the gate)
    ("seed", rf"\b{_DET}(?:content\s+)?seed(?:['’]s\b|\s+(?:text|lines?|facts?|notes?|material)\b|\s+{_SAY}\b)"),
    # 'the brief asks', "the brief's order", 'as the brief.' — never 'a brief stop', 'the brief, steep climb'
    ("brief", rf"\bangle\s+brief\b|\b{_DET}(?:content\s+|writing\s+|editorial\s+)?brief"
              rf"(?:['’]s\b|\s+{_BRIEF_SAY}\b|(?=\s*(?:[.;:!?)]|$)))"),
    # 'the chosen angle', 'the angle asks for' — never 'the angle of the evening light'
    ("angle", rf"\b{_DET}(?:chosen|selected|assigned)\s+angle\b"
              rf"|\b{_DET}angle\s+(?:says|asks(?:\s+for)?|wants|calls\s+for|requires|suggests|describes)\b"),
    # the SEO keyword is never reader copy
    ("keyword", r"\b(?:seo\s+|search\s+|focus\s+|target\s+)?key\s?words?\b"),
    # 'the itinerary describes it as', 'the itinerary lists the island as' — never 'your itinerary includes'
    ("itinerary", rf"\b{_DET}itinerary(?:['’]s\s+(?:wording|words|description|text|own)\b"
                  rf"|\s+(?:describes|depicts|characteri[sz]es|refers\s+to|says|notes|mentions|states|records"
                  rf"|calls(?!\s+for\b))\b"
                  rf"|\s+(?:lists|names|labels|gives|presents|marks|shows|treats|frames)\s+"
                  rf"(?:(?!as\b)[^\s.;:!?]+\s+){{1,8}}?"
                  rf"{_AS_NOT_COMPARE})"),
    # 'according to the itinerary', 'as noted in the facts', 'described in the source as'
    ("according_to", rf"\b(?:according\s+to|per|as\s+(?:stated|noted|described|listed|given|set\s+out|shown"
                     rf"|mentioned)\s+in|described\s+in)\s+{_DET}{_INPUT_NOUNS}\b"),
    # 'the trip facts say', 'the facts list'
    ("facts", r"\bthe\s+trip\s+facts\b|\bthe\s+facts?\s+(?:list|block|lines?|entry|entries)\b"),
    # the bare passive attribution — never 'is often described as', 'has been described as', 'described as one of'
    ("described_as", r"\b(?:is|are|was|were)\s+described\s+as\b"
                     r"(?!\s+(?:one\s+of|among|the\s+(?:most|least)\b|the\s+\w+est\b))"),
    # 'no other stops are listed', 'the time is not specified' — the input's silence told to the reader
    ("not_listed", r"\b(?:no\s+(?:other\s+|further\s+|more\s+|additional\s+)?\w+(?:\s+\w+)?\s+(?:is|are|was|were)"
                   r"|nothing\s+(?:else\s+|more\s+)?(?:is|was)|(?:is|are|was|were)\s+not|isn['’]t|aren['’]t)"
                   r"\s+(?:listed|named|mentioned|stated|specified)\b(?!\s+(?:on|at|by|among|as|to)\b)"),
    # the writing process itself
    ("process", r"\bthe\s+writing\s+(?:process|prompt|task)\b|\bthe\s+prompt\s+(?:says|asks|describes|lists|gives"
                r"|wants)\b|\bthis\s+draft\b"),
))
LABELS = tuple(label for label, _ in PATTERNS)


def hits(text: Optional[str]) -> list[tuple[str, str]]:
    """Every (label, matched words) in `text`, in pattern order then text order."""
    out: list[tuple[str, str]] = []
    for label, rx in PATTERNS:
        out += [(label, m.group(0)) for m in rx.finditer(text or "")]
    return out


def qa_codes(text: Optional[str]) -> list[str]:
    """The QA-trace codes of `text` (sorted, unique): ``pipeline:<label>``. The eval pre-check; no setting read."""
    return sorted({f"pipeline:{label}" for label, _ in hits(text)})


def enabled(pinned: Optional[bool] = None) -> bool:
    """Whether the gate reads these words: ``pinned`` when the caller pins it (a test, a $0 replay), else the setting
    in force; on any read problem the seed default (on)."""
    if pinned is not None:
        return bool(pinned)
    try:
        from shared import settings
        value = settings.get(KEY)
        return DEFAULT_ON if value is None else bool(value)
    except Exception as exc:  # a read problem never breaks a gate
        logger.warning("pipeline_words_setting_unreadable", error=str(exc)[:200])
        return DEFAULT_ON


def _finding(where: str, words: str, sentence: str) -> str:
    prefix = "" if where == "body" else f"{where} "
    return (f"{prefix}names the writer's own input or the writing process ('{words}'), not a fact for the reader: "
            f"'{sentence[:QUOTE_MAX]}'")


def findings(content_text: Optional[str], seo_title: Optional[str] = None,
             meta_description: Optional[str] = None) -> list[str]:
    """The gate violations: one per body sentence (the first match), then the title, then the meta description. A
    body sentence the older F13_leak words (hygiene.LEAK_RE) already match is left to them (one finding a sentence).
    Each quotes its sentence as "<problem>: '<sentence>'" (the shape sentence_repair.plan parses)."""
    from services.acp_content_writing.hygiene import LEAK_RE, sentence_spans
    out: list[str] = []
    for s in sentence_spans(content_text or ""):
        if s["kind"] not in BODY_KINDS or LEAK_RE.search(s["clean"]):
            continue
        found = hits(s["clean"])
        if found:
            out.append(_finding("body", found[0][1], s["clean"]))
    for where, value in (("title", seo_title), ("meta", meta_description)):
        clean = " ".join((value or "").split())
        found = hits(clean)
        if found:
            out.append(_finding(where, found[0][1], clean))
    return out


def leak_result(leaks: list[str], content_text: Optional[str], seo_title: Optional[str] = None,
                meta_description: Optional[str] = None, *, on: Optional[bool] = None) -> dict:
    """The F13_leak gate result: the older leak violations (`leaks`, hygiene.find_issues) plus these findings while
    the switch is on. Blocking unless every violation is a title / meta finding (then a warning the SEO fields own);
    repairable (one-sentence repair)."""
    vs = list(leaks) + (findings(content_text, seo_title, meta_description) if enabled(on) else [])
    body = [v for v in vs if not v.startswith(("title ", "meta "))]
    if vs and not body:
        logger.info("t9_pipeline_words_seo_only", n=len(vs))
    return {"gate": qr.F13_LEAK, "passed": not vs, "violations": vs, "repairable": True,
            "blocking": bool(body) or not vs}


__all__ = ["BODY_KINDS", "DEFAULT_ON", "KEY", "LABELS", "PATTERNS", "QA_WRITERS", "enabled", "findings", "hits",
           "leak_result", "qa_codes"]
