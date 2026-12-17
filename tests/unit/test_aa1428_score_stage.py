"""AA-1428 — the Score stage: the word index gives exactly what the full keyword scan gave, and a stopped run ends
inside the stage (it used to keep the platform lock until the whole stage was done, 29 minutes on 16/12/2026)."""
from __future__ import annotations

import random
import time
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from structlog.testing import capture_logs

from services.acp_contract import atom_ranking as ar
from services.acp_contract import demand_index
from services.acp_contract.keyword_qualify import bare_words_to_skip
from services.acp_contract.ranking_reference import PLACE_KINDS, claimable_words, keyword_words
from services.recompute import RecomputeScope, run_stages
from services.recompute.errors import RecomputeStopped

MARKETS = ("US", "UK", "DE")


def _full_scan(place, action, demand_rows, market):
    """demand_candidates() as it was before the index: every row read again for every Segment."""
    claimable = claimable_words(place, action)
    bare = bare_words_to_skip(place, (row[0] for row in demand_rows))
    scored = []
    for keyword, kw_market, volume in demand_rows:
        if kw_market != market:
            continue
        kw_words = keyword_words(keyword)
        shared = kw_words & claimable
        if not shared - PLACE_KINDS or (bare is not None and kw_words <= bare):
            continue
        scored.append((len(shared), volume, keyword))
    scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
    return [(keyword, volume) for _fit, volume, keyword in scored]


def _catalogue(seed=1428):
    """Invented places and keywords, dense enough that most Segments claim several keywords: plain names, names made
    only of kind words, namesake names ("Ganesh Temple", "Hotel Himalaya") with and without a qualified keyword."""
    r = random.Random(seed)
    names = ["Zarvoka", "Velmira", "Tulesh", "Quonida", "Brisk", "Ormandel", "Pelluno", "Korrabay", "Ishtova"]
    kinds = ["temple", "market", "lake", "village", "old", "palace", "mount", "city"]
    namesakes = ["Ganesh Temple", "Holy Trinity Chapel", "Hotel Himalaya", "Royal Inn", "City Palace", "Sri Rama Temple"]
    places = [f"{r.choice(names)} {r.choice(names + kinds)}".title() for _ in range(120)]
    places += namesakes + [f"{n} {r.choice(names)}" for n in namesakes]
    places += ["Old Market", "the Village", "", "Đèo Velmira"]
    actions = ["walk the Nakasendo", "visit", "", "taste Quonida tea", "climb Mount Brisk"]
    segments = [(p, r.choice(actions)) for p in places]
    tails = ["", "tour", "hiking", "near me", "opening hours", "temple", "2-day trek", "market"]
    keywords = [f"{r.choice(names + kinds)} {r.choice(names + kinds)} {r.choice(tails)}".lower() for _ in range(400)]
    keywords += [n.lower() for n in namesakes] + [f"{n.lower()} zarvoka" for n in namesakes[::2]]
    keywords += ["", "the of", "nakasendo walk", "ganesh temple photos"]
    rows = [(k, m, r.choice([0, 10, 10, 70, 900, 90500])) for k in keywords for m in MARKETS if r.random() < 0.8]
    rows += rows[:20] + [(k, m, v + 1) for k, m, v in rows[20:40]]       # repeated rows, and keywords at two volumes
    r.shuffle(rows)
    return segments, rows


@pytest.mark.parametrize("seed", [1, 2, 3, 1428])
def test_the_index_gives_the_same_candidates_as_the_full_scan(seed):
    segments, rows = _catalogue(seed)
    index = ar.DemandIndex(rows)
    claimed = 0
    for place, action in segments:
        for market in (*MARKETS, "FR"):
            want = _full_scan(place, action, rows, market)
            assert index.candidates(place, action, market) == want, (place, action, market)
            assert ar.demand_candidates(place, action, rows, market) == want
            claimed += bool(want)
    assert claimed > 200        # the comparison is about real claims, not empty lists


def test_the_index_reads_each_keyword_once():
    segments, rows = _catalogue()
    with patch.object(demand_index, "keyword_words", side_effect=keyword_words) as read:
        index = ar.DemandIndex(rows)
        n = read.call_count
        for place, action in segments:
            index.candidates(place, action, "US")
    assert n == len({k for k, _m, _v in rows}) and read.call_count == n


# ── stop inside the stage ───────────────────────────────────────────────────────────────────────

def _score_pool(n_segments, writes):
    segments = [{"segment_id": f"s{i}", "canonical_place": f"Zarvoka{i}", "canonical_action": "visit",
                 "tour_ids": ["t1"], "said": 10, "activity_types": []} for i in range(n_segments)]
    conn = MagicMock()

    async def fetch(sql, *a):
        if "FROM acp_contract.search_demand" in sql:
            return [{"keyword": f"zarvoka{i} tour", "market": "US", "search_volume": i} for i in range(n_segments)]
        return segments if "atom_segment asg" in sql else []

    @asynccontextmanager
    async def tx():
        writes.append("tx")
        yield
    conn.fetch = fetch
    conn.fetchval = AsyncMock(return_value=2)
    conn.execute = AsyncMock(return_value="DELETE 0")
    conn.executemany = AsyncMock()
    conn.transaction = tx

    @asynccontextmanager
    async def acquire():
        yield conn
    return MagicMock(acquire=acquire)


async def _score(should_stop, *, n=50, markets=("US", "UK", "AU"), jev=True, writes=None):
    writes = [] if writes is None else writes
    landing = AsyncMock(return_value={})
    verdict = MagicMock(rejected=lambda q: False)
    with patch.object(ar, "precompute_question_landings", landing), \
            patch.object(ar, "decide", AsyncMock(return_value=verdict)) as decide, \
            patch.object(ar, "stored_decisions", AsyncMock(return_value={})), \
            patch("services.seo_intelligence.seed_builder.DFS_LOCATION_MAP", dict.fromkeys(markets, 1)):
        scope = RecomputeScope(segment_ids=set(), jev_changed_only=not jev)
        try:
            out = await run_stages(["landing", "score"], scope, pool=_score_pool(n, writes), should_stop=should_stop)
            return out, decide
        except RecomputeStopped as e:
            return e, decide


@pytest.mark.asyncio
@pytest.mark.parametrize("asks, jev", [(5, True), (30, True), (5, False)])
async def test_a_stop_ends_the_run_inside_the_first_market(asks, jev):
    """The flag goes up in the middle of the first market's Segments: no further Segment, no write, no other market."""
    calls = iter(range(10_000))
    writes = []
    with capture_logs() as logs:
        out, decide = await _score(lambda: next(calls) >= 2 + asks, jev=jev, writes=writes)
    assert isinstance(out, RecomputeStopped) and "inside stage score" in str(out)
    assert not writes and decide.await_count <= asks
    stopped = [e for e in logs if e["event"] == "recompute_stopped"]
    assert stopped and stopped[0]["inside"] == "score"


@pytest.mark.asyncio
async def test_a_run_nobody_stops_scores_every_market():
    writes = []
    out, _ = await _score(lambda: False, writes=writes)
    assert set(out["score"]) == {"US", "UK", "AU"} and len(writes) == 3
    assert all(v["segments_ranked"] == 50 for v in out["score"].values())


def test_a_large_catalogue_is_scored_in_seconds_not_minutes():
    """6,000 Segments x 24,000 rows: ~20 s of CPU per market with the full scan on a laptop core, ~0.1 s with the index.
    A wide bound: it fails on a return to the scan, not on a slow CI machine."""
    r = random.Random(5)
    names = [f"Zar{i}vok" for i in range(3000)]
    rows = [(f"{r.choice(names).lower()} {r.choice(names).lower()} tour", m, i)
            for i in range(4000) for m in ("US", "UK", "AU", "DE", "FR", "NL")]
    started = time.process_time()
    index = ar.DemandIndex(rows)
    for i in range(6000):
        index.candidates(f"{names[i % 3000]} Lake", "visit", "US")
    assert time.process_time() - started < 8
