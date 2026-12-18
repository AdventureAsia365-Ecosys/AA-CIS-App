"""AA-1428 — a reviewer's answer about one doubtful sentence of a Review Queue tour: "Correct, keep it" or "Not in the
source", and the list of doubtful sentences with those answers (the source check of the review page).

Where an answer lives
---------------------
``shared.decision_log.outcome`` of the sentence's own rows (AA-845), no table of its own. The key is the source the
sentence was compared with plus the sentence, so an answer holds in later versions while both stay the same, and the
same sentence on another day is another key (each day is compared with its own source day).

"Kept" is not "in the source". The stored question is whether the source states every fact of the sentence, and these
rows calibrate the checker, so ``truth`` is None for a plain Keep, True for "It is in the source" and False for
"General knowledge". An approve never overwrites either (``grounding.record_approved_outcome``).

What a Keep may not do
----------------------
* Report success and store nothing: with no row to stamp there is no Keep button (``check.blocked`` = ``not_logged``),
  and an answer that updated 0 rows is an error (``not_stored``).
* Hide a sentence: a kept one stays in the list (``kept``), with who and when, in every later version.
* Outlive its meaning: a sentence that opens with "It" or "There" is asked again when the sentence before it changed.
* Speak for words nobody read: the checker stops at "St. Mary", so one sentence can be two pieces with a key each. The
  page sends every key of its card and one answer stamps them all or none; a piece that is still open keeps the sentence
  open, and a kept piece is asked again when the rest of its sentence changed (``whole``).
* Stand in for the elephant-riding confirmation: a sentence with riding anywhere in it has no answer here at all
  (``policy``), also when the riding is in the other piece.
* Silently replace another person's answer (``other_answer``, 409, until the caller sends ``replace``).

The AI writer does not read these answers: a new run may still cut or reword a kept sentence.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional
from uuid import UUID

from services.content_generation import grounding as gr
from services.quality import sentence_text

KEPT, UNSUPPORTED = "kept", "unsupported"
SOURCE_OF = {KEPT: gr.REVIEW_KEPT_SOURCE, UNSUPPORTED: gr.REVIEW_UNSUPPORTED_SOURCE}
KIND_OF = {v: k for k, v in SOURCE_OF.items()}
IN_SOURCE, BACKGROUND = "in_source", "background"
TRUTH_OF = {None: None, IN_SOURCE: True, BACKGROUND: False}

MARKED = "MARKED_UNSUPPORTED"
NUMBER, CLAIM, UNCERTAIN = "UNSUPPORTED_NUMBER", "UNSUPPORTED_CLAIM", "CLAIM_UNCERTAIN"
STRENGTH = (MARKED, NUMBER, CLAIM, UNCERTAIN)    # the strongest reason first: one card per sentence
MESSAGES = {
    MARKED: "A reviewer marked this sentence as not in the source",
    NUMBER: "The source check found this sentence unsupported by the source",
    CLAIM: "The source check found no support for this sentence",
    UNCERTAIN: "The source check was not sure the source supports this sentence",
}
AUDIT = {(KEPT, False): "review.sentence_kept", (KEPT, True): "review.sentence_keep_undone",
         (UNSUPPORTED, False): "review.sentence_marked_unsupported",
         (UNSUPPORTED, True): "review.sentence_unsupported_undone"}


class AnswerRefused(Exception):
    """An answer that was not stored: the HTTP status, a code for the page and the detail it shows."""

    def __init__(self, status: int, code: str, message: str, extra: Optional[dict] = None):
        super().__init__(status, code, message, extra)
        self.status, self.code = status, code
        self.detail = {"code": code, "message": message, **(extra or {})}


# ── the sentence before ─────────────────────────────────────────────────────────────────────────────────────────


def _hash(text: str) -> str:
    return hashlib.sha256(sentence_text.squash(text).encode("utf-8")).hexdigest()[:12]


def _pieces(value: Any, field: str) -> list[str]:
    """The pieces ``grounding.sentence_units`` cuts a field into, the short ones and the day titles included."""
    if field == "highlights":
        return []                        # each highlight stands alone
    lines = gr._as_text(value).splitlines() if field == "itineraries" else [gr._as_text(value)]
    return [s.strip() for ln in lines for s in gr._SENT_SPLIT_RE.split(ln) if s.strip()]


def previous_sentences(generated: Mapping[str, Any], units: list[dict]) -> list[str]:
    """The sentence in front of each unit ("" for a highlight and for the first sentence of a text)."""
    out, pieces, at, field = [], [], 0, None
    for u in units:
        if u["field"] != field:
            field, at = u["field"], 0
            pieces = _pieces(generated.get(field), field)
        where = next((i for i in range(at, len(pieces)) if pieces[i] == u["sentence"]), None)
        out.append(pieces[where - 1] if where else "")
        at = where + 1 if where is not None else at
    return out


# ── reading ─────────────────────────────────────────────────────────────────────────────────────────────────────


def kind_of(outcome: Optional[Mapping[str, Any]]) -> Optional[str]:
    """"kept" / "unsupported" for a reviewer's own answer, None for anything else (an approve labels too)."""
    return KIND_OF.get((outcome or {}).get("source"))


def answer_view(outcome: Optional[Mapping[str, Any]], names: Mapping[str, str]) -> Optional[dict]:
    kind = kind_of(outcome)
    if kind is None:
        return None
    by = outcome.get("by")
    return {"kind": kind, "basis": outcome.get("basis"), "by": by, "by_name": names.get(str(by)) if by else None,
            "at": outcome.get("at")}


def whole_sentences(generated: Mapping[str, Any], unit: Mapping[str, Any]) -> list[tuple[str, int, int]]:
    """(text, start, end) of the whole sentence around each place of a checked piece, in its field or its day. A longer
    sentence or highlight that only contains the same words is another one (``sentence_text.places``)."""
    value, sentence = generated.get(unit["field"]), unit["sentence"]
    text = gr._as_text(value)
    texts = [text]
    if unit["field"] == "highlights" and isinstance(value, list):
        items = [gr._as_text(v) for v in value]
        texts = [v for v in items if v.strip() == sentence] or items
    elif unit["field"] == "itineraries" and unit.get("day") is not None:
        from services.quality.review_days import split_days
        days = [d.body for d in split_days(text)[1] if d.first <= unit["day"] <= d.last]
        texts = [body for body in days if sentence in body] or texts
    found = [(t, *sentence_text.places(t, sentence)) for t in texts]
    own = any(alone for _t, _at, alone in found)
    return [(t, *sentence_text.whole(t, at, at + len(sentence))) for t, places, alone in found if alone or not own
            for at in places]


def _wholes(generated: Mapping[str, Any], unit: Mapping[str, Any]) -> list[str]:
    """The hashes of those whole sentences."""
    return list(dict.fromkeys(_hash(t[s:e]) for t, s, e in whole_sentences(generated, unit)))


def _asked_again(outcome: Optional[Mapping[str, Any]], unit: Mapping[str, Any], before: str,
                 generated: Mapping[str, Any]) -> bool:
    """Was this piece kept behind another sentence than today's, while its first word points back at it, or inside a
    sentence whose other words are not the ones that were read?"""
    if kind_of(outcome) != KEPT:
        return False
    told, read = outcome.get("before"), outcome.get("whole") or [_hash(unit["sentence"])]
    return bool((told and sentence_text.leans_back(unit["sentence"]) and _hash(before) not in told)
                or set(_wholes(generated, unit)) - set(read))


async def names_of(conn: Any, ids: Iterable[Any]) -> dict[str, str]:
    """{admin user id: the name a person reads}; ids that are not one are left out."""
    from services.quality.review_assignment import display_name
    good = set()
    for i in ids:
        try:
            good.add(str(UUID(str(i))))
        except ValueError:
            continue
    if not good:
        return {}
    rows = await conn.fetch("SELECT id::text AS id, username, email, display_name FROM shared.admin_users "
                            "WHERE id = ANY($1::uuid[])", sorted(good))
    return {r["id"]: display_name(dict(r)) for r in rows}


def _stored_codes(violations: list[dict], units: list[dict], zones: list[Optional[str]]) -> tuple[dict, list[dict]]:
    """({unit index: code}, the violations with no unit) of the version's stored violations.

    A stored violation has no key and no day. It goes to the unit with the same words: the named day first, then the
    ones the checker did not accept (the same line can be right on one day and wrong on another)."""
    codes: dict[int, str] = {}
    loose = []
    for v in violations:
        same = [i for i, u in enumerate(units) if i not in codes and u["field"] == v.get("field")
                and u["sentence"] == str(v["sentence"]).strip()]
        if not same:
            loose.append(v)
            continue
        day = v.get("day")
        pick = min(same, key=lambda i: (day is not None and units[i]["day"] != day, zones[i] == "accept", i))
        codes[pick] = v.get("code") or CLAIM
    return codes, loose


def _verdict_code(verdict: Optional[Mapping[str, Any]]) -> Optional[str]:
    zone, p = (verdict or {}).get("zone"), (verdict or {}).get("probability")
    if zone == "reject":
        return CLAIM
    return UNCERTAIN if zone == "grey" and p is not None and p < 0.5 else None


def ordered(codes: Iterable[Optional[str]]) -> list[str]:
    """The codes once each, the strongest reason first."""
    found = {c for c in codes if c}
    return [c for c in STRENGTH if c in found] + sorted(found - set(STRENGTH))


def _violations(stored_meta: Any) -> list[dict]:
    meta = gr.parse_outcome(stored_meta) or {}
    grounding = meta.get("grounding")
    rows = grounding.get("violations") if isinstance(grounding, dict) else None
    return [v for v in rows or [] if isinstance(v, dict) and str(v.get("sentence") or "").strip()]


def grounded(fields: Mapping[str, Any]) -> dict:
    """The checked fields of a version's columns, keyed as the checker reads them."""
    return gr.generated_from_row({f"aa_{f}": fields.get(f"aa_{f}") for f in gr.GROUNDED_FIELDS})


async def doubtful(conn: Any, source: Mapping[str, Any], fields: Mapping[str, Any], stored_meta: Any) -> list[dict]:
    """Every sentence of the CURRENT text the source check or a reviewer has something to say about, one entry per
    sentence, read from what is stored (no model call): the violations of the review's version, the newest verdict of
    each sentence still in the text (a rewritten sentence has a new key and no verdict) and the reviewers' answers.

    {field, day, sentence, code (the strongest), codes, message, subject_key, logged, answer, asked_again}."""
    generated = grounded(fields)
    units = gr.review_units(dict(source or {}), generated)
    verdicts = await gr.latest_verdicts(conn, [u["subject_key"] for u in units]) if units else {}
    found = [verdicts.get((gr.QUESTION, u["subject_key"])) for u in units]
    stored, loose = _stored_codes(_violations(stored_meta), units, [(v or {}).get("zone") for v in found])
    names = await names_of(conn, [(v.get("outcome") or {}).get("by") for v in found
                                  if v and kind_of(v.get("outcome"))])
    out = [{"field": v.get("field"), "day": v.get("day"), "sentence": v["sentence"], "code": v.get("code") or CLAIM,
            "codes": [v.get("code") or CLAIM], "message": MESSAGES[NUMBER], "subject_key": None, "logged": False,
            "answer": None, "asked_again": False} for v in loose]
    for i, (u, v, before) in enumerate(zip(units, found, previous_sentences(generated, units))):
        outcome = (v or {}).get("outcome")
        kind = kind_of(outcome)
        codes = ordered([MARKED if kind == UNSUPPORTED else None, stored.get(i), _verdict_code(v)])
        if not codes and kind != KEPT:
            continue
        code = codes[0] if codes else UNCERTAIN
        out.append({"field": u["field"], "day": u["day"], "sentence": u["sentence"], "code": code, "codes": codes,
                    "message": MESSAGES.get(code, MESSAGES[NUMBER]), "subject_key": u["subject_key"],
                    "logged": v is not None, "answer": answer_view(outcome, names),
                    "asked_again": bool(codes) and _asked_again(outcome, u, before, generated)})
    return out


# ── writing ─────────────────────────────────────────────────────────────────────────────────────────────────────

_SENTENCES_SQL = """
    SELECT rt.src_name, rt.src_subtitle, rt.src_summary, rt.src_description, rt.src_highlights,
           rt.src_itineraries, rt.country, rt.duration, rt.price_raw, rt.inclusions, rt.exclusions,
           gc.aa_subtitle, gc.aa_summary, gc.aa_highlights, gc.aa_itineraries,
           d.aa_subtitle AS draft_subtitle, d.aa_summary AS draft_summary, d.aa_highlights AS draft_highlights,
           d.aa_itineraries AS draft_itineraries, d.version_num AS draft_version_num
      FROM silver_aa_internal.review_queue rq
      JOIN silver_aa_internal.generated_content gc ON gc.id = rq.generated_content_id
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
      LEFT JOIN LATERAL (
          SELECT g.aa_subtitle, g.aa_summary, g.aa_highlights, g.aa_itineraries, g.version_num, g.parent_version_num
            FROM silver_aa_internal.generated_content g
           WHERE g.tour_id = rq.tour_id AND g.status = 'draft' AND g.origin = 'human'
           ORDER BY g.version_num DESC LIMIT 1
      ) d ON d.parent_version_num = gc.version_num
     WHERE rq.id = $1::uuid
"""


def _current(row: Mapping[str, Any]) -> dict:
    """The checked fields of the text the reviewer sees: the open draft of this version, else the version."""
    if row["draft_version_num"] is None:
        return gr.generated_from_row(row)
    return gr.generated_from_row({f"aa_{f}": row[f"draft_{f}"] for f in gr.GROUNDED_FIELDS})


def names_riding(generated: Mapping[str, Any], unit: Mapping[str, Any], country: Optional[str]) -> bool:
    """Does the whole sentence around a checked piece, read where it stands, offer elephant riding?"""
    from services.quality.elephant_policy import riding_spans
    return any(s < end and start < e for text, start, end in whole_sentences(generated, unit)
               for s, e, _w in riding_spans(text, country))


def _find(row: Mapping[str, Any], key: str, kind: str, undo: bool = False) -> tuple[dict, dict]:
    """(the unit, what a Keep stores about its place: {before, whole}) of a key; refuses a sentence that is gone."""
    tour, current = gr.tour_from_row(row), _current(row)
    units = gr.review_units(tour, current)
    here = [(u, _hash(b)) for u, b in zip(units, previous_sentences(current, units)) if u["subject_key"] == key]
    if here:
        unit = here[0][0]
        if kind == KEPT and not undo and any(names_riding(current, u, tour.get("country")) for u, _b in here):
            raise AnswerRefused(409, "policy_sentence", "This sentence offers elephant riding: it is answered by the "
                                                        "elephant riding finding, not by the source check")
        whole = list(dict.fromkeys(h for u, _b in here for h in _wholes(current, u)))
        place = {"before": list(dict.fromkeys(b for _u, b in here))}
        return unit, place if whole == [_hash(unit["sentence"])] else {**place, "whole": whole}
    written = [] if kind == KEPT else gr.review_units(tour, gr.generated_from_row(row))
    unit = next((u for u in written if u["subject_key"] == key), None)
    if unit is None:
        raise AnswerRefused(404, "sentence_gone", "This sentence is not in the text of this review any more: reload "
                                                  "the page")
    return unit, {}


def _refuse_other(outcome: Optional[Mapping[str, Any]], kind: str, by: Optional[str], view: Optional[dict]) -> None:
    if view is None or (by and str(outcome.get("by")) == by):
        return
    raise AnswerRefused(409, "other_answer", "Another person already answered this sentence",
                        {"answer": view, "asked": kind})


def _same(outcome: Optional[Mapping[str, Any]], kind: str, basis: Optional[str], place: Mapping[str, Any]) -> bool:
    told = outcome or {}
    return bool(kind_of(outcome) == kind and told.get("basis") == basis
                and (kind != KEPT or all(told.get(k) == place.get(k) for k in ("before", "whole"))))


@dataclass(frozen=True)
class _Ask:
    """One answer as it was asked for."""
    review_id: str
    kind: str
    undo: bool
    basis: Optional[str]
    replace: bool
    by: Optional[str]


async def _store(conn: Any, ask: _Ask, unit: Mapping[str, Any], place: Mapping[str, Any],
                 verdict: Optional[Mapping[str, Any]]) -> int:
    """One key stamped, with its audit row: the rows updated (0: this very answer is already there)."""
    from services.acp_shared.audit_log import write_audit_log
    from shared.llm_client.decide import clear_outcome, record_outcome
    key, kind = unit["subject_key"], ask.kind
    if verdict is None:
        raise AnswerRefused(409, "not_logged", "No Jev verdict is logged for this sentence (edited after the source "
                                               "check, or aged out), so there is nothing to label.")
    old = verdict.get("outcome")
    view = answer_view(old, await names_of(conn, [(old or {}).get("by")]))
    if ask.undo:
        rows = await clear_outcome(conn, gr.QUESTION, key, SOURCE_OF[kind])
    else:
        if _same(old, kind, ask.basis, place):
            return 0
        if not ask.replace:
            _refuse_other(old, kind, ask.by, view)
        rows = await record_outcome(conn, gr.QUESTION, key, truth=TRUTH_OF[ask.basis] if kind == KEPT else False,
                                    source=SOURCE_OF[kind], ref=ask.review_id, by=ask.by,
                                    extra={"basis": ask.basis, **place} if kind == KEPT else None)
    if not rows:
        raise AnswerRefused(409, "not_stored", "The answer was not saved: reload the page and try again")
    await write_audit_log(conn, tenant_id=None, actor=f"admin:{ask.by}" if ask.by else "admin",
                          action=AUDIT[(kind, ask.undo)], resource_type="review_queue", resource_id=ask.review_id,
                          details={"subject_key": key, "field": unit["field"], "day": unit["day"], "basis": ask.basis,
                                   "replaced": {k: view[k] for k in ("kind", "by", "at")} if view and not ask.undo
                                   else None})
    return rows


async def answer(conn: Any, review_id: str, keys: Iterable[str], *, kind: str, undo: bool = False,
                 basis: Optional[str] = None, replace: bool = False, by: Optional[str] = None) -> dict:
    """Store (or take back) one answer about one sentence in the caller's transaction: {rows_updated, answer}. ``keys``:
    every checked piece of the sentence, all answered or none. ``by`` is the admin user id. Raises
    :class:`AnswerRefused`, which has to roll the transaction back."""
    keys = list(dict.fromkeys(keys))
    # two reviewers on one sentence: the second sees what the first stored; one lock order, so there is no deadlock
    for key in sorted(keys):
        await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 1428))", key)
    row = await conn.fetchrow(_SENTENCES_SQL, review_id)
    if row is None:
        raise AnswerRefused(404, "not_found", "review not found")
    found = [_find(row, key, kind, undo) for key in keys]
    verdicts = await gr.latest_verdicts(conn, keys)
    ask = _Ask(review_id, kind, undo, basis, replace, by)
    rows = 0
    for unit, place in found:
        rows += await _store(conn, ask, unit, place, verdicts.get((gr.QUESTION, unit["subject_key"])))
    now = ((await gr.latest_verdicts(conn, keys[:1])).get((gr.QUESTION, keys[0])) or {}).get("outcome")
    return {"rows_updated": rows, "answer": answer_view(now, await names_of(conn, [(now or {}).get("by")]))}


__all__ = ["BACKGROUND", "IN_SOURCE", "KEPT", "UNSUPPORTED", "AnswerRefused", "answer", "answer_view", "doubtful",
           "grounded", "kind_of", "names_of", "names_riding", "ordered",
           "previous_sentences", "whole_sentences"]
