"""AA-1495 — what a refused lookup keeps of its evidence, in `geo.place_name.last_error` after the reason word.

    unconfirmed_by_geocoder:v=aa1495.1;rt=4f1c09ab22;stops=1;anchored=0;hint=22.18 75.59;
        seen=Velmora city off_route 734km hint 1km

`v` the rule that refused it, `rt` a hash of the route stops it was checked against, `stops` how many there were,
`anchored` whether the use day's own night was one of them, `hint` the model's point (kept as evidence only, never as a
place's point), `at` the point refused because it is too far from that hint (reason `hint_conflict`), `seen` what the
map search returned and why each was refused. A strict rule's `strict=…` stays first.
services/places/relookup.py reads `v` and `rt` (the same question is not paid twice); services/places/validity.py puts
it in words for Places > To fix. Pure."""
from __future__ import annotations

import hashlib
import re
from typing import Iterable, Optional

RULE_VERSION = "aa1495.1"      # raise it when a rule change can answer a name that was refused before
MAX_SEEN = 3      # technical-constant: what fits the 500 characters of last_error beside the rest
NON_PLACE = "non_place"        # name_filter: the text is no place, so it is never asked and never a finding
# The other reason words of a name that ran out of tries (locate, guards.point_ok), in words. Any other text: an error.
_OTHER_WORDS = {
    **dict.fromkeys(("outside_country_bbox", "outside_country_polygon", "out_of_range", "no_point"),
                    "The lookup put this place outside the country, and no map search confirmed another point."),
    "unknown_country": "The lookup gave a country that could not be read.",
    **dict.fromkeys(("missing_in_answer", "malformed_answer"), "The lookup gave no usable answer for this name."),
}
HINT_CONFLICT = "hint_conflict"      # the tour's route and the model's point disagree (hint_gap.CONFLICT)
_KEPT = ("unconfirmed_by_geocoder", "unknown_to_model", HINT_CONFLICT)      # the final refusals keep their evidence
_RESERVED = re.compile(r"[:;,/|=\s]+")
_SEEN_RE = re.compile(r"^(?P<name>.*) (?P<type>[a-z][a-z_]*) (?P<why>[a-z_]+)"
                      r"(?: (?P<km>\d+)km)?(?: hint (?P<hint>\d+)km)?$")
# a `city` / `county` result in plain words (any other type: its own word)
_TYPE_WORDS = {"county": "district", "state": "state or province", "postcode": "postcode area", "unknown": "place"}


def route_hash(routes: Iterable) -> str:
    """The located stops a name is checked against, as a short hash: it changes when a stop near one of its days is
    located or moved, not with the order of the tours or a second tour over the same stops."""
    stops = sorted({tuple((round(p[0], 3), round(p[1], 3)) for p in r if p is not None) for r in routes or ()} - {()})
    return hashlib.sha256(repr(stops).encode()).hexdigest()[:10]


def _stops(routes: Iterable) -> int:
    return len({(round(p[0], 3), round(p[1], 3)) for r in routes or () for p in r if p is not None})


def _clean(text: Optional[str], limit: int = 60) -> str:
    return _RESERVED.sub(" ", text or "").strip()[:limit].strip()


def _seen_text(s: dict) -> str:
    out = f"{_clean(s.get('name')) or '-'} {_clean(s.get('type')).replace(' ', '_') or 'unknown'} {s.get('why') or '-'}"
    if s.get("route_km") is not None:
        out += f" {s['route_km']:.0f}km"
    if s.get("hint_km") is not None:
        out += f" hint {s['hint_km']:.0f}km"
    return out


def _ranked(seen: Iterable[dict]) -> list[str]:
    """The candidates with the right name first: they say why, another name only says what else is there."""
    texts = [_seen_text(s) for s in sorted(seen, key=lambda s: (s.get("why") != HINT_CONFLICT,
                                                                s.get("why") in ("name", "country")))]
    return list(dict.fromkeys(texts))[:MAX_SEEN]


def build(routes: Iterable, hint: Optional[tuple] = None, seen: Iterable[dict] = ()) -> str:
    routes = tuple(routes or ())
    anchored = any(getattr(r, "anchored", True) for r in routes)
    parts = [f"v={RULE_VERSION}", f"rt={route_hash(routes)}", f"stops={_stops(routes)}", f"anchored={int(anchored)}"]
    if hint is not None:
        parts.append(f"hint={hint[0]:.2f} {hint[1]:.2f}")
    seen = list(seen)
    at = next((s["at"] for s in seen if s.get("why") == HINT_CONFLICT and s.get("at")), None)
    if at is not None:
        parts.append(f"at={at[0]:.2f} {at[1]:.2f}")
    found = _ranked(seen)
    if found:
        parts.append("seen=" + " | ".join(found))
    return ";".join(parts)


def join(reason: str, detail: Optional[str]) -> str:
    """`reason` + detail as stored: "<reason>:<detail>", or "<reason>:strict=…;<detail>"."""
    if not detail:
        return reason
    return f"{reason}{';' if ':' in reason else ':'}{detail}"


def reason_of(last_error: Optional[str]) -> str:
    return (last_error or "").partition(":")[0]


def parse(last_error: Optional[str]) -> dict[str, str]:
    """The `key=value` parts after the reason word ({} for a reason without detail: looked up before AA-1495)."""
    rest = (last_error or "").partition(":")[2]
    return {k: v for k, eq, v in (p.partition("=") for p in rest.split(";")) if eq}


def refused_by_current_rule(last_error: Optional[str], routes: Iterable) -> bool:
    """The rule of today already refused this name against the stops it has today: asking again gives the same."""
    d = parse(last_error)
    return d.get("v") == RULE_VERSION and d.get("rt") == route_hash(routes)


def _candidate_words(text: str) -> Optional[str]:
    m = _SEEN_RE.match(text)
    if m is None:
        return None
    kind = _TYPE_WORDS.get(m["type"], m["type"].replace("_", " "))
    label, why = f"{m['name']} ({kind})", m["why"]
    if why == "type":
        return f"{label} has the name but is not the place itself"
    if why == "off_route" and m["km"]:
        return f"{label} is {m['km']} km from the tour's route"
    if why in ("distance", HINT_CONFLICT) and m["hint"]:
        return f"{label} is {m['hint']} km from where the place should be"
    if why in ("name", "country"):
        return f"{label} is another place"
    return f"{label} did not pass the checks"


def _point(stored: str) -> str:
    return stored.replace(" ", ", ")


def in_words(last_error: Optional[str]) -> str:
    """One or two plain sentences for the person who reads Places > To fix."""
    word = reason_of(last_error)
    if last_error and word not in _KEPT:
        return _OTHER_WORDS.get(word, "The lookup failed before this place could be checked.")
    d = parse(last_error)
    if "v" not in d:
        return "Looked up before the reasons were kept."
    seen = [w for w in map(_candidate_words, filter(None, d.get("seen", "").split(" | "))) if w]
    if seen:
        out = f"The map search found: {'; '.join(seen)}."
        if word == HINT_CONFLICT and "at" in d and "hint" in d:
            out += f" Found at {_point(d['at'])}, expected at {_point(d['hint'])}."
    elif word == "unknown_to_model" and d.get("stops") == "0":
        return "The place is not known, and no night near this day is on the map yet to check a search against."
    else:
        out = "The map search found nothing with this name."
    return out if d.get("stops") != "0" else f"{out} No night near this day is on the map yet."
