#!/usr/bin/env python3
"""AA-1428 — how many active tours the "source has no details" day check would refuse. Read-only, $0.

Reads every active Master tour (gold_aa_internal.published_tours, master_status 'active', not deleted) with its raw
source, in a read-only session of the container's DATABASE_URL, and runs the functions validate runs:

  refused      tours with a written day that says the source has no details while the source describes that day
               (services/quality/day_source_claim.denied_days): tour id, name, the days and the words that matched.
  said_only    tours that say so of a day the source really leaves empty, or whose source has no day markers: the check
               passes them.
  lost_blocks  tours whose source has a day in more than one block, where the day plan kept the first block only before
               AA-1428: the days and the characters the writer did not see. Candidates for a regenerate.

One-off run in the CIS api container. The image has no scripts/, and before the PR is deployed it has neither module,
so make one file that carries them, then run that file with the ECS exec wrapper (orchestrator only):

  python3 -m scripts.aa1428.day_source_claim_report --bundle <out.py>

Output: one JSON line per listed tour, then the counts as the last line."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import types
from pathlib import Path
from typing import Any

MODULES = {
    "services.content_generation.day_parse": "services/content_generation/day_parse.py",
    "services.quality.day_source_claim": "services/quality/day_source_claim.py",
}
EMBEDDED: dict[str, str] = {}

ACTIVE_SQL = """
    SELECT pt.tour_id::text AS tour_id, pt.aa_name AS aa_name, rt.country AS country,
           pt.aa_itineraries AS written, rt.src_itineraries AS source
    FROM gold_aa_internal.published_tours pt
    JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
    WHERE pt.deleted_at IS NULL AND pt.master_status::text = 'active'
    ORDER BY rt.country, pt.aa_name
"""


def load_modules() -> tuple[Any, Any]:
    """(day_parse, day_source_claim): the embedded copies in a bundle, else the checkout's own."""
    import importlib

    for name, source in EMBEDDED.items():
        importlib.import_module(name.rsplit(".", 1)[0])     # the image's package, so the name resolves
        mod = types.ModuleType(name)
        sys.modules[name] = mod                              # before exec: dataclasses look their module up
        exec(compile(source, MODULES[name], "exec"), mod.__dict__)
    return tuple(importlib.import_module(name) for name in MODULES)


def lost_blocks(day_parse, source: str) -> list[dict]:
    """[{"day", "kept", "full"}]: characters of the first block (the plan before AA-1428) and of the whole day."""
    first: dict[int, str] = {}
    for a, b, text in day_parse.source_day_blocks(source):
        for n in range(a, b + 1):
            first.setdefault(n, text)
    return [{"day": d.day, "kept": len(first[d.day]), "full": len(d.text)}
            for d in day_parse.source_days(source) if d.text != first[d.day]]


def evaluate(rows: list[dict], modules: tuple[Any, Any]) -> tuple[list[dict], dict]:
    """(one line per listed tour, the counts)."""
    day_parse, claim = modules
    lines = []
    for row in rows:
        source, written = row["source"] or "", row["written"] or ""
        head = {"tour_id": row["tour_id"], "country": row["country"], "name": row["aa_name"]}
        denied = claim.denied_days(source, written)
        said = claim.denies_source(written)
        if denied:
            lines.append({"list": "refused", **head, "days": denied})
        elif said:
            lines.append({"list": "said_only", **head, "quote": said})
        lost = lost_blocks(day_parse, source)
        if lost:
            lines.append({"list": "lost_blocks", **head, "days": lost})
    counts = {"active_tours": len(rows),
              **{k: sum(1 for x in lines if x["list"] == k) for k in ("refused", "said_only", "lost_blocks")}}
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
    if argv:
        print(__doc__)
        return 2
    sys.path.insert(0, "/app" if os.path.isdir("/app/services") else os.getcwd())
    lines, counts = evaluate(asyncio.run(fetch()), load_modules())
    for line in lines:
        print(json.dumps(line, ensure_ascii=False))
    print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
