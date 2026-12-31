"""AA-1488 — the parts of the import job without a database: the progress steps, the request key, the reason of a
failure, and the faster near-duplicate counts, which give the same numbers as before. Invented tours only."""
import asyncio

import pytest

from services.ingestion import import_jobs, near_duplicate as nd
from services.ingestion.handler import failure_text
from services.ingestion.import_steps import CHECKING, COMPARING, Steps


def test_a_phase_is_written_at_once_and_its_rows_at_most_every_second(monkeypatch):
    seen, clock = [], [100.0]

    async def write(**fields):
        seen.append(tuple(fields.values()))

    monkeypatch.setattr("services.ingestion.import_steps.time.monotonic", lambda: clock[0])

    async def go():
        steps = Steps(write)
        for i in range(3):
            await steps.at(CHECKING, i, 3)
        clock[0] += 1.0
        await steps.at(CHECKING, 3, 3)
        await steps.at(COMPARING, 0, 3)
        await Steps().at(CHECKING)          # nobody waits: nothing happens

    asyncio.run(go())
    assert seen == [(CHECKING, 0, 3), (CHECKING, 3, 3), (COMPARING, 0, 3)]


def test_the_model_gates_report_the_rows_they_answered(monkeypatch):
    from services.ingestion import import_steps, jev_gates
    from shared.llm_client.decide import Decision

    seen = []

    async def write(**fields):
        seen.append(tuple(fields.values()))

    async def answer(*_a, **_k):
        return Decision()

    monkeypatch.setattr(import_steps, "WRITE_EVERY_S", 0.0)
    monkeypatch.setattr(jev_gates, "decide", answer)
    asyncio.run(jev_gates.assess_rows([{"src_name": "Orrin"}, {"src_name": "Tamsin"}], None, "f", steps=Steps(write)))
    assert seen == [(CHECKING, 1, 2), (CHECKING, 2, 2)]


def test_one_request_has_one_key():
    pairs = [{"sku": "LA-1", "tour_id": "b"}, {"sku": "LA-2", "tour_id": "a"}]
    key = import_jobs.request_key("raw-inbox/x", ["Laos", "Nepal"], pairs, True)
    assert key == import_jobs.request_key("raw-inbox/x", ["Nepal", "Laos"], pairs[::-1], True)
    others = [("raw-inbox/y", ["Laos", "Nepal"], pairs, True), ("raw-inbox/x", ["Laos"], pairs, True),
              ("raw-inbox/x", None, pairs, True), ("raw-inbox/x", [], pairs, True),
              ("raw-inbox/x", ["Laos", "Nepal"], [], True), ("raw-inbox/x", ["Laos", "Nepal"], pairs, False)]
    assert len({key, *(import_jobs.request_key(*o) for o in others)}) == 7


@pytest.mark.parametrize("status,error,want", [
    ("failed", "import_refused: No tab 'Laos'", {"code": "refused", "message": "No tab 'Laos'"}),
    ("failed", "ImportFailed: X\nmore", {"code": "failed", "message": "ImportFailed: X"}),
    ("failed", None, {"code": "failed", "message": None}),
    ("cancelled", "cancelled by zz", {"code": "cancelled", "message": None}),
])
def test_a_failed_import_says_why(status, error, want):
    assert import_jobs._error(status, error) == want


def test_an_error_text_is_its_first_line():
    assert failure_text(ValueError("null value\nDETAIL:  Failing row contains (410)")) == "null value"
    assert failure_text(ValueError()) == "ValueError"


def test_the_faster_counts_are_the_same_numbers(monkeypatch):
    sets = [set(), {"a"}, {"a", "b"}, {"b", "c", "d"}, {"a", "b", "c", "d"}]
    for a in sets:
        for b in sets:
            assert nd._jaccard(a, b) == (len(a & b) / len(a | b) if a and b else 0.0)
    monkeypatch.setattr(nd.policy, "itinerary_min_words", lambda: 3)
    long, short = {"src_itineraries": "Day 1 walk to Orrin mill"}, {"src_itineraries": "To follow"}
    assert [nd._long_enough(t) for t in (long, short, long, short, {})] == [True, False, True, False, False]
    assert [nd.duration_days(d) for d in ("3 days", "3 days", "4 Hours", "5", None)] == [3, 3, 1, 5, None]
