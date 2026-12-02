"""AA-1263 — fill of the missing geo.tour_place embeddings (services/places/embed_fill.py, job place_embed_fill).

No DB: a fake connection answers the module's SQL by shape; the embedding call is a test double."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from services.jobs import place_embed_fill_job as job
from services.places import embed_fill as ef
from shared.llm_client import embedding_space as es

SPACE = es.BUILTIN_SPACES[es.COHERE_V4_1536]
LIVE = {"s1": "Vietnam", "s2": "viet nam", "s3": "Thailand"}


class FakeConn:
    """rows: component_id -> {"text", "text_hash", "vec", "src"}; only in-scope rows are listed."""

    def __init__(self, rows: dict, funnel: dict | None = None):
        self.rows = rows
        self.funnel = funnel
        self.page_args: list = []
        self.changed: set = set()       # component ids rebuilt with another text_hash after the read

    def transaction(self):
        class _Tx:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False
        return _Tx()

    async def fetchrow(self, sql, *args):
        assert sql == ef.FUNNEL_SQL
        if self.funnel is not None:
            return self.funnel
        live = [r for r in self.rows.values() if r["src"] in args[0]]
        missing = [r for r in live if r["vec"] is None]
        return {"rows": len(live), "missing_embedding": len(missing),
                "missing_blank": sum(1 for r in missing if not r["text"].strip()), "missing_chars": 0,
                "no_destination": 0, "unusable_destination": 0, "usable_missing_embedding": len(missing),
                "searchable": len(live) - len(missing), "searchable_in_country": len(live) - len(missing),
                "searchable_destinations": 1}

    async def fetch(self, sql, *args):
        if sql == ef.PAGE_SQL:
            ids, cn, canon, after, limit = args
            self.page_args.append((list(ids), cn, canon, after, limit))
            todo = sorted(k for k, r in self.rows.items()
                          if r["vec"] is None and r["text"].strip() and k > after and r["src"] in ids)
            return [{"component_id": k, "text": self.rows[k]["text"], "text_hash": self.rows[k]["text_hash"]}
                    for k in todo[:limit]]
        if sql == ef.DEST_COUNTRY_SQL:
            return [{"country": "Vietnam", "n": 3}, {"country": "Cambodia", "n": 1}]
        if sql == ef.TOURS_SQL:
            return [{"source_id": s, "status": st, "embed_failed": ef_, "places": n}
                    for s, st, ef_, n in (("s1", "partial", True, 4), ("s2", None, False, 0))]
        if sql == ef.NAMES_SQL:
            return [{"status": "pending", "n": 7}, {"status": "resolved", "n": 40}]
        raise AssertionError(sql)

    async def execute(self, sql, *args):
        assert sql == ef.UPDATE_SQL
        literal, cid, text_hash = args
        r = self.rows[cid]
        if r["vec"] is not None or r["text_hash"] != text_hash or cid in self.changed:
            return "UPDATE 0"
        r["vec"] = literal
        return "UPDATE 1"


class FakePool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class _Ctx:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *a):
                return False
        return _Ctx()


def _rows(n: int, src: str = "s1", blank: int = 0) -> dict:
    out = {}
    for i in range(n):
        cid = f"00000000-0000-0000-0000-{i + 1:012d}"
        out[cid] = {"text": "" if i < blank else f"Temple visit number {i}", "text_hash": f"h{i}", "vec": None,
                    "src": src}
    return out


def _fake_embed(space_key=SPACE.space_key, dim=SPACE.dimension, cost=0.0001):
    calls = []

    def fn(stage, texts, *, input_type, dimensions, space):
        calls.append((stage, list(texts), input_type, dimensions, space.space_key))
        return SimpleNamespace(vectors=[[0.25] * dim for _ in texts], model_used="cohere-embed-v4", account="acc2",
                               input_tokens=6 * len(texts), tokens_estimated=False, cost_usd=cost,
                               fallback_used=False, space_key=space_key)
    return fn, calls


@pytest.fixture
def env():
    rec = AsyncMock()
    with patch.object(ef, "_space", return_value=SPACE), \
         patch.object(ef.reembed, "price_in", return_value=0.12), \
         patch.object(ef.store, "live_tours",
                      AsyncMock(return_value=[{"source_id": k, "country": v} for k, v in LIVE.items()])), \
         patch.object(ef, "_provider", return_value="bedrock-native"), \
         patch.object(ef, "record_call_with_pool", rec):
        yield rec


def _fill(conn, **kw):
    kw.setdefault("cost_cap_usd", 1.0)
    kw.setdefault("pace_seconds", 0)
    return asyncio.run(ef.fill(FakePool(conn), kw.pop("country", "Vietnam"), **kw))


def test_country_resolves_any_known_spelling():
    assert ef.resolve_country("viet nam") == ("Vietnam", "vietnam")
    assert ef.resolve_country(None) == (None, None)
    assert ef.resolve_country("  ") == (None, None)
    with pytest.raises(ef.FillRefused, match="unknown country"):
        ef.resolve_country("Atlantis")


def test_dry_run_reports_the_funnel_tours_names_and_cost(env):
    funnel = {"rows": 120, "missing_embedding": 90, "missing_blank": 2, "missing_chars": 40_000, "no_destination": 5,
              "unusable_destination": 1, "usable_missing_embedding": 80, "searchable": 25, "searchable_in_country": 20,
              "searchable_destinations": 6}
    conn = FakeConn({}, funnel=funnel)
    out = asyncio.run(ef.dry_run(FakePool(conn), "viet nam"))
    assert out["mode"] == "dry_run" and out["country"] == "Vietnam" and out["space"] == SPACE.space_key
    assert out["funnel"]["missing_embedding"] == 90 and out["funnel"]["searchable_in_country"] == 20
    assert out["to_embed"]["rows"] == 88 and out["to_embed"]["requests"] == 1
    assert out["to_embed"]["estimated_tokens"] == 11_000
    assert out["to_embed"]["estimated_usd"] == pytest.approx(0.00132)
    assert out["tours"] == {"live_tours": 2, "by_build_status": {"partial": 1, "no_build": 1}, "no_place_rows": 1,
                            "embed_failed_builds": 1}
    assert out["place_names"] == {"pending": 7, "resolved": 40}
    assert out["linked_rows_by_destination_country"] == {"Vietnam": 3, "Cambodia": 1}
    steps = " | ".join(out["next_steps"])
    assert "embeds 88 rows" in steps and "place_geocode" in steps and "backfill: 1 live tours" in steps
    assert "review: 1 rows" in steps
    env.assert_not_awaited()            # $0: no ledger row, no provider call


def test_next_steps_says_when_nothing_is_missing():
    funnel = {"missing_embedding": 0, "missing_blank": 0, "no_destination": 0, "unusable_destination": 0}
    assert ef.next_steps(funnel, {"no_place_rows": 0}, {}) == ["nothing to do: every in-scope row is searchable"]


def test_fill_embeds_only_missing_rows_of_live_tours_in_pages_and_logs_each_call(env):
    rows = _rows(5, blank=1)
    for i in range(2):                                   # rows of a source that is not live
        rows[f"00000000-0000-0000-0000-8000000000{i:02d}"] = {"text": "Old text", "text_hash": "o", "vec": None,
                                                               "src": "gone"}
    done = "00000000-0000-0000-0000-999999999999"
    rows[done] = {"text": "Already embedded", "text_hash": "x", "vec": "[0.1]", "src": "s1"}
    conn = FakeConn(rows)
    fn, calls = _fake_embed()
    out = _fill(conn, batch_size=2, embed_fn=fn)
    assert out["written"] == 4 and out["calls"] == 2 and out["stopped"] is None and out["complete"] is True
    assert [len(c[1]) for c in calls] == [2, 2]
    assert all(c[0] == "a3_place_embed" and c[2] == SPACE.input_type("document") for c in calls)
    assert rows[done]["vec"] == "[0.1]"
    assert all(v["vec"] is None for v in rows.values() if v["src"] == "gone")
    assert conn.page_args[0][1:4] == ("vietnam", "Vietnam", ef._FIRST_KEY)
    assert env.await_count == 2
    kw = env.await_args.kwargs
    assert kw["stage"] == "adhoc_aa1263" and kw["role"] == "embed" and kw["tokens_out"] == 0
    assert kw["quality_signal"]["route_stage"] == "a3_place_embed" and kw["quality_signal"]["country"] == "Vietnam"
    assert kw["quality_signal"]["issue"] == "AA-1263"


def test_fill_leaves_a_row_rebuilt_meanwhile(env):
    rows = _rows(3)
    conn = FakeConn(rows)
    conn.changed.add(sorted(rows)[1])
    fn, _ = _fake_embed()
    out = _fill(conn, embed_fn=fn)
    assert out["written"] == 2 and out["skipped_changed"] == 1
    assert rows[sorted(rows)[1]]["vec"] is None


def test_fill_resumes_and_is_a_no_op_when_complete(env):
    rows = _rows(4)
    conn = FakeConn(rows)
    fn, calls = _fake_embed()
    first = _fill(conn, batch_size=1, max_rows=2, embed_fn=fn)
    assert first["written"] == 2 and first["stopped"] == "max_rows" and first["complete"] is False
    second = _fill(conn, batch_size=1, embed_fn=fn)
    assert second["written"] == 2 and second["complete"] is True
    third = _fill(conn, embed_fn=fn)
    assert third["written"] == 0 and third["calls"] == 0 and len(calls) == 4


def test_fill_stops_before_crossing_the_cap_and_counts_earlier_attempts(env):
    rows = _rows(3)
    conn = FakeConn(rows)
    fn, calls = _fake_embed(cost=0.003)
    with patch.object(ef.reembed, "estimate_usd", return_value=0.005):
        out = _fill(conn, batch_size=1, cost_cap_usd=0.01, already_spent=0.0035, embed_fn=fn)
    assert out["stopped"] == "cost_cap" and out["written"] == 1 and len(calls) == 1
    assert out["job_spent_usd"] == pytest.approx(0.0065)


def test_fill_writes_nothing_when_the_answer_is_in_another_space(env):
    rows = _rows(2)
    conn = FakeConn(rows)
    fn, _ = _fake_embed(space_key=es.TITAN_V2_1024, dim=1024)
    with pytest.raises(ef.FillRefused, match="not in"):
        _fill(conn, embed_fn=fn)
    assert all(r["vec"] is None for r in rows.values())
    assert env.await_count == 1         # the billed call is still on the ledger


def test_fill_refusals(env):
    conn = FakeConn(_rows(1))
    fn, calls = _fake_embed()
    for cap in (0, -1, 26, True, "1"):
        with pytest.raises(ef.FillRefused, match="cost_cap_usd"):
            _fill(conn, cost_cap_usd=cap, embed_fn=fn)
    with pytest.raises(ef.FillRefused, match="batch_size"):
        _fill(conn, batch_size=97, embed_fn=fn)
    with patch.object(ef.reembed, "price_in", return_value=None), pytest.raises(ef.FillRefused, match="no catalog"):
        _fill(conn, embed_fn=fn)
    assert calls == []


def test_sql_writes_only_null_rows_with_the_same_text():
    assert "embedding IS NULL" in ef.UPDATE_SQL and "text_hash = $3" in ef.UPDATE_SQL
    assert "gp.embedding IS NULL" in ef.PAGE_SQL and "ORDER BY gp.component_id" in ef.PAGE_SQL
    assert "gp.source_id = ANY($1::text[])" in ef.PAGE_SQL and "d.country = $3::text" in ef.PAGE_SQL


def test_job_payload():
    assert job.check_payload({}) == {"mode": "dry_run", "requested_by": None}
    assert job.check_payload({"country": "viet nam"})["country"] == "Vietnam"
    p = job.check_payload({"mode": "fill", "country": "Vietnam", "cost_cap_usd": 0.5, "max_rows": 10})
    assert p == {"mode": "fill", "requested_by": None, "country": "Vietnam", "cost_cap_usd": 0.5, "max_rows": 10}
    for bad in ({"mode": "fill"}, {"mode": "swap"}, {"country": "Atlantis"}, {"country": 3},
                {"mode": "fill", "cost_cap_usd": 1, "batch_size": 0}):
        with pytest.raises(ValueError):
            job.check_payload(bad)


def test_job_is_registered_background_and_cap_one():
    from shared.jobs.registry import kinds
    from shared.llm_client import capacity
    k = kinds()[job.KIND]
    assert k.background and k.concurrency == 1
    assert capacity.KIND_LINES[job.KIND] == capacity.BULK
