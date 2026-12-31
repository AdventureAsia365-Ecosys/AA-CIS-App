"""AA-1415 (S313) — services/ingestion/policy.py serves its SEEDED value only while the compiled defaults lack a key, so
SEEDED must equal the seed rows (CIS 546, CIS 547, AA-1307's limits, AA-1488's shares, AA-1490's checks, AA-1491's Duplicate Review) and shared/settings/compiled_defaults.json: a drift would make a checkout
without the key (or a reader that falls back) use another sheet backfill gate or request cap than the registry shows."""
import glob
import json
import os
import re

import pytest

from services.ingestion import policy as P

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SEED_RE = re.compile(r"--\s*settings-seed:begin.*?\$seed\$(.*?)\$seed\$.*?--\s*settings-seed:end", re.S)


def _seed_rows() -> dict:
    rows = {}
    for name in ("aa1415_upload_backfill_settings", "aa1415_sheet_reconcile_setting", "aa1307_upload_limit_settings",
                 "aa1488_near_duplicate_settings", "aa1490_import_check_settings",
                 "aa1491_duplicate_review_settings", "aa1494_import_undo_setting",
                 "aa1488_preview_keep_setting"):
        files = glob.glob(os.path.join(ROOT, "api", "migrations", f"*_{name}.sql"))
        assert len(files) == 1, files
        body = SEED_RE.search(open(files[0], encoding="utf-8").read())
        assert body is not None
        rows.update({r["key"]: r for r in json.loads(body.group(1))})
    return rows


def _compiled() -> dict:
    with open(os.path.join(ROOT, "shared", "settings", "compiled_defaults.json"), encoding="utf-8") as fh:
        return {d["key"]: d for d in json.load(fh)["definitions"]}


def test_seeded_values_equal_the_seed_rows():
    seed = _seed_rows()
    assert set(seed) == set(P.KEYS) == set(P.SEEDED)
    for key, value in P.SEEDED.items():
        assert seed[key]["default_value"] == value, key
        if isinstance(value, list):
            assert set(value) <= set(seed[key]["allowed_values"]), key
        else:
            assert seed[key]["min_value"] <= value <= seed[key]["max_value"], key


def test_seeded_values_equal_the_compiled_defaults():
    compiled = _compiled()
    for key, value in P.SEEDED.items():
        assert key in compiled, key
        assert compiled[key]["default_value"] == value, key


@pytest.mark.parametrize("reader,key", [
    ("header_scan_rows", P.HEADER_SCAN_ROWS_KEY),
    ("llm_column_map_min_ratio", P.LLM_COLUMN_MAP_MIN_PCT_KEY),
    ("backfill_min_score", P.BACKFILL_MIN_SCORE_KEY),
    ("backfill_max_items", P.BACKFILL_MAX_ITEMS_KEY),
    ("reconcile_min_score", P.RECONCILE_MIN_SCORE_KEY),
    ("upload_max_file_mb", P.MAX_FILE_MB_KEY),
    ("upload_default_tours", P.DEFAULT_TOURS_KEY),
    ("upload_max_tours", P.MAX_TOURS_KEY),
    ("near_duplicate_limits", P.NEAR_ITINERARY_MIN_KEY),
])
def test_a_reader_serves_the_seeded_value_when_the_key_is_unknown(monkeypatch, reader, key):
    from shared import settings

    def missing(k, *a, **kw):
        raise KeyError(k)

    served = getattr(P, reader)()
    monkeypatch.setattr(settings, "get", missing)
    assert getattr(P, reader)() == served


def test_readers_keep_their_bounds(monkeypatch):
    from shared import settings

    values = {P.HEADER_SCAN_ROWS_KEY: 0, P.LLM_COLUMN_MAP_MIN_PCT_KEY: 250, P.BACKFILL_MIN_SCORE_KEY: 0.9,
              P.BACKFILL_MAX_ITEMS_KEY: 0}
    monkeypatch.setattr(settings, "get", lambda k, *a, **kw: values[k])
    assert P.header_scan_rows() == 1
    assert P.llm_column_map_min_ratio() == 1.0
    assert P.backfill_min_score() == 0.9
    assert P.backfill_max_items() == 1
