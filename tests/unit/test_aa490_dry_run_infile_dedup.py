"""AA-490 (follow-up AA-488 Gap 1) — the dry_run preview branch of GET /admin/ingest-s3
(admin_pipeline.py::ingest_s3()) now drops in-file duplicates (two rows in the SAME uploaded
file sharing normalize_group_key(src_name, provider), neither yet in the DB) the same way the
real Commit path (services/ingestion/handler.py::process_file()) already did since AA-488 PR-1
-- previously the preview showed both rows as "ready" and the drop was only discovered after
clicking Commit.

Covers:
  1. test_dry_run_flags_second_in_file_duplicate_for_review — 2 rows, identical
     src_name+provider, neither in DB -> row 1 ready, row 2 held (AA-1488) reason=duplicate_in_file
  2. test_dry_run_in_file_dedup_is_case_and_whitespace_insensitive — matches
     normalize_group_key's own normalization (lower + strip)
  3. test_dry_run_different_provider_not_flagged_as_duplicate — same src_name, different
     provider -> both ready (not a dedup key match)
  4. test_dry_run_db_duplicate_still_takes_correct_branch — a row matching an existing DB
     tour is still reason=duplicate_tour, not swallowed by the in-file check

AA-1415 (S314): a row of an existing tour is held for Duplicate Review (review_tours) and a row with an empty field is
saved with a warning (warning_tours); blocked_tours holds skipped rows only. More in test_aa1415_upload_preview.py.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.routers import admin_pipeline


@pytest.fixture(autouse=True)
def _no_jev_ingest_gates():
    """AA-690: ingest now asks Jev; these tests predate it and exercise other rules."""
    from services.ingestion import jev_gates

    async def none(rows, *a, **k):
        return [jev_gates.RowVerdict() for _ in rows]
    with patch.object(jev_gates, "assess_rows", new=none), patch.object(jev_gates, "assess_rows_standalone", new=none):
        yield


@pytest.fixture(autouse=True)
def _no_near_duplicate_rule():
    """AA-690 A0-2: the near-duplicate rule queries raw_tours per provider; these tests predate it."""
    from services.ingestion import near_duplicate

    async def none(self, row):
        return near_duplicate.NearDup()
    with patch.object(near_duplicate.Checker, "check", new=none), \
            patch.object(near_duplicate.Checker, "in_file", new=lambda self, row: near_duplicate.NearDup()):
        yield


def _make_request_and_pool(existing_hash_row=None, matches=None, sources_rows=None):
    """``matches``: normalized name -> the existing-tour row services/ingestion/tour_match.py returns (AA-1187)."""
    conn = AsyncMock()

    async def fetchrow(sql, *args):
        assert "file_hash" in sql
        return existing_hash_row

    async def fetch(sql, *args):
        if "FROM silver_aa_internal.raw_tours rt" in sql:       # AA-1491: every tour of that name, ranked in Python
            found = (matches or {}).get(args[1])
            return [found] if found else []
        return sources_rows or []                               # upload_history sources query

    conn.fetchrow = AsyncMock(side_effect=fetchrow)
    conn.fetch = AsyncMock(side_effect=fetch)
    pool = MagicMock()
    pool.acquire.return_value.__aenter__.return_value = conn
    pool.acquire.return_value.__aexit__.return_value = False
    request = MagicMock()
    request.app.state.pool = pool
    return request, conn


def _match(**kw):
    row = {"tour_id": "aa118700-0000-4000-8000-000000000001", "source_group_id": None, "src_name": "x",
           "provider": "Horizon Voyages", "country": "Vietnam", "same_provider": True, "live": True,
           "key_deleted_at": None}
    row.update(kw)
    return row


def _req(**kw):
    defaults = dict(s3_key="test.xlsx", dry_run=True, max_tours=500)
    defaults.update(kw)
    return admin_pipeline.IngestS3Request(**defaults)


@pytest.mark.asyncio
class TestAA490DryRunInFileDedup:
    async def _run(self, monkeypatch, records, existing_hash_row=None, matches=None):
        monkeypatch.setattr(admin_pipeline, "verify_admin_secret", lambda *a, **k: None)
        request, conn = _make_request_and_pool(existing_hash_row=existing_hash_row, matches=matches)

        mock_s3 = MagicMock()
        mock_parser_instance = MagicMock()
        mock_parser_instance.parse.return_value = records

        with patch.object(admin_pipeline, "_boto3") as mock_boto3, \
             patch("services.ingestion.excel_parser.ExcelParser", return_value=mock_parser_instance), \
             patch("tempfile.NamedTemporaryFile") as mock_tmp:
            mock_boto3.client.return_value = mock_s3
            mock_tmp.return_value.__enter__.return_value.name = "/tmp/aa490-test-fake.xlsx"
            with patch("builtins.open", MagicMock(return_value=MagicMock(
                __enter__=MagicMock(return_value=MagicMock(read=MagicMock(return_value=b"fake"))),
                __exit__=MagicMock(return_value=False),
            ))):
                result = await admin_pipeline.ingest_s3(_req(), request, x_admin_secret="x")
        return result

    async def test_dry_run_flags_second_in_file_duplicate_for_review(self, monkeypatch):
        records = [
            {"src_name": "Halong Bay Cruise", "provider": "Horizon Voyages",
             "country": "Vietnam", "duration": "3 days", "price_raw": "500", "src_itineraries": "Day 1 — Arrival"},
            {"src_name": "Halong Bay Cruise", "provider": "Horizon Voyages",
             "country": "Vietnam", "duration": "3 days", "price_raw": "500", "src_itineraries": "Day 1 — Arrival"},
        ]
        result = await self._run(monkeypatch, records)

        assert result["ready_count"] == 1
        assert (result["review_count"], result["blocked_count"]) == (1, 0)
        held = result["review_tours"][0]
        assert held["reason"] == "duplicate_in_file" and held["twice_in_file"] is True
        assert "same name" in held["message"].lower()

    async def test_dry_run_in_file_dedup_is_case_and_whitespace_insensitive(self, monkeypatch):
        records = [
            {"src_name": " Halong Bay Cruise ", "provider": "Horizon Voyages",
             "country": "Vietnam", "duration": "3 days", "price_raw": "500", "src_itineraries": "Day 1 — Arrival"},
            {"src_name": "halong bay cruise", "provider": "HORIZON VOYAGES",
             "country": "Vietnam", "duration": "3 days", "price_raw": "500", "src_itineraries": "Day 1 — Arrival"},
        ]
        result = await self._run(monkeypatch, records)

        assert result["ready_count"] == 1
        assert result["review_tours"][0]["reason"] == "duplicate_in_file"

    async def test_dry_run_different_provider_not_flagged_as_duplicate(self, monkeypatch):
        records = [
            {"src_name": "Halong Bay Cruise", "provider": "Horizon Voyages",
             "country": "Vietnam", "duration": "3 days", "price_raw": "500", "src_itineraries": "Day 1 — Arrival"},
            {"src_name": "Halong Bay Cruise", "provider": "Indochina Junks",
             "country": "Vietnam", "duration": "3 days", "price_raw": "500", "src_itineraries": "Day 1 — Arrival"},
        ]
        result = await self._run(monkeypatch, records)

        assert result["ready_count"] == 2
        assert result["blocked_count"] == 0

    async def test_dry_run_db_duplicate_still_takes_correct_branch(self, monkeypatch):
        records = [
            {"src_name": "Halong Bay Cruise", "provider": "Horizon Voyages",
             "country": "Vietnam", "duration": "3 days", "price_raw": "500", "src_itineraries": "Day 1 — Arrival"},
        ]
        found = {"halong bay cruise": _match(live=True, key_deleted_at=None)}
        result = await self._run(monkeypatch, records, matches=found)

        assert result["ready_count"] == 0
        assert (result["review_count"], result["blocked_count"]) == (1, 0)
        assert result["review_tours"][0]["reason"] == "duplicate_tour"
        assert result["review_tours"][0]["message"] == "This tour already exists in the system."

    async def test_dry_run_duplicate_of_a_deleted_tour_says_when_it_was_deleted(self, monkeypatch):
        """AA-986 L2 (Q6): the re-upload of a tour deleted at S0/A0 is announced with its date; Duplicate Review
        then offers Restore or Create a new tour."""
        from datetime import datetime, timezone
        records = [
            {"src_name": "Halong Bay Cruise", "provider": "Horizon Voyages",
             "country": "Vietnam", "duration": "3 days", "price_raw": "500", "src_itineraries": "Day 1 — Arrival"},
        ]
        found = {"halong bay cruise": _match(live=False,
                                             key_deleted_at=datetime(2026, 10, 20, 8, 0, tzinfo=timezone.utc))}
        result = await self._run(monkeypatch, records, matches=found)
        blocked = result["review_tours"][0]
        assert blocked["reason"] == "duplicate_tour"
        assert blocked["message"].startswith("This tour was deleted on 2026-10-20")
        assert "Restore" in blocked["message"] and blocked["deleted_at"].startswith("2026-10-20")


@pytest.mark.asyncio
async def test_dry_run_never_writes_jevs_country_guess(monkeypatch):
    """AA-990 (AA-490 parity): Commit never writes Jev's country guess (services/ingestion/handler.py), so the preview
    keeps the row's country None, reports it missing, and only notes the guess."""
    from services.ingestion import jev_gates

    async def guess(rows, *a, **k):
        return [jev_gates.RowVerdict(country="India") for _ in rows]
    records = [{"src_name": "Ladakh Trek", "provider": "Horizon Voyages", "country": None, "duration": "7 days",
                "price_raw": "900", "src_itineraries": "Day 1 — Leh"}]
    with patch.object(jev_gates, "assess_rows", new=guess):
        result = await TestAA490DryRunInFileDedup()._run(monkeypatch, records)

    assert (result["ready_count"], result["warning_count"], result["blocked_count"]) == (1, 1, 0)
    warning = result["warning_tours"][0]
    assert warning["country"] is None
    assert warning["reason"] == "missing_fields" and "country" in warning["missing_fields"]
    assert any("Jev suggests India" in n and "not written" in n for n in warning["jev_notes"])
    assert records[0]["country"] is None


@pytest.mark.asyncio
class TestAA1187PreviewMatchesLikeCommit:
    """AA-1187: the preview asks the same match as Commit (services/ingestion/tour_match.py), so a row with another
    Provider reads "already exists" only when Commit will send it to Duplicate Review, and an empty Itineraries says
    the row is skipped."""

    async def test_another_provider_reads_as_the_existing_tour_and_names_both_providers(self, monkeypatch):
        records = [{"src_name": "Zorvane Ridge Walk", "provider": "Quillon Trek Co", "country": "Laos",
                    "duration": "3 days", "price_raw": "500", "src_itineraries": "Day 1 — Arrive"}]
        found = {"zorvane ridge walk": _match(provider="Quillon Treks", same_provider=False, country="Laos")}
        result = await TestAA490DryRunInFileDedup()._run(monkeypatch, records, matches=found)
        (blocked,) = result["review_tours"]
        assert blocked["reason"] == "duplicate_tour" and result["ready_count"] == 0
        assert "another provider (Quillon Treks; this row: Quillon Trek Co)" in blocked["message"]
        assert "Duplicate Review will offer Merge (the provider changes only if you choose it) or Create a new tour" \
            in blocked["message"]
        assert blocked["matched_provider"] == "Quillon Treks"

    async def test_no_match_is_a_new_tour(self, monkeypatch):
        records = [{"src_name": "Velmora Lake Loop", "provider": "Brisk Paths", "country": "Cambodia",
                    "duration": "2 days", "price_raw": "300", "src_itineraries": "Day 1 — Lake"}]
        result = await TestAA490DryRunInFileDedup()._run(monkeypatch, records)
        assert result["ready_count"] == 1 and result["blocked_count"] == 0

    async def test_an_existing_tour_without_itineraries_is_told_it_will_be_skipped(self, monkeypatch):
        records = [
            {"src_name": "Zorvane Ridge Walk", "provider": "Quillon Treks", "country": "Laos",
             "duration": "3 days", "price_raw": "500", "src_itineraries": "  ", "inclusions": "Guide"},
            {"src_name": "Velmora Lake Loop", "provider": "Brisk Paths", "country": "Cambodia",
             "duration": "2 days", "price_raw": "300", "src_itineraries": None},
        ]
        found = {"zorvane ridge walk": _match()}
        result = await TestAA490DryRunInFileDedup()._run(monkeypatch, records, matches=found)
        first, second = result["blocked_tours"]
        assert first["reason"] == "empty_itinerary" and "matches an existing tour" in first["message"]
        assert "copy the tour's Itineraries" in first["message"]
        assert second["reason"] == "empty_itinerary" and "point of interest" in second["message"]


@pytest.fixture(autouse=True)
def _short_itineraries_are_enough(monkeypatch):
    """The rows here have one-line itineraries; the least number of words is tested in test_aa1490_row_checks.py."""
    monkeypatch.setattr("services.ingestion.policy.itinerary_min_words", lambda: 0)
