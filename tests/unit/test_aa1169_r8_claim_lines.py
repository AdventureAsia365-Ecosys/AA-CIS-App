"""AA-1169 r8 (S302) — the writer prompt t9_write v14: six CLAIM CHECK lines more and the place-word line widened, from
the borderline patterns of the agent panel on w5-t9-r7 (root docs/audits/2026-12-02-S301-session/aa1169-r7-panel/ and
docs/audits/2026-12-02-S302-session/aa921-r1-proposal.md section 5), and the re-measure pre-registration w5-t9-r8.

1. The lines render only with cis.t9.blog_claim_rule on and only in blog prompts (off = v9 byte for byte: the parity
   test in test_aa1169_blog_claim_rule.py still pins it). No digit, every older line kept.
2. The family-brand rule (AA-790 FAMILY_RULE) still renders for a family pack next to the new audience line.
3. The manifest's newest t9_write entry is v14, hashed from the source, registered by CIS 519.
4. w5-t9-r8 is w5-t9-r7 except id and note (same 12 items, judge, instrument, metrics, decision, power, cap).
Invented names only (golden-set text guard)."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from services.acp_angle_gate.channel_style import get_channel_style
from services.acp_angle_gate.goals import get_goal
from services.acp_content_writing import ai_tells
from services.acp_content_writing import prompts as t9
from tests.unit.test_aa1169_blog_claim_rule import _renders

ROOT = Path(__file__).resolve().parents[2]

# one phrase per new or widened line (r7 panel pattern -> the line that answers it)
R8_LINES = {
    "place words in metas and headings": 'the title, the meta description and every "## " heading included',
    "things drawn to another place": "draw a place, view, camp or meal closer to another place",
    "day framing": "Describe a day by what its seed lines list for it",
    "day begins / starts / ends": "that it begins, starts or ends somewhere",
    "begin and start examples": '("the day begins at", "the day starts\n  at", "the day ends in")',
    "whole-trip labels": "Never label the whole trip or the days this article covers by one mode or activity",
    "day range": "Stay inside the days this article covers",
    "brief and Status words": "The angle brief's words and the seed's labels are planning notes, not reader copy",
    "SEO talk": "Never write about keywords, searches, search engines or what people look for online",
    "audience framing": "Family, group or private wording describes the brand's travellers",
}

# the r5 / r4 / S300 / S292 lines that v14 keeps word for word
KEPT = (
    "Route and time: never write a time of day",
    "Rank and rarity: never rank, rate or single out",
    "The reader's day: never say how a day feels",
    "Place background stays background",
    "The brand describes the brand, not this trip",
    "Never refer to your inputs or to how this article is made",
    "The angle brief's layout and emphasis instructions and the SEO keyword shape this article, never the trip",
    'is home to" tells what lives there',
    "The route starts at the first moment of the CONTENT SEED",
    "Restate a seed fact with the seed's own nouns, numbers and verbs",
    "When a sentence would break one of these lines",
)


def test_the_v14_lines_render_only_in_blog_prompts_with_the_switch_on():
    off, on = _renders(False), _renders(True)
    for name, line in R8_LINES.items():
        assert line in t9._BLOG_CLAIM_RULE, name
        assert all(line in p for p in on[:2]) and line not in on[2], name
        assert not any(line in p for p in off), name


def test_the_block_keeps_every_older_line_and_names_no_number():
    block = t9._BLOG_CLAIM_RULE
    for line in KEPT:
        assert block.count(line) == 1, line
    assert not any(ch.isdigit() for ch in block)
    assert block.rstrip().endswith("never with commentary.")          # the fallback line stays last


def test_the_place_word_line_widened_not_duplicated():
    block = t9._BLOG_CLAIM_RULE
    assert block.count("Keep each moment's own place words") == 1
    assert '"outside X"' in block and '"near X"' in block and '"on the way to X"' in block
    assert "never \"at X\" or \"in X\"" in block


def test_the_route_start_line_bans_a_later_start_and_gives_no_day_template():
    """Reviewer r8: the r5 line said "a day begins with the first moment of that day", which reads as a template for
    "the day begins at <first moment>" (t9b-020, t9b-025 in r7). It now only bans naming a later start; the day-framing
    line bans a day beginning, starting or ending somewhere unless that day's seed lines say so."""
    block = t9._BLOG_CLAIM_RULE
    route = next(ln for ln in block.split("\n- ") if ln.startswith("The route starts at the first moment"))
    assert "a day begins with" not in route and "of the route or of a day" in route
    day = next(ln for ln in block.split("\n- ") if ln.startswith("Describe a day by what its seed lines list"))
    for word in ("begins", "starts", "ends somewhere", "overnight", "unless that day's seed lines say so"):
        assert word in day, word


def test_the_status_line_defers_to_the_offered_rule():
    """The brief-words line bans Status labels as framing but never contradicts SYSTEM_PROMPT's OFFERED rule."""
    assert "OFFERED, NOT INCLUDED" in t9.SYSTEM_PROMPT
    assert "the OFFERED, NOT INCLUDED rule still" in t9._BLOG_CLAIM_RULE


FAMILY_PACK = {"brand_name": "Pebblewick Family Trails", "customer_segment": "Parents with young children",
               "voice": ["Family-aware", "warm"]}
ANGLE = {"name": "Market morning", "why_it_works": "A scene", "formula_fit": "AIDA", "best_final_style": "calm"}


def _family_blog(claim: bool) -> str:
    return t9.build_user_prompt(
        content_seed="Corran reed market. Traders sell woven mats.", goal=get_goal("promotion"),
        channel_style=get_channel_style("blog"), brand_audience=FAMILY_PACK,
        angle=ANGLE,
        cta="Ask Pebblewick for dates", atom_id="a1", claim_rule=claim)


def test_the_family_brand_rule_stays_beside_the_audience_line():
    assert ai_tells.family_presence_rule(FAMILY_PACK, "blog") == ai_tells.FAMILY_RULE
    on, off = _family_blog(True), _family_blog(False)
    assert ai_tells.FAMILY_RULE in on and ai_tells.FAMILY_RULE in off
    assert on.index(ai_tells.FAMILY_RULE) < on.index("CLAIM CHECK FOR THIS BLOG")
    assert "A FAMILY BRAND block" in on and "still applies: the children and the parents take part" in on
    assert on.replace(t9._BLOG_CLAIM_RULE, "", 1) == off


def test_the_manifest_newest_t9_write_is_v14_with_its_migration_row():
    from shared.llm_client.prompt_registry import load_manifest, newest, prompt_hash_of
    entry = newest(load_manifest(), "t9_write")
    assert entry["version"] == "v14"
    assert "_BLOG_CLAIM_RULE" in entry["symbols"] and "_keyword_place_note" in entry["symbols"]
    assert prompt_hash_of(entry["source_path"], entry["symbols"]) == entry["prompt_sha256"]
    v13 = next(e for e in load_manifest()["t9_write"] if e["version"] == "v13")
    assert v13["prompt_sha256"] != entry["prompt_sha256"] and v13["symbols"] == entry["symbols"]


def test_the_v14_row_of_cis_519_carries_the_manifest_hash():
    """MIG-4: CIS 519 ships in its own PR before this code. Until it is on main this branch has no 519 file and the
    test skips; scripts/prompt_registry_check.py (test_aa900_prompt_registry_gate) still fails a manifest entry that no
    migration inserts, so the skip never hides a missing row."""
    import pytest

    from shared.llm_client.prompt_registry import load_manifest, newest
    path = ROOT / "api" / "migrations" / "519_aa1169_t9_write_v14.sql"
    if not path.exists():
        pytest.skip("CIS 519 is not on this branch yet (migration-only PR first)")
    entry = newest(load_manifest(), "t9_write")
    sql = path.read_text(encoding="utf-8")
    assert f"('t9_write', 'v14', '{entry['prompt_sha256']}', '{entry['source_path']}', 'migration-519')" in sql


def test_the_r8_prereg_repeats_r7_except_id_and_note():
    from services.writer_proof import prereg
    r7, r8 = prereg.load("w5-t9-r7"), prereg.load("w5-t9-r8")
    assert r8.registered and prereg.registration_problems(r8.doc) == [] and prereg.problems(r8.doc) == []
    strip = ("id", "note")
    assert {k: v for k, v in r8.doc.items() if k not in strip} == {k: v for k, v in r7.doc.items() if k not in strip}
    assert r8.doc["decision"] == {"rule": "non_inferior", "metric": "fail_claims_per_item", "margin_abs": 4.0,
                                  "alpha": 0.05, "noise_se_k": 2.0}
    targets = {m["name"]: m["target"]["value"] for m in r8.doc["metrics"] if "target" in m}
    assert targets["first_pass_yield"] == 0.3 and targets["hard_stops"] == 0
    assert targets["contract_violations"] == 0 and targets["unsupported_trip_promises_panel_read_12"] == 0
    assert json.dumps(r8.doc).count("t9b-") == 12 and r8.doc["cap_usd"] == 5.0
    assert "t9_write v14" in r8.doc["note"] and "2 USD" in r8.doc["note"]


def test_the_r8_lock_entry_is_the_file_sha():
    from services.writer_proof import prereg
    lock = json.loads((ROOT / "services" / "writer_proof" / "prereg" / "registered.lock.json").read_text())
    doc = json.loads((ROOT / "services" / "writer_proof" / "prereg" / "w5-t9-r8.json").read_text())
    assert lock["registered"]["w5-t9-r8"] == prereg.sha256_of(doc)


def test_the_write_path_reads_v14_through_the_switch():
    """generate.write_content passes the setting through: on carries the v14 lines, off carries none."""
    from unittest.mock import MagicMock

    from services.acp_content_writing import claim_rule, generate
    from shared import settings
    sent = []

    def fake_full(request, channel, **kw):
        sent.append(request)
        return MagicMock(content='{"body": "## Corran\\n\\nCorran market sells mats.", "seo_title": "t", '
                                 '"meta_description": "m.", "slug": "s"}'), 0.0

    real_get = settings.get
    for on in (False, True):
        with patch.object(settings, "get", side_effect=lambda k, *a, _on=on: _on if k == claim_rule.KEY
                          else real_get(k, *a)), patch.object(generate, "_generate_full", side_effect=fake_full):
            generate.write_content(content_seed="Corran reed market. Traders sell woven mats.",
                                   goal=get_goal("promotion"), channel_style=get_channel_style("blog"),
                                   brand_audience=FAMILY_PACK, angle=ANGLE, cta="Ask us",
                                   atom_id="a1")
    assert len(sent) == 2
    assert R8_LINES["SEO talk"] not in sent[0].user_prompt and R8_LINES["SEO talk"] in sent[1].user_prompt
