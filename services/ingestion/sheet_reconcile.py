"""AA-1415 — reconcile the content team's tour sheets with the tours in CIS, per country. Pure functions (no database,
no network): the admin page (api/services/sheet_reconcile_view.py) and the offline command
(scripts/aa1415/sheets_reconcile.py) share this one matcher. Moved here from the root repo tools/content in S314.

Inputs:
  sheets  the sheet tour records (schema ``aa1415.sheets.v1``): one record per tour, block itineraries already folded,
          with key, country / countries, title (+ aliases), days, itinerary day count, field presence, the removal flag
          and the source (file, tab, row); plus the team's overlap pairs.
  cis     the CIS tours (schema ``aa1415.cis.v1``): one record per silver_aa_internal.raw_tours row, flags only, no
          source text.

Which tours are compared (``country_set``): a sheet tour meets every CIS tour whose country is the sheet row's own
country OR any of its ``countries``. A row of the Sri Lanka file that names only the Maldives was loaded under the
file's country, so both have to count (S313: 8 such tours read as missing).

Matching never relies on an exact string alone: title similarity over the title and its aliases (normalised: accents,
case, punctuation, "&", the "N days / N nights" part and a "(Guided)" suffix removed; equal, prefix, token overlap,
sequence ratio), plus the day count and the country. Assignment is one-to-one, best score first, active CIS tours first,
then retired ones, then trashed ones, so a tour that only lives in the trash or was retired shows as such.

CIS state of a tour (``cis_state``): "trashed" (deleted, or source / master trashed), "superseded" (older source
version, left out), "retired" (lifecycle_stage retired, or the master set to inactive: off sale, not in the trash) or
"active". An active tour whose lifecycle_stage is phasing_out stays active (still sold) and carries phasing_out=true.

The two score limits are admin settings (services/ingestion/policy.py): the lowest score that counts as the same tour,
and the score a pair needs to be sure (the sheet backfill's own gate).
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any, Iterable, Optional

from shared import countries

SHEETS_SCHEMA = "aa1415.sheets.v1"
CIS_SCHEMA = "aa1415.cis.v1"
COMPARED_FIELDS = ("highlights", "inclusions", "exclusions", "best_time_to_go", "price_text")
CIS_FLAG = {"highlights": "has_highlights", "inclusions": "has_inclusions", "exclusions": "has_exclusions",
            "best_time_to_go": "has_best_time", "price_text": "has_price"}
CIS_STATES = ("active", "retired", "trashed")   # assignment order; superseded rows are left out
# The parts of a match score (they add up to 1): the title, the day count, the same primary country.
W_TITLE, W_DAYS, W_COUNTRY = 0.80, 0.15, 0.05   # technical-constant: the score formula, not a limit

_DURATION = re.compile(
    r"\b\d+\s*-?\s*(?:days?|nights?|d|n|hours?|hrs?)\b(?:\s*[/&,]\s*\d+\s*-?\s*(?:days?|nights?|d|n)\b)?", re.I)
_SUFFIX = re.compile(r"\((?:guided|private|\d{4})\)", re.I)
_ZERO_WIDTH = "​"


class InputError(ValueError):
    """An input that does not have the expected schema."""


# ---------------------------------------------------------------- normalising

@lru_cache(maxsize=16384)
def norm_title(title: Optional[str], strip_duration: bool = False) -> str:
    """Lower case, no accents, '&' -> 'and', punctuation to spaces; optionally without the duration part."""
    t = unicodedata.normalize("NFKD", title or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace(_ZERO_WIDTH, "").replace("&", " and ").lower()
    t = _SUFFIX.sub(" ", t)
    if strip_duration:
        t = _DURATION.sub(" ", t)
        t = re.sub(r"\b(?:day tour|day trip)\b", " daytour ", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


def country_code(name: Optional[str], iso2: Optional[str] = None) -> Optional[str]:
    if iso2 and iso2.strip():
        return iso2.strip().upper()
    found = countries.resolve(" ".join(str(name).replace("_", " ").split())) if name else None
    return found.iso2 if found else None


def country_set(sheet: dict) -> set[str]:
    """The countries a sheet tour is looked for in: its own country and every country it names."""
    names = [sheet.get("country"), *(sheet.get("countries") or [])]
    return {c for c in (country_code(n) for n in names) if c}


_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
_NUM = r"(\d{1,2}|" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")"
_DAY_HEAD = re.compile(
    r"(?:^|\n)[\s*#>\-•|]*days?\s*" + _NUM + r"(?:\s*(?:-|–|—|to|&|and|\+)\s*" + _NUM + r")?", re.I)
_LONGEST_RANGE = 30   # technical-constant: "Days 5-6" is a range, "Day 3 - 2027 ..." is not


def _number(token: str) -> int:
    token = token.lower()
    return int(token) if token.isdigit() else _WORDS[token]


def itinerary_day_count(text: Optional[str]) -> int:
    """Distinct day numbers covered by 'Day N' / 'Days N-M' / 'DAY 01 |' / 'Day One' headings (a range counts every day
    in it): the same count the sheet records carry."""
    days: set[int] = set()
    for m in _DAY_HEAD.finditer(text or ""):
        first, last = _number(m.group(1)), _number(m.group(2)) if m.group(2) else None
        if last is not None and first < last <= first + _LONGEST_RANGE:
            days.update(range(first, last + 1))
        else:
            days.add(first)
    days.discard(0)
    return len(days)


def days_from_duration(text: Optional[str]) -> Optional[int]:
    """'5 Days / 4 Nights' -> 5, '4 nights' -> 5, 'Half-day' -> 1, '7' -> 7; None when it names no length."""
    t = str(text or "").lower()
    if m := re.search(r"(\d+)\s*-?\s*(?:days?|d\b|ngày)", t):
        return int(m.group(1))
    if m := re.search(r"(\d+)\s*-?\s*nights?", t):
        return int(m.group(1)) + 1
    if re.search(r"\b(hours?|hrs?|half[- ]day|full[- ]day)\b", t):
        return 1
    m = re.fullmatch(r"\s*(\d+)\s*", t)
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- scoring

def _similar(a: str, c: str, floor: float) -> float:
    """The larger of token overlap and sequence ratio. The ratio is only computed when its cheap upper bounds can still
    beat ``floor`` (thousands of pairs per report), so below ``floor`` the value is a lower bound."""
    ta, tc = set(a.split()), set(c.split())
    overlap = len(ta & tc) / max(1, len(ta | tc))
    matcher = SequenceMatcher(None, a, c)
    need = max(overlap, floor)
    if matcher.real_quick_ratio() < need or matcher.quick_ratio() < need:
        return round(overlap, 3)
    return round(max(matcher.ratio(), overlap), 3)


def title_score(sheet_titles: Iterable[Optional[str]], cis_title: str, floor: float = 0.0) -> tuple[float, str]:
    """Best similarity of any sheet title or alias with the CIS title, and how it matched."""
    c, cd = norm_title(cis_title), norm_title(cis_title, True)
    best, how = 0.0, "none"
    for i, raw in enumerate(t for t in sheet_titles if t):
        a, ad = norm_title(raw), norm_title(raw, True)
        if not a:
            continue
        if a == c:
            return (1.0, "exact") if i == 0 else (0.99, "exact_alias")
        if ad and ad == cd:
            if best < 0.97:
                best, how = 0.97, "equal_without_duration"
            continue
        sa, sc = (ad or a).split(), (cd or c).split()
        short, long_ = (sc, sa) if len(sc) <= len(sa) else (sa, sc)
        if len(short) >= 2 and long_[: len(short)] == short and best < 0.85:
            best, how = 0.85, "prefix"
        s = _similar(ad or a, cd or c, max(best, floor))
        if s > best:
            best, how = s, "similar"
    return best, how


def _rest_score(sheet: dict, cis: dict) -> float:
    """The part of the score that is not the title: days (equal 1, one side unknown 0.5, different 0) and country."""
    sd, cd = sheet.get("days"), cis.get("days")
    days = 0.5 if (sd is None or cd is None) else (1.0 if int(sd) == int(cd) else 0.0)
    return W_DAYS * days + W_COUNTRY * (1.0 if sheet.get("_cc") == cis.get("_cc") else 0.0)


def match_score(sheet: dict, cis: dict, min_score: float = 0.0) -> tuple[float, str]:
    """0..1: 80 % title, 15 % days, 5 % same primary country (exact at or above ``min_score``)."""
    rest = _rest_score(sheet, cis)
    floor = max(0.0, (min_score - rest) / W_TITLE - 0.001)
    ts, how = title_score([sheet.get("title"), *(sheet.get("aliases") or [])], cis.get("title") or "", floor)
    return round(W_TITLE * ts + rest, 4), how


# ---------------------------------------------------------------- loading

def prepare_sheets(doc: Any) -> dict:
    """The sheet document checked and indexed (``_cc`` / ``_ccs`` per tour); InputError when it is not one."""
    if not isinstance(doc, dict) or doc.get("schema") != SHEETS_SCHEMA:
        found = doc.get("schema") if isinstance(doc, dict) else type(doc).__name__
        raise InputError(f"sheet records: schema {found!r}, expected {SHEETS_SCHEMA!r}")
    for i, t in enumerate(doc.get("tours") or []):
        for k in ("key", "country", "title"):
            if not t.get(k):
                raise InputError(f"sheet records: tour #{i} has no {k}")
        t["_cc"] = country_code(t["country"])
        t["_ccs"] = country_set(t)
    keys = Counter(t["key"] for t in doc.get("tours") or [])
    if dup := [k for k, n in keys.items() if n > 1]:
        raise InputError(f"sheet records: duplicate key {dup[:3]}")
    return doc


def cis_state(t: dict) -> str:
    """trashed, superseded, retired or active (see the module doc)."""
    if t.get("deleted") or t.get("source_status") == "trashed" or t.get("master_status") == "trashed":
        return "trashed"
    if t.get("source_status") == "superseded":
        return "superseded"
    if t.get("lifecycle_stage") == "retired" or t.get("master_status") == "inactive":
        return "retired"
    return "active"


def prepare_cis(doc: Any) -> dict:
    """The CIS document checked and indexed (``_cc`` / ``_state`` / ``_phasing_out`` per tour)."""
    if not isinstance(doc, dict) or doc.get("schema") != CIS_SCHEMA:
        found = doc.get("schema") if isinstance(doc, dict) else type(doc).__name__
        raise InputError(f"CIS tours: schema {found!r}, expected {CIS_SCHEMA!r}")
    ids = Counter(t.get("tour_id") for t in doc["tours"])
    if dup := [k for k, n in ids.items() if n > 1 or not k]:
        raise InputError(f"CIS tours: duplicate or empty tour_id {dup[:3]}")
    for t in doc["tours"]:
        t["_cc"] = country_code(t.get("country"), t.get("country_iso2"))
        t["_state"] = cis_state(t)
        t["_phasing_out"] = t["_state"] == "active" and t.get("lifecycle_stage") == "phasing_out"
    return doc


# ---------------------------------------------------------------- reconcile

def _by_country(tours: Iterable[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for c in tours:
        if c["_cc"]:
            out[c["_cc"]].append(c)
    return out


def _assign(sheet_tours: list[dict], cis_tours: list[dict], min_score: float, taken_sheet: set, taken_cis: set):
    """Greedy one-to-one assignment, best score first; ties broken by keys so the result is stable."""
    pool = _by_country(cis_tours)
    cands = []
    for s in sheet_tours:
        if s["key"] in taken_sheet:
            continue
        for c in (c for cc in s["_ccs"] for c in pool.get(cc, ())):
            score, how = match_score(s, c, min_score)
            if score >= min_score:
                cands.append((-score, s["country"], s["key"], c["tour_id"], how))
    cands.sort()
    out = []
    for neg, _country, skey, cid, how in cands:
        if skey in taken_sheet or cid in taken_cis:
            continue
        taken_sheet.add(skey)
        taken_cis.add(cid)
        out.append((skey, cid, -neg, how))
    return out


def _closest(sheet: dict, pool: dict[str, list[dict]]) -> tuple[Optional[dict], float]:
    """The most similar live CIS tour of the sheet tour's countries, matched to another row or not, and its score."""
    best, best_score = None, 0.0
    for c in sorted((c for cc in sheet["_ccs"] for c in pool.get(cc, ())), key=lambda c: c["tour_id"]):
        score, _how = match_score(sheet, c, best_score)
        if score > best_score:
            best, best_score = c, score
    return best, best_score


def diff_items(s: dict, c: dict) -> list[dict]:
    """The differences of a matched pair, each {field, kind, sheet, cis}: kind ``differs``, ``sheet_only`` (CIS lost the
    field), ``cis_only`` or ``no_day_headings`` (CIS has an itinerary whose days cannot be counted)."""
    out = []

    def add(field: str, kind: str, sheet: Any = None, cis: Any = None) -> None:
        out.append({"field": field, "kind": kind, "sheet": sheet, "cis": cis})

    titles = {norm_title(t, True) for t in [s.get("title"), *(s.get("aliases") or [])]}
    if norm_title(c.get("title"), True) not in titles:
        add("title", "differs")
    if s.get("days") is not None and c.get("days") is not None and int(s["days"]) != int(c["days"]):
        add("days", "differs", int(s["days"]), int(c["days"]))
    si, ci = s.get("itinerary_day_count") or 0, c.get("itinerary_day_count") or 0
    if si and ci and si != ci:
        add("itinerary_days", "differs", si, ci)
    elif si and not ci:
        # An export without has_itinerary (older shape) cannot tell an empty itinerary from one without day headings.
        if c.get("has_itinerary") is False:
            add("itinerary", "sheet_only")
        else:
            add("itinerary_days", "no_day_headings", si)
    fields = s.get("fields") or {}
    for f in COMPARED_FIELDS:
        in_sheet, in_cis = bool(fields.get(f) or s.get(f)), bool(c.get(CIS_FLAG[f]))
        if in_sheet != in_cis:
            add(f, "sheet_only" if in_sheet else "cis_only")
    return out


def diff_text(d: dict) -> str:
    """One difference in words, as the command's CSV and Markdown print it."""
    name = d["field"].replace("itinerary_days", "itinerary days")
    if d["kind"] in ("sheet_only", "cis_only"):
        return f"{name}: {'sheet' if d['kind'] == 'sheet_only' else 'CIS'} only"
    if d["kind"] == "no_day_headings":
        return f"{name}: sheet {d['sheet']} / CIS no day headings"
    return name if d["sheet"] is None else f"{name}: sheet {d['sheet']} / CIS {d['cis']}"


def field_diffs(s: dict, c: dict) -> list[str]:
    return [diff_text(d) for d in diff_items(s, c)]


def _missing_row(s: dict, pool: dict[str, list[dict]], taken_c: set) -> dict:
    closest, score = _closest(s, pool)
    return dict(country=s["country"], sheet_key=s["key"], sheet_title=s["title"], days=s.get("days"),
                countries=s.get("countries"), line=s.get("line"), source=s.get("source"),
                has_itinerary=bool(s.get("itinerary_day_count")), removal=bool(s.get("removal")),
                closest=None if closest is None else dict(
                    cis_tour_id=closest["tour_id"], cis_title=closest.get("title"), score=score,
                    matched=closest["tour_id"] in taken_c))


def _removal_rows(stours: list[dict], mstate: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    active, phasing = [], []
    for s in stours:
        m = mstate.get(s["key"]) if s.get("removal") else None
        if m and m["cis_state"] == "active":
            (phasing if m["phasing_out"] else active).append(dict(
                country=s["country"], sheet_key=s["key"], title=s["title"], cis_tour_id=m["cis_tour_id"],
                published=m["published"]))
    return active, phasing


def _overlaps_live(pairs: list[dict], mstate: dict[str, dict]) -> list[dict]:
    out = []
    for p in pairs:
        ma, mb = mstate.get(p.get("a")), mstate.get(p.get("b"))
        if ma and mb and ma["cis_state"] == mb["cis_state"] == "active":
            out.append(dict(country=p.get("country"), a=p["a"], b=p["b"], kind=p.get("kind"),
                            a_cis=ma["cis_tour_id"], b_cis=mb["cis_tour_id"],
                            both_published=ma["published"] and mb["published"],
                            phasing_out=ma["phasing_out"] or mb["phasing_out"]))
    return out


def _country_counts(country: str, res: dict, stours: list[dict], ctours: list[dict]) -> dict:
    cc = country_code(country)

    def here(name: Optional[str], code: Optional[str]) -> bool:
        return (name or "(none)") == country or bool(cc and code == cc)

    states = Counter(c["_state"] for c in ctours if here(c.get("country"), c["_cc"]))
    mt = [m for m in res["matched"] if m["country"] == country]
    m_states = Counter(m["cis_state"] for m in mt)
    return dict(
        country=country,
        sheet_tours=sum(1 for s in stours if s["country"] == country),
        cis_active=states["active"],
        cis_phasing_out=sum(1 for c in ctours if c["_phasing_out"] and here(c.get("country"), c["_cc"])),
        cis_retired=states["retired"],
        cis_trashed=states["trashed"],
        matched_active=m_states["active"],
        matched_retired_only=m_states["retired"],
        matched_trash_only=m_states["trashed"],
        missing_in_cis=sum(1 for m in res["missing_in_cis"] if m["country"] == country),
        cis_not_in_sheets=sum(1 for c in res["cis_not_in_sheets"] if c["cis_state"] == "active"
                              and here(c["cis_country"], country_code(c["cis_country"]))),
        low_confidence=sum(1 for m in mt if m["confidence"] == "low"),
        differing=sum(1 for m in mt if m["diffs"]),
        removal_still_active=sum(1 for r in res["removal_still_active"] if r["country"] == country),
        removal_phasing_out=sum(1 for r in res["removal_phasing_out"] if r["country"] == country),
    )


def reconcile(sheets: dict, cis: dict, min_score: float, high_score: float) -> dict:
    """The full comparison (schema ``aa1415.reconcile.v1``) of two prepared documents."""
    stours = sheets.get("tours") or []
    ctours = [c for c in cis["tours"] if c["_state"] != "superseded"]
    by_key = {s["key"]: s for s in stours}
    by_id = {c["tour_id"]: c for c in ctours}
    taken_s: set = set()
    taken_c: set = set()
    pairs = []
    for state in CIS_STATES:
        group = [c for c in ctours if c["_state"] == state]
        pairs += [(*p, state) for p in _assign(stours, group, min_score, taken_s, taken_c)]

    matched = []
    for skey, cid, score, how, state in sorted(pairs, key=lambda p: (by_key[p[0]]["country"], p[0])):
        s, c = by_key[skey], by_id[cid]
        items = diff_items(s, c)
        matched.append(dict(
            country=s["country"], sheet_key=skey, sheet_title=s["title"], days=s.get("days"), cis_tour_id=cid,
            cis_title=c.get("title"), cis_country=c.get("country"), cis_state=state, phasing_out=c["_phasing_out"],
            published=bool(c.get("published")), lifecycle_stage=c.get("lifecycle_stage"),
            master_status=c.get("master_status"), pipeline_status=c.get("pipeline_status"), score=score, how=how,
            confidence="high" if score >= high_score else "low", diffs=[diff_text(d) for d in items],
            diff_items=items,
            removal=bool(s.get("removal")), source=s.get("source")))
    active_pool = _by_country(c for c in ctours if c["_state"] == "active")
    mstate = {m["sheet_key"]: m for m in matched}
    removal_active, removal_phasing = _removal_rows(stours, mstate)
    res = dict(
        schema="aa1415.reconcile.v1", min_score=min_score, high_score=high_score, matched=matched,
        missing_in_cis=[_missing_row(s, active_pool, taken_c) for s in stours if s["key"] not in taken_s],
        cis_not_in_sheets=[dict(
            cis_country=c.get("country"), cis_tour_id=c["tour_id"], cis_title=c.get("title"), cis_state=c["_state"],
            phasing_out=c["_phasing_out"], published=bool(c.get("published")),
            lifecycle_stage=c.get("lifecycle_stage"), master_status=c.get("master_status"), days=c.get("days"),
            source_file=c.get("source_file"), entry_origin=c.get("entry_origin"))
            for c in ctours if c["tour_id"] not in taken_c],
        removal_still_active=removal_active, removal_phasing_out=removal_phasing,
        overlap_pairs_live=_overlaps_live(sheets.get("overlap_pairs") or [], mstate), field_loss=_field_loss(matched))
    names = sorted({s["country"] for s in stours} | {c.get("country") or "(none)" for c in ctours})
    res["per_country"] = [_country_counts(n, res, stours, ctours) for n in names]
    res["totals"] = _totals(res["per_country"])
    return res


def _totals(rows: list[dict]) -> dict:
    return {k: sum(r[k] for r in rows) for k in rows[0] if k != "country"} if rows else {}


def _field_loss(matched: list[dict]) -> dict:
    out: dict = defaultdict(Counter)
    for m in matched:
        for d in m["diffs"]:
            key = d.split(":")[0]
            tag = "sheet only" if "sheet only" in d else ("CIS only" if "CIS only" in d else "differs")
            out[m["country"]][f"{key} ({tag})"] += 1
    return {k: dict(sorted(v.items())) for k, v in sorted(out.items())}


# ---------------------------------------------------------------- the admin report

def _matched_reason(m: dict) -> str:
    """Why a sheet tour that has a CIS tour needs a look (or ``match``)."""
    if m["cis_state"] != "active":
        return "cis_trashed" if m["cis_state"] == "trashed" else "cis_retired"
    if m["removal"]:
        return "removal_phasing_out" if m["phasing_out"] else "removal_still_active"
    if m["confidence"] == "low":
        return "low_confidence"
    return "fields_differ" if m["diffs"] else "match"


def _missing_reason(m: dict, min_score: float, high_score: float) -> str:
    """Why a sheet tour has no CIS tour. A taken CIS tour explains a duplicate row only when the score makes the pair
    sure; below that the sheet row can be another tour with a similar name, so a person checks it."""
    if not m["has_itinerary"]:
        return "no_itinerary"
    if m["closest"] is None:
        return "no_tour_in_country"
    if not m["closest"]["matched"] or m["closest"]["score"] < min_score:
        return "no_similar_tour"
    return "closest_taken" if m["closest"]["score"] >= high_score else "similar_taken"


def _source(src: Optional[dict]) -> dict:
    """File name, tab and row only: never the file id."""
    src = src or {}
    return {"file": src.get("file"), "tab": src.get("tab"), "row": src.get("row")}


def report(res: dict) -> dict:
    """What the admin page shows: the counts of every country that has a sheet, and one row per sheet tour and per live
    CIS tour no sheet row matches, each with a status and a reason code (the page holds the words, EN and VI).

    ``matched`` + ``off_sale`` + ``missing`` = ``in_sheets``; ``removal_active`` counts matched tours too."""
    per_country, without = [], []
    for r in res["per_country"]:
        if not r["sheet_tours"]:
            if r["cis_active"]:
                without.append({"country": r["country"], "cis_active": r["cis_active"]})
            continue
        per_country.append({
            "country": r["country"], "in_sheets": r["sheet_tours"], "in_cis": r["cis_active"],
            "matched": r["matched_active"], "off_sale": r["matched_retired_only"] + r["matched_trash_only"],
            "missing": r["missing_in_cis"], "cis_only": r["cis_not_in_sheets"], "differing": r["differing"],
            "low_confidence": r["low_confidence"], "removal_active": r["removal_still_active"],
            "removal_phasing_out": r["removal_phasing_out"]})
    rows = []
    for m in res["matched"]:
        rows.append({
            "id": m["sheet_key"], "status": "matched" if m["cis_state"] == "active" else "off_sale",
            "reason": _matched_reason(m), "country": m["country"], "sheet_key": m["sheet_key"],
            "sheet_title": m["sheet_title"], "days": m["days"], "cis_tour_id": m["cis_tour_id"],
            "cis_title": m["cis_title"], "score": m["score"], "diffs": m["diff_items"], **_source(m["source"])})
    for m in res["missing_in_cis"]:
        reason = _missing_reason(m, res["min_score"], res["high_score"])
        near = {} if reason == "no_itinerary" else (m["closest"] or {})   # the closest tour explains the other reasons
        rows.append({
            "id": m["sheet_key"], "status": "missing", "reason": reason,
            "country": m["country"], "sheet_key": m["sheet_key"], "sheet_title": m["sheet_title"], "days": m["days"],
            "cis_tour_id": near.get("cis_tour_id"), "cis_title": near.get("cis_title"), "score": near.get("score"),
            "diffs": [], **_source(m["source"])})
    codes = {country_code(r["country"]): r["country"] for r in per_country}
    for c in res["cis_not_in_sheets"]:
        country = codes.get(country_code(c["cis_country"]))
        if c["cis_state"] != "active" or country is None:
            continue
        rows.append({
            "id": c["cis_tour_id"], "status": "cis_only", "reason": "no_sheet_row", "country": country,
            "sheet_key": None, "sheet_title": None, "days": c["days"], "cis_tour_id": c["cis_tour_id"],
            "cis_title": c["cis_title"], "score": None, "diffs": [], **_source(None)})
    order = {"missing": 0, "off_sale": 1, "cis_only": 2, "matched": 3}
    rows.sort(key=lambda r: (r["reason"] != "removal_still_active", order[r["status"]], r["country"], r["id"]))
    return {"min_score": res["min_score"], "high_score": res["high_score"], "per_country": per_country,
            "totals": _totals(per_country), "countries_without_sheet": without, "rows": rows}
