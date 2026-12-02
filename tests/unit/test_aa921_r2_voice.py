"""AA-921 WM-27 (S301) — a tenant release's R2 run: the judge calibrates on the writer's items of every owner (one
tenant never holds enough labels), the candidates stay the owner's, and the run measures its voice (word edit distance
of candidate and control to the tenant's own hand edits, plus the pinned-example carry-over count). No DB, no model;
invented text only (public repo)."""
from __future__ import annotations

import asyncio

from services.writing_memory import r2, releases
from services.writing_memory import voice_eval as ve
from tests.unit.test_aa919_r2_runner import (TENANT_A, TENANT_B, FakeStore, FakeWriter, _item, _release, _rows,
                                             make_judge)

WRITER = "t9_social"
EDIT = "Short lines. Plain words. Quiet meadow walks for curious readers who like calm invented trails."


def _golden(post_edit_items=2):
    """Tenant A: 4 labelled tune items + 2 holdout + `post_edit_items` post_edit tune items (target = EDIT).
    Tenant B: 12 labelled items (4 fail on a BADFACT frozen text): with B the writer has enough labels."""
    items = [_item(300 + i, "tune", writer=WRITER, tenant=TENANT_A) for i in range(4)]
    items += [_item(320 + i, "holdout", writer=WRITER, tenant=TENANT_A) for i in range(2)]
    for i in range(post_edit_items):
        it = _item(340 + i, "tune", writer=WRITER, tenant=TENANT_A, post_edit=True)
        it["control_output"] = {"content_text": EDIT}
        items.append(it)
    items += [_item(400 + i, "tune", writer=WRITER, tenant=TENANT_B, label="fail" if i < 4 else "pass",
                    bad_control=i < 4) for i in range(12)]
    return items


class VoiceWriter(FakeWriter):
    """Writes like the tenant's edits with the candidate (tenant release) view, like the old writer without it."""

    def __init__(self, store, *, copy_text=None):
        super().__init__(store)
        self.views: list = []
        self.copy_text = copy_text

    async def __call__(self, writer, inp, *, view, shared_inputs):
        self.views.append(view)
        await super().__call__(writer, inp, view=view, shared_inputs=shared_inputs)
        if view and view.get("tenant"):
            return {"content_text": self.copy_text or EDIT}
        return {"content_text": "An invented brochure paragraph full of grand adjectives and long winding sentences."}


def _run(store, conf, writer):
    from tests.unit.test_aa919_r2_runner import _flush
    return asyncio.run(r2.run_r2(store, conf, writer_fn=writer, judge_fn=make_judge(), flush=_flush))


def _tenant_release(**kw):
    return _release(writer=WRITER, scope="tenant", tenant_id=TENANT_A, content_class="empty", **kw)


# ── the pure part ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_word_edit_distance_and_normalised_distance():
    assert ve.word_edit_distance(["a", "b", "c"], ["a", "x", "c"]) == 1
    assert ve.word_edit_distance([], ["a", "b"]) == 2
    assert ve.voice_distance("Calm walks here.", "calm walks here") == 0.0
    assert ve.voice_distance("one two three four", "one two") == 0.5
    assert ve.voice_distance("", "anything") is None
    assert len(ve.voice_words("word " * 5000)) == ve.VOICE_MAX_WORDS


def test_voice_summary_results():
    recs = [{"candidate": 0.2, "control": 0.5}, {"candidate": 0.4, "control": 0.3}, {"candidate": 0.1, "control": None}]
    out = ve.voice_summary(recs, 0)
    assert (out["items"], out["paired"], out["lower"], out["higher"]) == (3, 2, 1, 1)
    assert out["candidate_mean"] == 0.3 and out["control_mean"] == 0.4 and out["result"] == "lower"
    assert ve.voice_summary(recs, 1)["result"] == "carried_over"
    assert ve.voice_summary([{"candidate": 0.1, "control": None}], 0)["result"] == "not_measured"
    assert ve.voice_summary([{"candidate": 0.5, "control": 0.5}], 0)["result"] == "not_lower"
    assert ve.carried_codes(["key:x", "exemplar:e1", "exemplar:e1"]) == ["exemplar:e1"]


def test_voice_items_counts_only_a_tenant_release():
    planned = _golden()
    assert ve.voice_items(planned, _tenant_release()) == 2
    assert ve.voice_items(planned, _release(writer=WRITER)) == 0
    assert ve.voice_items(planned, None) == 0


# ── the run ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_tenant_release_calibrates_on_the_writers_items_of_every_owner():
    store = FakeStore(_golden(), release=_tenant_release())
    out = _run(store, r2.R2Config(writer=WRITER, release_id="rel-1"), VoiceWriter(store))
    det = store.runs[out.run_id]["details"]
    # before S301 this run was refused at $0 (tenant A alone: 6 labelled items, 0 fail labels)
    assert out.judge_counts and det["calibration_scope"] == "writer"
    calib_b = _rows(store, tenant_id=TENANT_B)
    assert calib_b and all(r["arm"] == "control" and r["mode"] == "rejudge" and r["output"] is None
                           and r["details"]["calibration"] == "only" for r in calib_b)
    # the candidates (and every write) stay the owner's
    assert {r["tenant_id"] for r in _rows(store, arm="candidate")} == {TENANT_A}


def test_the_voice_of_a_tenant_release_is_measured_on_its_post_edit_items():
    store = FakeStore(_golden(), release=_tenant_release())
    w = VoiceWriter(store)
    out = _run(store, r2.R2Config(writer=WRITER, release_id="rel-1"), w)
    voice = store.runs[out.run_id]["details"]["voice"]
    assert voice["result"] == "lower" and (voice["items"], voice["paired"], voice["lower"]) == (2, 2, 2)
    assert voice["candidate_mean"] == 0.0 and voice["control_mean"] > 0.5 and voice["carried_over"] == 0
    rows = [r for r in _rows(store, arm="candidate") if r["details"].get("voice")]
    assert len(rows) == 2 and all(r["details"]["voice"]["control_source"] == "voice_write" for r in rows)
    # the control writes are never result rows (a control is regenerated only in a reverify run)
    assert not _rows(store, arm="control", mode="regenerate")
    cands = len(_rows(store, arm="candidate"))
    assert len(w.calls) == cands + 2 and sum(1 for v in w.views if not (v or {}).get("tenant")) == 2


def test_a_copied_pinned_example_is_counted_and_stops_the_run():
    example = "Lantern ferries drift past sleeping orchards while violet herons count the slow moonlit ripples"
    rel = _tenant_release(exemplars=[{"exemplar_id": "ex-1", "masked_text": example}])
    store = FakeStore(_golden(), release=rel)
    out = _run(store, r2.R2Config(writer=WRITER, release_id="rel-1"), VoiceWriter(store, copy_text=example))
    voice = store.runs[out.run_id]["details"]["voice"]
    assert voice["carried_over"] >= 1 and voice["result"] == "carried_over"
    assert out.verdict == "fail" and out.stop_reason in ("hard_stop", "probe_fail")


def test_a_platform_run_has_no_voice_block():
    items = [_item(100 + i, "tune", label="fail" if i < 3 else "pass", bad_control=i < 3) for i in range(10)]
    items += [_item(200 + i, "holdout") for i in range(3)]
    store = FakeStore(items)
    out = _run(store, r2.R2Config(writer="a1"), FakeWriter(store))
    det = store.runs[out.run_id]["details"]
    assert "voice" not in det and det["calibration_scope"] == "writer"


def test_the_release_page_shows_the_voice_summary_whitelisted():
    s = releases.run_summary({"calibration_scope": "writer", "voice": {
        "result": "lower", "items": 2, "paired": 2, "lower": 2, "candidate_mean": 0.1, "control_mean": 0.4,
        "carried_over": 0, "control_sha256": "x" * 64, "texts": ["never shown"]}})
    assert s["calibration_scope"] == "writer"
    assert s["voice"] == {"result": "lower", "items": 2, "paired": 2, "lower": 2, "candidate_mean": 0.1,
                          "control_mean": 0.4, "carried_over": 0}
    assert "voice" not in releases.run_summary({"voice": {"result": "made_up", "items": 1}})


# ── review fixes (S301): the ledger cost, the stored control, no write after a hard stop, circular targets, DRY RUN ──

def test_a_post_edit_candidate_row_costs_one_write_and_the_voice_write_is_kept_apart():
    # r2_w5.ITEM_COST_SAMPLES_SQL reads candidate rows' cost_usd as ONE write (the median behind every reservation):
    # the voice control write must never be charged to the candidate row (cis_app cannot UPDATE it afterwards)
    store = FakeStore(_golden(), release=_tenant_release(), spend_per_writer_call=0.01)
    out = _run(store, r2.R2Config(writer=WRITER, release_id="rel-1", cap_usd=5.0), VoiceWriter(store))
    rows = [r for r in _rows(store, arm="candidate") if r["details"].get("voice")]
    assert len(rows) == 2
    assert all(r["cost_usd"] == 0.01 and r["details"]["voice"]["cost_usd"] == 0.01 for r in rows)
    assert store.runs[out.run_id]["details"]["voice"]["cost_usd"] == 0.02


class _NoWrite(Exception):
    pass


def _probe(release=None, exemplars=()):
    calls = []

    async def writer_fn(writer, inp, *, view, shared_inputs):
        calls.append(view)
        return {"content_text": "An invented brochure paragraph."}

    async def views_for(tenant):
        return None, {"tenant": tenant}

    async def reserve():
        return None

    p = ve.VoiceProbe(release or _tenant_release(), None, WRITER, writer_fn, {}, views_for, _NoWrite,
                      exemplars=exemplars)
    return p, calls, reserve


def _post_edit_item():
    it = _item(350, "tune", writer=WRITER, tenant=TENANT_A, post_edit=True)
    it["control_output"] = {"content_text": EDIT}
    return it


def _cand_row(text=EDIT):
    return {"verdict": "pass", "output": {"content_text": text}, "details": {"qa_artefacts": []}}


def test_the_stored_release_output_is_the_control_when_its_rejudge_failed():
    p, calls, reserve = _probe()
    row = _cand_row()
    stored = {"content_text": "The stored release output, an invented paragraph."}
    asyncio.run(p.observe(_post_edit_item(), row, {}, reserve, stored=stored))
    assert row["details"]["voice"]["control_source"] == "stored" and calls == []
    assert row["details"]["voice"]["control"] is not None and row["details"]["voice"]["cost_usd"] is None


def test_no_voice_write_after_a_hard_stop():
    p, calls, reserve = _probe()
    row = _cand_row()
    asyncio.run(p.observe(_post_edit_item(), row, {}, reserve, hard_stop=True))
    v = row["details"]["voice"]
    assert calls == [] and v["control_source"] == "hard_stop" and v["control"] is None


def test_a_target_that_shares_text_with_a_pinned_example_is_left_out_of_the_pairs():
    # circular evidence: a low distance would come from the copied example, not from the voice
    p, _, reserve = _probe(exemplars=[("ex-9", EDIT)])
    row = _cand_row()
    asyncio.run(p.observe(_post_edit_item(), row, {}, reserve))
    assert row["details"]["voice"]["target_overlap"] == ["ex-9"]
    details: dict = {}
    p.attach(details)
    assert details["voice"]["target_overlap"] == 1 and details["voice"]["paired"] == 0
    assert details["voice"]["result"] == "not_measured"
    assert releases.run_summary({"voice": details["voice"]})["voice"]["target_overlap"] == 1


def test_the_dry_run_adds_one_write_per_post_edit_item_of_a_tenant_release(monkeypatch):
    from tests.unit.test_aa900_w0_eval_interim import _estimate_on
    samples = [0.05] * 10
    est_t = _estimate_on(FakeStore(_golden(), release=_tenant_release(), cost_samples=samples), monkeypatch,
                         r2.R2Config(writer=WRITER, release_id="rel-1", cap_usd=5.0))
    est_0 = _estimate_on(FakeStore(_golden(post_edit_items=0), release=_tenant_release(), cost_samples=samples),
                         monkeypatch, r2.R2Config(writer=WRITER, release_id="rel-1", cap_usd=5.0))
    assert est_t["calibration_scope"] == "writer" and est_t["voice_items"] == 2 and est_0["voice_items"] == 0
    item = est_t["item_estimate"]["item_usd"]
    judge = r2.cfg.JUDGE_CALL_ESTIMATE_USD
    # two more planned items (write + judge each) and two voice writes
    assert abs(est_t["estimated_usd_max"] - est_0["estimated_usd_max"] - (2 * (item + 2 * judge) + 2 * item)) < 0.01
