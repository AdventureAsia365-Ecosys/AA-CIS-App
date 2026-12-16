#!/usr/bin/env python3
"""AA-1428 slice 2 — the active tours the two copy guards would send back, and how big each repair is. Read-only, $0.

Reads every active Master tour (gold_aa_internal.published_tours, master_status 'active', not deleted) with its raw
source, in a read-only session of the container's DATABASE_URL, and runs the functions validate runs:

  source_wording  the page names the text it was written from (services/quality/source_wording.find): refused on the
                  next run (FORBIDDEN_WORD)
  meal_promise    the page promises a meal the price leaves out (services/quality/meal_promise.promised_meals): one
                  redraft on the next run, then a recorded warning

It changes nothing: a live tour stays live. One-off run in the CIS api container, orchestrator only. The image has no
scripts/, and before the deploy it has neither module, so make one file that carries them and run that file:

  python3 -m scripts.aa1428.copy_guards_report --bundle <out.py>

``--jsonl <file>`` reads exported rows instead of the database. Output: one JSON line per tour to repair (the sentences
per field), then the counts as the last line."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import types
from pathlib import Path
from typing import Any

MODULES = {
    "services.quality.source_wording": "services/quality/source_wording.py",
    "services.quality.meal_promise": "services/quality/meal_promise.py",
}
EMBEDDED: dict[str, str] = {}

ACTIVE_SQL = """
    SELECT pt.tour_id::text AS tour_id, rt.country AS country, pt.aa_name, pt.aa_subtitle, pt.aa_summary,
           pt.aa_description, pt.aa_highlights::text AS aa_highlights, pt.aa_itineraries, pt.mobile_card_text,
           pt.seo_title, pt.seo_meta, rt.src_summary, rt.src_description, rt.src_highlights::text AS src_highlights,
           rt.src_itineraries, rt.inclusions, rt.exclusions
    FROM gold_aa_internal.published_tours pt
    JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
    WHERE pt.deleted_at IS NULL AND pt.master_status::text = 'active'
    ORDER BY rt.country, pt.aa_name
"""
PAGE = ("name", "subtitle", "summary", "description", "highlights", "itineraries")
SEO = ("mobile_card_text", "seo_title", "seo_meta")


def load_modules() -> tuple[Any, Any]:
    """(source_wording, meal_promise): the embedded copies in a bundle, else the checkout's own."""
    import importlib

    for name, source in EMBEDDED.items():
        importlib.import_module(name.rsplit(".", 1)[0])     # the image's package, so the name resolves
        mod = types.ModuleType(name)
        sys.modules[name] = mod
        exec(compile(source, MODULES[name], "exec"), mod.__dict__)
    return tuple(importlib.import_module(name) for name in MODULES)


def _items(value: Any) -> Any:
    """A highlights column as a list (it arrives as JSON text), else the value as it is."""
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return value
    return parsed if isinstance(parsed, list) else value


def page_of(row: dict) -> dict:
    page = {f: row.get(f"aa_{f}") for f in PAGE} | {f: row.get(f) for f in SEO}
    return page | {"highlights": _items(page["highlights"])}


def tour_of(row: dict) -> dict:
    return {"summary": row.get("src_summary"), "description": row.get("src_description"),
            "highlights": _items(row.get("src_highlights")), "itineraries": row.get("src_itineraries"),
            "inclusions": row.get("inclusions"), "exclusions": row.get("exclusions")}


def evaluate(rows: list[dict], modules: tuple[Any, Any]) -> tuple[list[dict], dict]:
    """(one line per tour to repair, the counts)."""
    wording, meals = modules
    lines = []
    counts = {"active_tours": len(rows), "to_repair": 0, "source_wording": 0, "source_wording_sentences": 0,
              "meal_promise": 0, "meals_left_out_of_the_tour": 0}
    for row in rows:
        page, tour = page_of(row), tour_of(row)
        named, promised = wording.find(page), meals.promised_meals(tour, page)
        counts["meals_left_out_of_the_tour"] += bool(meals.excluded_meals(tour))
        counts["source_wording"] += bool(named)
        counts["source_wording_sentences"] += len(named)
        counts["meal_promise"] += bool(promised)
        if named or promised:
            counts["to_repair"] += 1
            lines.append({"tour_id": row["tour_id"], "country": row.get("country") or row.get("country_iso2"),
                          "name": row["aa_name"], "source_wording": named, "meal_promise": promised})
    return lines, counts


def bundle(out: str) -> None:
    """Write this script with the two modules inside it: one file that runs on an image without them."""
    root = Path(__file__).resolve().parents[2]
    embedded = {name: (root / path).read_text(encoding="utf-8") for name, path in MODULES.items()}
    marker = "EMBEDDED: dict[str, str] = {}\n"
    head, _sep, tail = Path(__file__).read_text(encoding="utf-8").partition(marker)
    Path(out).write_text(f"{head}EMBEDDED: dict[str, str] = {embedded!r}\n{tail}", encoding="utf-8")


async def fetch() -> list[dict]:
    import asyncpg

    conn = await asyncpg.connect(os.environ["DATABASE_URL"], ssl="require", server_settings={
        "application_name": "cis-exec", "default_transaction_read_only": "on"})
    try:
        return [dict(r) for r in await conn.fetch(ACTIVE_SQL)]
    finally:
        await conn.close()


def main(argv: list[str]) -> int:
    if argv[:1] == ["--bundle"] and len(argv) == 2:
        bundle(argv[1])
        print(argv[1])
        return 0
    if argv and not (argv[0] == "--jsonl" and len(argv) == 2):
        print(__doc__)
        return 2
    sys.path.insert(0, "/app" if os.path.isdir("/app/services") else os.getcwd())
    rows = ([json.loads(x) for x in Path(argv[1]).read_text(encoding="utf-8").splitlines() if x.startswith("{")]
            if argv else asyncio.run(fetch()))
    lines, counts = evaluate(rows, load_modules())
    for line in lines:
        print(json.dumps(line, ensure_ascii=False))
    print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
