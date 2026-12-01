// frontend/lib/voiceSummary.test.mjs
// AA-921 WM-28 (S300): the pure helpers of the voice summary section (Tenant 360 › Brand & voice) agree with the
// backend (services/writing_memory/preference.py: the switch, the thresholds, the open-cluster rule). Run:
// npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  PREF_SETTINGS_HREF, PREF_SUMMARY_SETTING, SUMMARY_WRITERS, draftBlock, runOutcome, summaryOpen, summaryTone,
} from "./writingMemory.ts";

const ON = { enabled: true, state: "ready", setting: PREF_SUMMARY_SETTING, min_signals: 4, min_pieces: 2,
  max_drafts_per_run: 10 };
const OFF = { ...ON, enabled: false, state: "needs_llm_path" };
const OK = { signals: 4, pieces: 2, need_signals: 4, need_pieces: 2, eligible: true };
const SHORT = { ...OK, signals: 2, eligible: false };
const sum = (status) => ({ rule_id: "r", writer: "t9_blog", status, shown_status: status, rule_text: "x",
  quarantined: false, lint_ok: true, failed_checks: [] });

test("writers and the setting match the backend", () => {
  assert.deepEqual([...SUMMARY_WRITERS], ["t2", "t9_blog", "t9_social"], "A1 gets no tenant summary");
  assert.equal(PREF_SUMMARY_SETTING, "cis.writing_memory.pref_summary_enabled");
  assert.ok(PREF_SETTINGS_HREF.includes("key=cis.writing_memory.pref_summary_enabled"));
});

test("a summary in play blocks a new draft; a rejected or quarantined one does not", () => {
  for (const s of ["candidate", "approved", "active"]) assert.equal(summaryOpen(sum(s)), true, s);
  for (const s of ["rejected", "expired"]) assert.equal(summaryOpen(sum(s)), false, s);
  assert.equal(summaryOpen(undefined), false);
});

test("draftBlock gives the reason in the API's order", () => {
  assert.equal(draftBlock(ON, OK, undefined, false), "no_permission");
  assert.equal(draftBlock(OFF, OK, undefined, true), "off");
  assert.equal(draftBlock(ON, OK, sum("candidate"), true), "open");
  assert.equal(draftBlock(ON, SHORT, undefined, true), "not_eligible");
  assert.equal(draftBlock(ON, undefined, undefined, true), "not_eligible");
  assert.equal(draftBlock(ON, OK, sum("rejected"), true), null);
});

test("tones: quarantined and rejected read as danger, active as success", () => {
  assert.equal(summaryTone("quarantined"), "danger");
  assert.equal(summaryTone("rejected"), "danger");
  assert.equal(summaryTone("active"), "success");
  assert.equal(summaryTone("candidate"), "warning");
});

test("a repeat click in the same minute reads 'already queued' (the API answers created=false)", () => {
  assert.equal(runOutcome({ job_id: "j", kind: "writing_memory_mine", created: true }), "queued");
  assert.equal(runOutcome({ job_id: "j", kind: "writing_memory_mine", created: false }), "already_queued");
});
