"""services/acp_contract/demand_index.py — which bought keywords a Segment may claim, for the Score stage's demand pass
(atom_ranking.resolve_demand) and the Jev estimate (services/recompute/jev_scope.py). Cut out of atom_ranking.py and
indexed by word in AA-1428. Pure: no database, no model."""
from __future__ import annotations

from collections.abc import Sequence

from services.acp_contract.keyword_qualify import bare_words_to_skip
from services.acp_contract.ranking_reference import PLACE_KINDS, claimable_words, keyword_words


class DemandIndex:
    """AA-1428 — the bought keywords, tokenized once and indexed by word, for the passes that ask about every Segment.

    Reading every keyword again for every Segment and market (thousands of Segments x every row x 6 markets) was nearly
    the whole CPU time of the Score stage. `candidates()` gives exactly what that scan gave: a keyword can only be
    claimed through a shared word that is not a kind of place, so only the rows under those words are looked at."""

    def __init__(self, demand_rows: Sequence[tuple[str, str, int]]):
        self._words: dict[str, frozenset[str]] = {}
        self._rows: dict[tuple[str, str], list[int]] = {}        # (market, word) -> positions in demand_rows
        self._demand_rows = demand_rows
        for i, (keyword, market, _volume) in enumerate(demand_rows):
            if keyword not in self._words:
                self._words[keyword] = frozenset(keyword_words(keyword))
            for word in self._words[keyword] - PLACE_KINDS:
                self._rows.setdefault((market, word), []).append(i)

    def candidates(self, place: str, action: str, market: str) -> list[tuple[str, int]]:
        """Every keyword this Segment could claim for one market, best first (see demand_candidates())."""
        claimable = claimable_words(place, action)
        hits = {i for word in claimable - PLACE_KINDS for i in self._rows.get((market, word), ())}
        if not hits:
            return []
        bare = bare_words_to_skip(place, self._words, words_of=self._words.__getitem__)
        scored = []
        for i in hits:
            keyword, _market, volume = self._demand_rows[i]
            kw_words = self._words[keyword]
            if bare is not None and kw_words <= bare:
                continue
            scored.append((len(kw_words & claimable), volume, keyword))
        scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
        return [(keyword, volume) for _fit, volume, keyword in scored]


def demand_candidates(
    place: str, action: str, demand_rows: list[tuple[str, str, int]], market: str,
) -> list[tuple[str, int]]:
    """AA-694 A3-6 — every keyword this Segment could claim for one market, best first by the same
    (fit, volume) order `compute_demand()` uses. `compute_demand()` returns the head of this list.
    One Segment; a pass over many builds one `DemandIndex`."""
    return DemandIndex(demand_rows).candidates(place, action, market)
