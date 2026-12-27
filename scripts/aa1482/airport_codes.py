"""AA-1482 — rebuild services/content_workspace/airport_codes.csv from the public OurAirports file (no network here).

    curl -sSfL https://davidmegginson.github.io/ourairports-data/airports.csv -o /tmp/airports.csv
    python scripts/aa1482/airport_codes.py /tmp/airports.csv

Source: OurAirports (public domain). Kept: airports in Asia with a scheduled service and an IATA code. An IATA location
code is the code Amadeus uses for the same airport. Columns: code, country (ISO2), city, name.
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "services" / "content_workspace" / "airport_codes.csv"
TYPES = ("large_airport", "medium_airport", "small_airport")


def rows(source: Path) -> list[tuple[str, str, str, str]]:
    with source.open(encoding="utf-8", newline="") as f:
        kept = {(r["iata_code"], r["iso_country"], " ".join(r["municipality"].split()), " ".join(r["name"].split()))
                for r in csv.DictReader(f)
                if r["continent"] == "AS" and r["scheduled_service"] == "yes" and r["type"] in TYPES
                and re.fullmatch(r"[A-Z]{3}", r["iata_code"] or "")}
    return sorted(kept, key=lambda r: (r[1], r[0], r[3]))


if __name__ == "__main__":
    found = rows(Path(sys.argv[1]))
    with OUT.open("w", encoding="utf-8", newline="") as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerow(("code", "country", "city", "name"))
        w.writerows(found)
    print(f"{len(found)} airports written to {OUT}")
