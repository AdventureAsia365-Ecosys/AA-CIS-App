"""AA-1428 — what the supplier wrote about one sentence the source check doubts (the Review Queue's source check).

Pure: no model call, no database. For a sentence the check was not sure about, :class:`SourceIndex` gives

* ``passage``: the closest passage of the source the sentence was compared with. This is OUR word match, not the reason
  of the checker (it returns a probability and nothing else), so the screen says "closest passage", never "proof". A
  weak match gives the whole source day or field instead of one guessed sentence (``whole``); no shared word gives None;
* ``elsewhere``: a passage of a source day the sentence was NOT compared with, when the fact is only there;
* ``missing``: the numbers and names the whole source does not have. Usually empty: a number the source lacks is its own
  finding, so the screen is built for the empty case;
* ``compared``: the fields and days the sentence was compared with, the same pieces ``grounding.unit_source`` joins.

``panel`` is the source itself, every field and every line as the supplier wrote it, for "Show the whole source"; a
passage carries its place in it.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from services.content_generation import grounding
from services.quality import repair_contract, sentence_answers, sentence_text

STRONG_WORDS = 2      # technical-constant: shared words of one passage below which it is only a guess (display only)
STRONG_SHARE = 1 / 3  # technical-constant: share of the sentence's word weight a close passage holds (display only)
NUMBER_WEIGHT = 2.0   # technical-constant: a shared figure counts as two words in the match (display only)
NOT_A_PASSAGE = frozenset({"name", "country"})   # compared, but never a passage worth showing


@dataclass(frozen=True)
class Piece:
    """A part of the source the checker read: a field, or one day of the itinerary."""
    field: str
    day: Optional[int]
    text: str

    def view(self) -> dict:
        return {"field": self.field, "day": self.day}


@dataclass(frozen=True)
class _Line:
    """One sentence of the source where it stands in the panel (``panel[index]["text"][start:end]``)."""
    index: int
    start: int
    end: int
    text: str
    tokens: frozenset


@dataclass(frozen=True)
class _Match:
    piece: Piece
    line: _Line
    score: float
    strong: bool


def _numbers(text: str) -> list[str]:
    from services.acp_shared.grounding import find_novel_numeric_claims
    return find_novel_numeric_claims(text, [])


def _tokens(text: str) -> frozenset:
    from services.acp_content_writing.hygiene import content_words
    return frozenset({w for w in content_words(text) if not w.isdigit()} | {f"#{n}" for n in _numbers(text)})


def source_panel(tour: Mapping[str, Any]) -> list[dict]:
    """Every source field as the supplier wrote it, the itinerary cut at its day headings: [{field, day, last_day,
    text}]. The text before the first heading, or an itinerary without readable headings, has no day. No line is
    lost: "the whole source" is the whole source."""
    from services.content_generation.day_parse import source_day_markers
    out: list[dict] = []
    for field in grounding.SOURCE_FIELDS:
        text = grounding._as_text(tour.get(field))
        if not text.strip():
            continue
        if field != "itineraries":
            out.append({"field": field, "day": None, "last_day": None, "text": text.strip()})
            continue
        lines, markers = text.splitlines(), source_day_markers(text)
        cuts = [(None, None, 0)] + [(first, last, idx) for first, last, idx in markers] + [(None, None, len(lines))]
        for (first, last, idx), (_f, _l, stop) in zip(cuts, cuts[1:]):
            block = "\n".join(lines[idx:stop]).strip()
            if block:
                out.append({"field": field, "day": first, "last_day": last, "text": block})
    return out


class SourceIndex:
    """The source of one tour, read once for all its doubtful sentences."""

    def __init__(self, tour: Mapping[str, Any]):
        self.tour = dict(tour or {})
        self.days = grounding._source_days(self.tour) if grounding._as_text(self.tour.get("itineraries")).strip() \
            else ({}, True)
        self.panel = source_panel(self.tour)
        self.pieces = self._all_pieces()
        self._parts = grounding.source_number_parts(self.tour)
        self._text = grounding.source_text(self.tour)
        self._lines = {p: self._lines_of(p) for p in self.pieces}
        self._seen = Counter(t for lines in self._lines.values() for line in lines for t in line.tokens)
        self._total = sum(len(lines) for lines in self._lines.values())
        # the tour's own name and country are everywhere: sharing them says nothing about a sentence
        self._generic = _tokens(f"{grounding._as_text(self.tour.get('name'))} "
                                f"{grounding._as_text(self.tour.get('country'))}")

    def _all_pieces(self) -> list[Piece]:
        texts, fallback = self.days
        out = []
        for field in grounding.SOURCE_FIELDS:
            text = grounding._as_text(self.tour.get(field)).strip()
            if not text:
                continue
            if field == "itineraries" and not fallback:
                out += [Piece(field, day, t) for day, t in sorted(texts.items()) if t.strip()]
            else:
                out.append(Piece(field, None, text))
        return out

    def _rows(self, piece: Piece) -> list[int]:
        """The panel rows of a piece. The checker reads a day on one line with its heading; the rows keep the lines the
        supplier wrote, every block of a repeated day."""
        return [i for i, row in enumerate(self.panel) if row["field"] == piece.field
                and (piece.day is None or row["day"] == piece.day)]

    def _lines_of(self, piece: Piece) -> list[_Line]:
        return [_Line(i, start, end, text[start:end], _tokens(text[start:end]))
                for i in self._rows(piece) for text in (self.panel[i]["text"],)
                for start, end in sentence_text.sentences(text)]

    def compared(self, unit: Mapping[str, Any]) -> list[Piece]:
        """The pieces ``grounding.unit_source`` joins for this sentence: the day, its neighbours and the tour-wide
        fields for a day sentence, the whole source for everything else and when the days cannot be told apart."""
        texts, fallback = self.days
        day = unit.get("day")
        if unit.get("field") != "itineraries" or day is None or fallback or day not in texts:
            return self.pieces
        fields = ("name", "country", "duration", "summary", "inclusions", "exclusions")
        return [p for p in self.pieces if p.field in fields
                or (p.field == "itineraries" and p.day is not None and abs(p.day - day) <= 1)]

    def _weight(self, token: str) -> float:
        rare = math.log(1 + self._total / max(1, self._seen[token]))
        return rare * (NUMBER_WEIGHT if token.startswith("#") else 1.0)

    def _best(self, sentence: str, pieces: list[Piece], prefer: Optional[int] = None) -> Optional[_Match]:
        wanted = _tokens(sentence) - self._generic
        total = sum(self._weight(t) for t in wanted)
        best: Optional[_Match] = None
        for piece in pieces:
            if piece.field in NOT_A_PASSAGE:
                continue
            for line in self._lines[piece]:
                shared = wanted & line.tokens
                if not shared:
                    continue
                score = sum(self._weight(t) for t in shared)
                strong = len(shared) >= STRONG_WORDS and score >= STRONG_SHARE * total
                # on a tie the sentence's own day wins: the writer follows the source day by day
                rank = score + (0.01 if prefer is not None and piece.day == prefer else 0.0)
                if best is None or rank > best.score:
                    best = _Match(piece, line, rank, strong)
        return best

    def _passage(self, match: _Match, unit: Mapping[str, Any]) -> dict:
        if match.strong:
            return self._quoted(match)
        # a guess: show the whole day (its own, when there is one) or the whole field, not one guessed sentence
        own = [p for p in self.compared(unit) if p.field == "itineraries" and p.day == unit.get("day")]
        piece = own[0] if own and unit.get("day") is not None else match.piece
        rows = self._rows(piece)
        return {**piece.view(), "text": "\n".join(self.panel[i]["text"] for i in rows), "whole": True,
                "at": {"index": rows[0], "start": 0, "end": len(self.panel[rows[0]]["text"])} if rows else None}

    @staticmethod
    def _quoted(match: _Match) -> dict:
        line = match.line
        return {**match.piece.view(), "text": line.text, "whole": False,
                "at": {"index": line.index, "start": line.start, "end": line.end}}

    def _only_elsewhere(self, sentence: str, compared: list[Piece], best: Optional[_Match]) -> Optional[dict]:
        """A passage of a day the sentence was not compared with: the only place of a figure or name it states, or a
        close match where the compared days have none."""
        others = [p for p in self.pieces if p not in compared and p.field == "itineraries"]
        if not others:
            return None
        here = "\n".join(p.text for p in compared)
        facts = set(self._unstated(sentence, here))
        for piece in others:
            if facts - set(self._unstated(sentence, f"{here}\n{piece.text}")):
                found = self._best(sentence, [piece])
                if found:
                    return self._quoted(found)
        found = None if best and best.strong else self._best(sentence, others)
        return self._quoted(found) if found and found.strong else None

    @staticmethod
    def _unstated(sentence: str, source: str) -> list[str]:
        return repair_contract.new_numbers("", sentence, source) + repair_contract.new_names("", sentence, source)

    def missing(self, sentence: str) -> list[str]:
        """The numbers and names of ``sentence`` the whole source does not have."""
        from services.acp_shared.grounding import find_novel_numeric_claims
        return (find_novel_numeric_claims(sentence, self._parts)
                + repair_contract.new_names("", sentence, self._text))

    def explain(self, unit: Mapping[str, Any]) -> dict:
        """{missing, passage, elsewhere, compared} of one sentence ({field, day, sentence})."""
        sentence, compared = str(unit.get("sentence") or ""), self.compared(unit)
        best = self._best(sentence, compared, prefer=unit.get("day"))
        return {"missing": self.missing(sentence), "passage": self._passage(best, unit) if best else None,
                "elsewhere": self._only_elsewhere(sentence, compared, best),
                "compared": [p.view() for p in compared]}


def _touches(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Two findings on the same words of one text (a heading is another text)."""
    return (all(one[k] == other[k] for k in ("field", "day_index", "item", "part"))
            and one["start"] < other["end"] and other["start"] < one["end"])


def _joined(one: dict, other: dict) -> dict:
    """The finding over the words of both (two pieces of one sentence have the same words)."""
    first, last = sorted((one, other), key=lambda f: (f["start"], -f["end"]))
    more = last["check"]["sentence"][max(0, first["end"] - last["start"]):] if last["end"] > first["end"] else ""
    return {**first, "end": max(first["end"], last["end"]),
            "check": {**first["check"], "sentence": first["check"]["sentence"] + more}}


def _by_sentence(located: list[tuple[dict, Mapping[str, Any]]]) -> list[tuple[dict, list[Mapping[str, Any]]]]:
    """(the finding over the whole sentence, its checked pieces), one per sentence a person reads. The checker stops at
    "St. Mary", so one sentence can have two pieces with a key and a verdict each."""
    out: list[tuple[dict, list[Mapping[str, Any]]]] = []
    for finding, entry in located:
        at = next((i for i, (f, _pieces) in enumerate(out) if _touches(f, finding)), None)
        if at is None:
            out.append((finding, [entry]))
        else:
            out[at] = (_joined(out[at][0], finding), [*out[at][1], entry])
    return out


def _state(pieces: list[Mapping[str, Any]]) -> dict:
    """{answer, asked_again, kept} of a sentence: kept only when EVERY piece is, so one open piece keeps it open."""
    answers = [p.get("answer") for p in pieces]
    marked = next((a for a in answers if a and a["kind"] != sentence_answers.KEPT), None)
    again = None if marked else next((p["answer"] for p in pieces if p.get("asked_again")), None)
    kept = all(a and a["kind"] == sentence_answers.KEPT for a in answers)
    return {"answer": marked or again or (answers[0] if kept else None), "asked_again": again is not None,
            "kept": kept and again is None}


def _card(finding: dict, pieces: list[Mapping[str, Any]], index: SourceIndex, policy: bool) -> tuple[dict, bool]:
    """(the finding with its ``check``, is it a kept one) of one whole sentence."""
    keyed = [p for p in pieces if p.get("subject_key")]
    # a stored violation without a key on the words of a keyed piece is that piece; any other one has nothing to stamp
    loose = [p for p in pieces if not p.get("subject_key") and not any(p["sentence"] in k["sentence"] for k in keyed)]
    keys = list(dict.fromkeys(p["subject_key"] for p in keyed))
    codes = sentence_answers.ordered(c for p in pieces for c in p.get("codes", [finding["code"]]))
    first = next((p for p in pieces if codes and p.get("code") == codes[0]), {})
    state = _state(keyed + loose)
    storable = bool(keyed) and not loose and all(p.get("logged") for p in keyed)
    check = {**finding["check"], "subject_key": keys[0] if keys else None, "subject_keys": keys,
             "blocked": "policy" if policy else None if storable else "not_logged", "codes": codes,
             "answer": state["answer"], "asked_again": state["asked_again"],
             **index.explain({**(keyed or pieces)[0], "sentence": finding["check"]["sentence"]})}
    return ({**finding, "code": codes[0] if codes else finding["code"],
             "message": first.get("message", finding["message"]), "check": check}, state["kept"] and not policy)


def cards(located: list[tuple[dict, Mapping[str, Any]]], source: Mapping[str, Any],
          riding: list[dict]) -> tuple[list[dict], list[dict]]:
    """(the open source-check findings, the kept ones): each located finding with its ``check``, one per sentence.

    ``located``: (finding, its entry of ``sentence_answers.doubtful``). ``riding``: the elephant-riding findings; a
    sentence they touch anywhere is answered there (``blocked`` = ``policy``). A kept sentence is never dropped: it goes
    to the second list, unless it has to be asked again. ``check.subject_keys``: every key an answer has to stamp."""
    if not located:
        return [], []
    index = SourceIndex(source)
    open_, kept = [], []
    for finding, pieces in _by_sentence(located):
        card, done = _card(finding, pieces, index, any(_touches(finding, r) for r in riding))
        (kept if done else open_).append(card)
    return open_, kept


__all__ = ["Piece", "SourceIndex", "cards", "source_panel"]
