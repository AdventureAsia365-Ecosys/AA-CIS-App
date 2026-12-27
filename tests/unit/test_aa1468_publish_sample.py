"""AA-1468 — the cheap publish gate's draw (services/quality/publish_sample.py): every pilot agency tour waits, and a
stratified share of each auto-published wave (at least one tour per country) waits in the Review Queue.

No DB, no model call: a fake connection; invented ids and countries only."""
from __future__ import annotations

import asyncio

import pytest

from services.quality import publish_gate_settings, publish_sample as ps

WAVE = "71468000-0000-4000-8000-00000000wave"
TOURS_A = [f"71468000-0000-4000-8000-{i:012d}" for i in range(30)]          # 30 tours in Freedonia
TOURS_B = [f"71468000-0000-4000-8000-{i:012d}" for i in range(100, 110)]    # 10 tours in Sylvania
MEMBERS = [(t, "Freedonia") for t in TOURS_A] + [(t, "Sylvania") for t in TOURS_B]


def test_quota_rounds_up_so_each_country_gets_one():
    assert ps.quota(30, 5) == 2 and ps.quota(10, 5) == 1 and ps.quota(1, 5) == 1
    assert ps.quota(20, 5) == 1 and ps.quota(40, 10) == 4
    assert ps.quota(10, 0) == 0 and ps.quota(0, 5) == 0 and ps.quota(3, 100) == 3


def test_the_wave_draw_is_stratified_and_deterministic():
    drawn = ps.wave_draw(MEMBERS, WAVE, 5)
    assert len(drawn & set(TOURS_A)) == 2 and len(drawn & set(TOURS_B)) == 1
    assert drawn == ps.wave_draw(list(reversed(MEMBERS)), WAVE, 5)          # order does not matter
    assert ps.wave_draw(MEMBERS, WAVE, 0) == set()


def test_a_missing_country_is_its_own_stratum():
    drawn = ps.wave_draw([("t-1", None), ("t-2", " "), ("t-3", "Freedonia")], WAVE, 5)
    assert len(drawn) == 2 and "t-3" in drawn


def test_a_run_outside_a_wave_is_drawn_at_the_share():
    ids = [f"71468000-0000-4000-8000-{i:012d}" for i in range(2000)]
    share = sum(ps.run_drawn("b-1468", t, 5) for t in ids) / len(ids)
    assert 0.03 < share < 0.07
    assert not any(ps.run_drawn("b-1468", t, 0) for t in ids)
    assert all(ps.run_drawn("b-1468", t, 100) for t in ids)


class _Conn:
    def __init__(self, pilot=False, wave_rows=None, fail=False, fail_wave=False):
        self.pilot, self.wave_rows, self.fail, self.fail_wave, self.sql = pilot, wave_rows or [], fail, fail_wave, []

    async def fetchrow(self, sql, *args):
        self.sql.append(sql)
        if self.fail:
            raise RuntimeError("database down")
        return {"pilot": self.pilot}

    async def fetch(self, sql, *args):
        self.sql.append(sql)
        if self.fail_wave:
            raise RuntimeError("database down")
        return self.wave_rows


def _rows():
    return [{"wave_id": WAVE, "tour_id": t, "country": c} for t, c in MEMBERS]


@pytest.fixture(autouse=True)
def five_pct(monkeypatch):
    monkeypatch.setattr(publish_gate_settings, "sample_pct", lambda: 5.0)


def test_a_pilot_tour_always_waits(monkeypatch):
    monkeypatch.setattr(publish_gate_settings, "sample_pct", lambda: 0.0)
    s = asyncio.run(ps.decide(_Conn(pilot=True), TOURS_A[0], "b-1"))
    assert s.hold and s.reason == ps.PILOT and s.outcome == "held_pilot" and "Pilot tour" in s.summary


def test_a_drawn_wave_tour_waits_and_the_others_publish():
    drawn = ps.wave_draw(MEMBERS, WAVE, 5)
    for tour in TOURS_A + TOURS_B:
        s = asyncio.run(ps.decide(_Conn(wave_rows=_rows()), tour, "b-1"))
        assert s.hold is (tour in drawn) and s.wave_id == WAVE
        if s.hold:
            assert s.reason == ps.WAVE and s.outcome == "held_sample" and s.stratum in {"freedonia", "sylvania"}
            assert "AA-" not in s.summary                                     # UI text names no issue


def test_a_share_of_zero_reads_no_wave(monkeypatch):
    monkeypatch.setattr(publish_gate_settings, "sample_pct", lambda: 0.0)
    conn = _Conn(wave_rows=_rows())
    assert asyncio.run(ps.decide(conn, TOURS_A[0], "b-1")) == ps.PASS
    assert len(conn.sql) == 1                                                 # the pilot read only


def test_a_pilot_read_error_fails_the_run_so_it_is_retried():
    """Fail closed: a pilot agency tour never goes live because its pilot read failed (the run fails and retries)."""
    with pytest.raises(RuntimeError):
        asyncio.run(ps.decide(_Conn(fail=True), TOURS_A[0], "b-1"))


def test_a_sample_read_error_holds_nothing():
    """Fail open for the spot check only: the pilot read answered, the wave read failed."""
    assert asyncio.run(ps.decide(_Conn(fail_wave=True), TOURS_A[0], "b-1")) == ps.PASS


def test_every_hold_summary_is_one_only_an_approver_closes():
    """Every guard of a held row (dismiss, supersede, an upload Replace, the expiry pass, the UI flag) knows the
    pilot and sample summaries too (content_publish_gate.HELD_SUMMARIES)."""
    from api.services import content_publish_gate as gate
    assert set(ps.SUMMARY.values()) <= set(gate.HELD_SUMMARIES)
    for text in ps.SUMMARY.values():
        assert gate.is_held_summary(text) and gate.is_held_summary(f"POLICY_REVIEW zz: x; {text}")
    assert not gate.is_held_summary("Ready for review") and not gate.is_held_summary(None)
