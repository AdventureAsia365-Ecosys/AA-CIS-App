"""AA-1169 r4 (S300) — the blog naming its own inputs or the writing process (pipeline_words.py, F13_leak, kill switch
cis.t9.pipeline_words_check, CIS 513), the t9_write v12 CLAIM CHECK lines, the R2 QA-trace pre-check and the w5-t9-r4
pre-registration. Invented wording and invented places only (Corran, Velra, Tarnhold, Pell Quay, Quillmere)."""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from services.acp_content_writing import pipeline_words as pw
from services.acp_content_writing import prompts as t9
from services.acp_content_writing import quality_gates as qg
from services.acp_content_writing.hygiene import HygieneContext
from services.quality import registry as qr
from services.quality import settings_keys
from services.writing_memory import eval_checks as ec
from shared import settings

FIRES = [
    ("source", "The source describes the Corran bay as calm in the dry months."),
    ("source", "The source's wording for the Velra ferry is careful."),
    ("seed", "The word 'perhaps' is the seed's own, so the walk may change."),
    ("brief", "As the brief asks, the reed market gets the longest section."),
    ("brief", "The angle brief puts Tarnhold Fort first."),
    ("angle", "The chosen angle favours the Pell Quay harbour."),
    ("keyword", "The keyword places the Velra crossing near the capital."),
    ("itinerary", "The itinerary describes it as a quiet stretch of shore."),
    ("itinerary", "The itinerary lists the Corran islet as a half-day stop."),
    ("according_to", "According to the itinerary, the boat leaves from Pell Quay."),
    ("according_to", "As noted in the facts, the Corran market opens daily."),
    ("facts", "The trip facts say the Velra walk is gentle."),
    ("described_as", "The harbour visit is described as short."),
    ("not_listed", "No other stops are listed after the Velra ferry."),
    ("not_listed", "The hour of the Velra crossing is not specified."),
    # S300 r4 review: the recall cases (invented wording)
    ("source", "The source material does not give an hour for the Pell Quay boat."),
    ("source", "The source is silent on the Velra boat."),
    ("according_to", "Per the trip notes, the Tarnhold camp has hot water."),
    ("described_as", "The Velra day is described as relaxed."),
    ("described_as", "Every Velra hamlet is described here only briefly."),
    ("described_as", "The ferry hour, as the route gives it, is early at Pell Quay."),
    ("described_as", "The Corran town walk is described in terms of its kilns and lanes."),
    ("described_as", "Tarnhold is described through its salt trade on this page."),
    ("not_listed", "No exact start hour is given for the Velra boat."),
    ("not_listed", "Timings for the Corran day aren't detailed."),
    ("not_listed", "Exact hours at Pell Quay are unspecified."),
    ("process", "As instructed, the part on the Velra lake runs longer."),
    ("input", "The tour programme describes the Velra lake as calm."),
    ("input", "The day's description calls the Corran loop a gentle walk."),
    ("input", "The facts provided mention a pottery class in Tarnhold."),
    ("input", "The input lists two stops on the third day in Corran."),
    ("input", "The details given do not say whether lunch at Pell Quay is included."),
    ("input", "The material we were given names the Tarnhold pass Heron Gate."),
]

QUIET = [
    "The source of the Velra river lies under a glacier.",
    "Villagers draw water from a spring, the only water source for miles around Corran.",
    "Tarnhold Fort is described as one of the region's oldest strongholds.",
    "The fort is described as the largest in the Velra valley.",
    "The lake is often described as the jewel of the north.",
    "Tarnhold has been described as a city in stone.",
    "Your itinerary includes a free afternoon in Corran.",
    "Our itinerary lists three nights in Corran as well as a day on the water.",
    "The itinerary gives you a free afternoon at Pell Quay.",
    "A brief stop at the reed market follows.",
    "The brief, steep climb ends at a hilltop shrine.",
    "The brief calls of the gibbons carry across the valley.",
    "The angle of the evening light turns the Velra cliffs gold.",
    "According to local tradition, a heron founded the village of Corran.",
    "The facts of the old battle are carved on a stele at Tarnhold.",
    "The source material of the local legends is rich.",
    "Admission to the Corran museum is not included.",
    "The ferry is listed on the harbour board at Pell Quay.",
    # S300 r4 review: reader sentences the first r4 rules flagged (invented wording)
    "The old quarter of Tarnhold is described as well kept.",
    "The glacier at the source gives the Velra river its pale colour.",
    "The source's meltwater stays icy at Corran even in high summer.",
    "Herders say the source feeds three valleys; the source adds salts to the stream.",
    "According to the notes of an early surveyor, the Tarnhold pass shut each winter.",
    "According to our itinerary, the third night is spent by the Velra lake.",
    "The itinerary gives you a free afternoon as a buffer before the Tarnhold climb.",
    "Our itinerary lists the Corran market as a morning stop.",
    "The Tarnhold plateau is described as the crown of the north.",
    "Pell Quay was described as the pearl of the coast by early traders.",
    "The Velra lake is described as sacred by herders.",
    "The Corran lane is described as part of the old salt road.",
    "The hermitage above Velra is not mentioned in most guidebooks.",
    "The founder of Tarnhold is not named in the chronicles.",
    "His exile was not stated in public, and no reason was given.",
    "The key word in a Corran kitchen is patience.",
    "Order this draft lager at the Pell Quay river bar.",
]


@pytest.mark.parametrize("label,sentence", FIRES)
def test_each_pipeline_pattern_fires(label, sentence):
    assert label in {lbl for lbl, _ in pw.hits(sentence)}
    assert f"pipeline:{label}" in pw.qa_codes(sentence)


@pytest.mark.parametrize("sentence", QUIET)
def test_the_reader_forms_stay_quiet(sentence):
    assert pw.hits(sentence) == []


def test_every_label_has_a_firing_case():
    assert set(pw.LABELS) <= {label for label, _ in FIRES}
    assert pw.hits("The writing process left a note here.")


# ── the gate (F13_leak) ────────────────────────────────────────────────────────────────────────────────────────────

SEED = "Corran reed market. Traders sell woven mats at Pell Quay."
BODY = ("## Corran\n\nTraders sell woven mats at the Corran reed market. The source describes the quay as busy at dawn."
        "\n\nThe ferry leaves from Pell Quay.")


def _ctx() -> HygieneContext:
    return HygieneContext(seed=SEED, scope=None, trip_name="Corran Reed Coast", brand_name="Quillmere Journeys")


def test_a_body_finding_blocks_and_quotes_its_sentence():
    g = pw.leak_result([], BODY, on=True)
    assert g["gate"] == qr.F13_LEAK and not g["passed"] and g["blocking"] and g["repairable"]
    assert g["violations"] == ["names the writer's own input or the writing process ('The source describes'), not a "
                               "fact for the reader: 'The source describes the quay as busy at dawn.'"]


def test_a_title_or_meta_finding_alone_is_a_warning():
    clean = "## Corran\n\nTraders sell woven mats at the Corran reed market."
    g = pw.leak_result([], clean, "Corran, as the brief asks", "The keyword trip to Corran.", on=True)
    assert not g["passed"] and not g["blocking"]
    assert [v.split(" ", 1)[0] for v in g["violations"]] == ["title", "meta"]


def test_the_switch_off_is_the_older_gate():
    assert pw.leak_result([], BODY, on=False) == {"gate": qr.F13_LEAK, "passed": True, "violations": [],
                                                  "repairable": True, "blocking": True}
    old = ["leaks the source-notes wording ('the seed'): 'x'"]
    assert pw.leak_result(old, BODY, on=False)["violations"] == old


def test_a_heading_finding_blocks_and_is_repaired_as_a_heading():
    from services.acp_content_writing import sentence_repair
    body = "## Where the brief asks us to linger in Corran\n\nTraders sell woven mats at the Corran reed market."
    g = pw.leak_result([], body, on=True)
    assert g["blocking"] and g["violations"][0].startswith(pw.HEADING_FINDING)
    items = sentence_repair.plan(body, [g])
    assert [(i["sentence"], i.get("heading")) for i in items] == [("Where the brief asks us to linger in Corran", True)]


def test_the_faq_heading_and_a_plain_heading_stay_quiet():
    body = "## The Corran reed market\n\nTraders sell woven mats.\n\n## FAQ\n\n**Q: Is it busy?**\nA: Yes, at dawn."
    assert pw.findings(body) == []


def test_a_sentence_the_older_words_quote_is_not_quoted_twice():
    body = "The seed describes the quay as busy, and the source describes it as calm."
    assert pw.findings(body) == []


def test_gate_leak_reads_the_setting_and_an_unreadable_one_is_on():
    real_get = settings.get

    def _get(on):
        return lambda k, *a: on if k == pw.KEY else real_get(k, *a)

    with patch.object(settings, "get", side_effect=_get(True)):
        assert not qg.gate_leak(BODY, _ctx())["passed"]
    with patch.object(settings, "get", side_effect=_get(False)):
        assert qg.gate_leak(BODY, _ctx())["passed"]
    with patch.object(settings, "get", side_effect=RuntimeError("no settings")):
        assert pw.enabled() is True
    assert qg.gate_leak(BODY, None)["passed"]


def test_the_sentence_repair_plan_takes_the_body_finding():
    from services.acp_content_writing import sentence_repair
    g = pw.leak_result([], BODY, "Corran, as the brief asks", on=True)
    items = sentence_repair.plan(BODY, [g])
    assert items and [i["sentence"] for i in items] == ["The source describes the quay as busy at dawn."]


def test_the_kill_switch_is_a_quality_key_with_a_true_default():
    assert pw.KEY == settings_keys.T9_PIPELINE_WORDS_CHECK in settings_keys.ALL_KEYS
    d = settings.definition(pw.KEY)
    assert d.default_value is True and d.default_value is pw.DEFAULT_ON


# ── the R2 pre-check (hard stop 3) ─────────────────────────────────────────────────────────────────────────────────

def test_the_r2_precheck_reads_the_words_for_the_blog_writer_only():
    text = "Corran Reed Coast\nThe itinerary describes it as a quiet stretch of shore."
    assert "pipeline:itinerary" in ec.qa_artefacts(text, writer="t9_blog")
    assert ec.qa_artefacts(text, writer="t9_social") == []
    assert ec.qa_artefacts(text) == []
    assert ec.qa_artefacts("Traders sell woven mats at the Corran reed market.", writer="t9_blog") == []


def test_the_r2_precheck_reads_the_text_without_citation_tags():
    assert "pipeline:source" in ec.qa_artefacts("The source [R:c1] describes the quay as busy.", writer="t9_blog")
    assert pw.qa_codes("The source [R:c1] describes the quay as busy.") == ["pipeline:source"]


def test_the_r2_precheck_ignores_the_kill_switch():
    with patch.object(settings, "get", side_effect=lambda k, *a: False):
        assert ec.qa_artefacts("The source describes the quay as busy.", writer="t9_blog") == ["pipeline:source"]


# ── the writer prompt (t9_write v12) ───────────────────────────────────────────────────────────────────────────────

V12_LINES = ("Never refer to your inputs or to how this article is made",
             "The angle brief's layout and emphasis instructions and the SEO keyword shape this article")


def test_the_v12_lines_render_only_with_the_switch_on():
    from tests.unit.test_aa1169_blog_claim_rule import _renders
    off, on = _renders(False), _renders(True)
    for line in V12_LINES:
        assert line in t9._BLOG_CLAIM_RULE
        assert all(line in p for p in on[:2]) and line not in on[2]
        assert not any(line in p for p in off)


def test_the_v12_lines_name_no_number_and_keep_the_older_lines():
    text = t9._BLOG_CLAIM_RULE
    assert not any(ch.isdigit() for ch in text)
    for must in ("Place background stays background", "The brand describes the brand", "longest stop", "Location"):
        assert must in text


def test_the_manifest_registers_v12_with_its_migration_row():
    from pathlib import Path
    from shared.llm_client.prompt_registry import load_manifest, newest, prompt_hash_of
    entry = newest(load_manifest(), "t9_write")
    assert entry["version"] == "v12"
    assert prompt_hash_of(entry["source_path"], entry["symbols"]) == entry["prompt_sha256"]
    sql = (Path(__file__).resolve().parents[2] / "api" / "migrations"
           / "513_aa1169_pipeline_words_check.sql").read_text(encoding="utf-8")
    assert f"('t9_write', 'v12', '{entry['prompt_sha256']}'" in sql


# ── the pre-registration ───────────────────────────────────────────────────────────────────────────────────────────

def test_the_r4_prereg_loads_and_repeats_r3():
    from services.writer_proof import prereg
    r3, r4 = prereg.load("w5-t9-r3"), prereg.load("w5-t9-r4")
    assert r4.registered and prereg.registration_problems(r4.doc) == []
    strip = ("id", "note")
    assert {k: v for k, v in r4.doc.items() if k not in strip} == {k: v for k, v in r3.doc.items() if k not in strip}
    assert r4.doc["cap_usd"] == 5.0 and json.dumps(r4.doc).count("t9b-") == 12
