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
- The T9 gate (``leak_result``, called by quality_gates.gate_leak): F13_leak, the contract-text class. A finding in a
  body sentence or a section heading blocks and goes to the one-sentence repair (route table: F13_leak
  repair_sentence, parse quoted; a heading finding starts with HEADING_FINDING and is repaired as a heading); a
  finding only in the blog's title or meta description is a warning (prefix "title " / "meta ", as F12_scope; the
  piece ships with it flagged, nothing re-runs the SEO fit for it). A sentence the older LEAK_RE words already quote
  is not quoted twice. Kill switch: the setting ``cis.t9.pipeline_words_check`` (CIS 513, bool, default on, a quality
  key); an unreadable value counts as on. The older F13_leak words have no shadow mode, so these are enforced
  directly (tech lead go, S300 r4).
- The eval instrument's deterministic pre-check (``qa_codes``, called by writing_memory.eval_checks.qa_artefacts for
  the t9_blog writer): ``pipeline:<label>`` QA traces, hard stop 3 of the R2 runner, read on the whole tag-stripped
  output (title and meta included: there a hit is a hard stop although the gate only warns). It never reads the
  setting (the instrument stays fixed while an administrator flips the gate). t9_social is not read: the v12 claim
  lines are blog-only.

Precision (S300 r4 review: 20 invented reader sentences stay quiet, the r3 false positive 'the old quarter is
described as well kept' among them). Every pattern needs the input noun in its pipeline role: "the source" with a
saying verb, "source material" + a saying verb or a writing-noun possessive ("the source's wording"; never "the source
of the river", "the source's meltwater", "the source gives the river its colour"), "the brief" as a noun (never "a
brief stop", "the brief, steep climb"), "the angle" with "brief" or a saying verb (never "the angle of the light"),
"the itinerary" with "describes" or "lists / names / gives ... as" (never "your / our itinerary", "gives you a free
afternoon as a buffer"), "according to / per" an input noun (never "the notes of a surveyor"), the passive "is
described as" only with a trip part as its subject ("the boat ride is described as short") or the writing's own
framing ("described here", "described in terms of", "as the route gives it"), and the input's silence in the present
tense only ("no other stops are listed", never "not mentioned in older maps", "was not stated in public"). Pure: no
I/O except the setting read in ``enabled``.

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
# The sentence kinds the gate reads: the body's sentences and its section headings (what the eval pre-check and the
# replay read too). A heading finding starts with HEADING_FINDING, so sentence_repair.plan repairs it as a heading.
BODY_KINDS = ("prose", "bullet", "faq_a", "faq_q", "heading")
HEADING_FINDING = "a section heading names the writer's own input or the writing process"
QUOTE_MAX = 200  # technical-constant: the quote cut of an F13_leak finding, as hygiene.find_issues [:200]

_DET = r"(?:the|this|that|our)\s+"
_DET_NOT_OURS = r"(?:the|this|that)\s+"   # 'our itinerary' / 'according to our ...' is the agency's own voice
# verbs of saying or describing: the input noun as the speaker
_SAY = (r"(?:describes?|depicts?|characteri[sz]es?|calls?(?!\s+for\b)|lists?|says?|notes?|mentions?|states?"
        r"|records?|gives?|puts?|frames?|presents?|names?|labels?|suggests?|adds?|confirms?|refers?\s+to"
        r"|asks?(?:\s+for)?|wants?|specifies|requires?|is\s+silent|(?:does|do)\s+not\s+(?:say|state|mention|give)"
        r"|(?:doesn|don)['’]t\s+(?:say|state|mention|give))")
# 'the source' is also a river's or a spring's: no physical verb ('gives the river its colour', 'adds minerals')
_SRC_SAY = (r"(?:describes?|depicts?|characteri[sz]es?|calls?(?!\s+for\b)|lists?|says?|notes?|mentions?|states?"
            r"|names?|labels?|frames?|presents?|refers?\s+to|puts\s+it|gives\s+no|suggests?|confirms?|records?"
            r"|asks?(?:\s+for)?|wants?|specifies|is\s+silent|(?:does|do)\s+not\s+(?:say|state|mention|give)"
            r"|(?:doesn|don)['’]t\s+(?:say|state|mention|give))")
# 'the brief' as a noun is ambiguous with the adjective ('the brief calls of a gibbon', 'the brief notes of a flute'),
# so it gets the unambiguous verbs only
_BRIEF_SAY = r"(?:says|asks(?:\s+for)?|wants|describes|requires|specifies|suggests|mentions|states|calls\s+for)"
_AS_NOT_COMPARE = r"as\b(?!\s+(?:well|much|many|long|soon|far|such|follows|if|though)\b)"
_INPUT_NOUNS = (r"(?:(?:trip\s+|tour\s+)?notes|sources?|(?:content\s+)?seed|(?:angle\s+)?brief|angle"
                r"|(?:seo\s+|search\s+)?keyword|facts|fact\s+list|trip\s+facts|itinerary|input|description)")
# the trip's own parts: a passive 'X is described as' attributes an input only when X is one of them ('the boat ride
# is described as short'); a place's standing ('the old quarter is described as well kept') is reader background
_TRIP_PART = (r"(?:tour|trip|day|stop|visit|walk|ride|hike|trek|drive|transfer|cruise|crossing|class|session|morning"
              r"|afternoon|evening|stay|lunch|dinner|breakfast|meal|activity|excursion|leg|programme|timing|swim"
              r"|climb|tasting|show|ceremony|briefing)s?")
# 'not mentioned in older maps' is history; 'not mentioned in the itinerary' is the input's silence
_NOT_INPUT_IN = r"in\s+(?!(?:the|this)\s+(?:itinerary|source|seed|brief|notes|facts|programme|description)\b)"

PATTERNS: tuple[tuple[str, re.Pattern], ...] = tuple((label, re.compile(rx, re.I)) for label, rx in (
    # 'the source describes the bay as calm', "the source's wording", 'the source material does not give' — never
    # 'the source of the river', "the source's meltwater", 'the source gives the river its colour'
    ("source", rf"\b{_DET}sources?(?:['’]s?\s+(?:own|wording|words|description|text|phrasing|lines?|list|facts?"
               rf"|notes?)\b|\s+(?:text|notes?|lines?|data|itinerary|facts?)\b|\s+material\s+{_SRC_SAY}\b"
               rf"|\s+{_SRC_SAY}\b)"),
    # "the seed's own", 'the seed lists' (the older LEAK_RE has the bare 'the seed' for the gate)
    ("seed", rf"\b{_DET}(?:content\s+)?seed(?:['’]s\b|\s+(?:text|lines?|facts?|notes?|material)\b|\s+{_SAY}\b)"),
    # 'the brief asks', "the brief's order", 'as the brief.' — never 'a brief stop', 'the brief, steep climb'
    ("brief", rf"\bangle\s+brief\b|\b{_DET}(?:content\s+|writing\s+|editorial\s+)?brief"
              rf"(?:['’]s\b|\s+{_BRIEF_SAY}\b|(?=\s*(?:[.;:!?)]|$)))"),
    # 'the chosen angle', 'the angle asks for' — never 'the angle of the evening light'
    ("angle", rf"\b{_DET}(?:chosen|selected|assigned)\s+angle\b"
              rf"|\b{_DET}angle\s+(?:says|asks(?:\s+for)?|wants|calls\s+for|requires|suggests|describes)\b"),
    # the SEO keyword is never reader copy — never 'the key word in this valley is patience'
    ("keyword", r"\b(?:(?:seo|search|focus|target)\s+)?keywords?\b"),
    # 'the itinerary describes it as', 'the itinerary lists the island as' — never 'your itinerary includes',
    # 'our itinerary lists the market as a morning stop', 'the itinerary gives you a free afternoon as a buffer'
    ("itinerary", rf"\b{_DET_NOT_OURS}itinerary(?:['’]s\s+(?:wording|words|description|text|own)\b"
                  rf"|\s+(?:describes|depicts|characteri[sz]es|refers\s+to|says|notes|mentions|states|records"
                  rf"|calls(?!\s+for\b))\b"
                  rf"|\s+(?:lists|names|labels|gives|presents|marks|shows|treats|frames)\s+"
                  rf"(?!(?:you|us|guests|travell?ers|families)\b)"
                  rf"(?:(?!as\b)[^\s.;:!?]+\s+){{1,8}}?"
                  rf"{_AS_NOT_COMPARE})"),
    # 'according to the itinerary', 'per the trip notes', 'as noted in the facts' — never 'according to the notes of
    # a surveyor', 'according to our itinerary'
    ("according_to", rf"\b(?:according\s+to|per|as\s+(?:stated|noted|described|listed|given|set\s+out|shown"
                     rf"|mentioned)\s+in|described\s+in)\s+{_DET_NOT_OURS}{_INPUT_NOUNS}\b"
                     rf"(?!\s+(?:of|by|from|left|kept|written)\b)"),
    # 'the trip facts say', 'the facts list'
    ("facts", r"\bthe\s+trip\s+facts\b|\bthe\s+facts?\s+(?:list|block|lines?|entry|entries)\b"),
    # a trip part's passive attribution ('the harbour visit is described as short') and the writing's own framing
    # ('is described here', 'is described in terms of', 'as the route gives it') — never a place's standing ('the old
    # quarter is described as well kept', 'described as one of ...'), 'is often described as', 'has been described as'
    ("described_as", rf"\b{_TRIP_PART}\s+(?:is|are|was|were)\s+described\s+as\b"
                     r"(?!\s+(?:one\s+of|among|the\s+(?:most|least)\b|the\s+\w+est\b))"
                     r"|\b(?:is|are|was|were)\s+described\s+(?:here\b|in\s+terms\s+of\b|through\b)"
                     r"|\bas\s+the\s+(?:route|itinerary|tour|trip|programme|source|seed)\s+(?:gives|has|puts|lists"
                     r"|describes)\s+(?:it|them)\b"),
    # 'no other stops are listed', 'the time is not specified', 'timings aren't detailed' — the input's silence told
    # to the reader, in the present tense — never 'not mentioned in older maps', 'his exile was not stated in public'
    ("not_listed", r"\b(?:no\s+(?:other\s+|further\s+|more\s+|additional\s+)?\w+(?:\s+\w+){0,2}\s+(?:is|are)"
                   r"|nothing\s+(?:else\s+|more\s+)?is|(?:is|are)\s+not|isn['’]t|aren['’]t)"
                   r"\s+(?:listed|named|mentioned|stated|specified|given|detailed)\b"
                   rf"(?!\s+(?:on|at|by|among|as|to|for\s+(?:its|their|his|her)|{_NOT_INPUT_IN}))"
                   r"|\b(?:is|are)\s+unspecified\b"),
    # the writing process itself — never 'this draft lager'
    ("process", r"\bthe\s+writing\s+(?:process|prompt|task)\b|\bthe\s+prompt\s+(?:says|asks|describes|lists|gives"
                r"|wants)\b|\bthis\s+draft\b(?!\s+(?:beer|lager|ale|cider|horse))|\bas\s+instructed\b"),
    # the input under another name: 'the tour programme describes', "the day's description calls", 'the facts provided
    # mention', 'the details given do not say'
    ("input", rf"\b(?:the|this)\s+(?:input|(?:day['’]s\s+|trip['’]s\s+|tour['’]s\s+)?description|tour\s+programme"
              rf"|facts\s+provided|material\s+(?:we\s+were|I\s+was)\s+given|details\s+given)\s+{_SRC_SAY}\b"),
))
LABELS = tuple(label for label, _ in PATTERNS)


def hits(text: Optional[str]) -> list[tuple[str, str]]:
    """Every (label, matched words) in `text`, in pattern order then text order."""
    out: list[tuple[str, str]] = []
    for label, rx in PATTERNS:
        out += [(label, m.group(0)) for m in rx.finditer(text or "")]
    return out


def qa_codes(text: Optional[str]) -> list[str]:
    """The QA-trace codes of `text` (sorted, unique): ``pipeline:<label>``. The eval pre-check; no setting read. Read
    on the tag-stripped text, as a reader sees it (a citation tag between 'the source' and its verb hides nothing)."""
    from services.acp_content_writing.hygiene import strip_tags
    return sorted({f"pipeline:{label}" for label, _ in hits(strip_tags(text or ""))})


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
    if where == "heading":
        return f"{HEADING_FINDING} ('{words}'), not a fact for the reader: '{sentence[:QUOTE_MAX]}'"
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
            out.append(_finding("heading" if s["kind"] == "heading" else "body", found[0][1], s["clean"]))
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
    from services.acp_content_writing.quality_gates import SEO_FINDING_PREFIXES
    vs = list(leaks) + (findings(content_text, seo_title, meta_description) if enabled(on) else [])
    body = [v for v in vs if not v.startswith(SEO_FINDING_PREFIXES)]
    if vs and not body:
        logger.info("t9_pipeline_words_seo_only", n=len(vs))
    return {"gate": qr.F13_LEAK, "passed": not vs, "violations": vs, "repairable": True,
            "blocking": bool(body) or not vs}


__all__ = ["BODY_KINDS", "DEFAULT_ON", "HEADING_FINDING", "KEY", "LABELS", "PATTERNS", "QA_WRITERS", "enabled",
           "findings", "hits", "leak_result", "qa_codes"]
