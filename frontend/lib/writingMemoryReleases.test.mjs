// frontend/lib/writingMemoryReleases.test.mjs
// AA-919 WM-22: the pure helpers of the Releases tab (lib/writingMemory.ts) agree with the backend rules
// (services/writing_memory/releases.py: TRANSITIONS, the route guards, evidence_problem). Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  CHECK_CODE_LABELS, EVIDENCE_NEEDED, actorLabel, checkSentence, checkTone, evidenceOk, evidenceWord, isUuid,
  kappaBar, monthStart, releaseActions, releaseTone,
} from "./writingMemory.ts";

const run = (run_kind, verdict, extra = {}) => ({ run_kind, verdict, finished: true, ...extra });

test("evidence needed per content class matches attach_evidence", () => {
  assert.deepEqual(EVIDENCE_NEEDED.empty, ["r0", "eval"]);
  assert.deepEqual(EVIDENCE_NEEDED.lexicon_only, ["r0"]);
  assert.deepEqual(EVIDENCE_NEEDED.repair_hint_only, ["eval", "shadow"]);
  assert.deepEqual(EVIDENCE_NEEDED.rules, ["eval", "shadow"]);
});

test("an evidence run passes only with the kind and verdict evidence_problem accepts", () => {
  assert.equal(evidenceOk("r0", run("r0_replay", "pass"), "empty"), true);
  assert.equal(evidenceOk("r0", run("r0_replay", "fail"), "empty"), false);
  assert.equal(evidenceOk("eval", run("baseline_import", "baseline"), "empty"), true);
  assert.equal(evidenceOk("eval", run("baseline_import", "baseline"), "rules"), false, "baseline only for empty");
  assert.equal(evidenceOk("eval", run("r2", "pass"), "rules"), true);
  assert.equal(evidenceOk("shadow", run("shadow", "pass"), "rules"), true);
  assert.equal(evidenceOk("r0", run("r0_replay", "pass", { finished: false }), "empty"), false, "unfinished");
  assert.equal(evidenceOk("r0", null, "empty"), false);
});

test("evidence words for the list", () => {
  assert.equal(evidenceWord("r0", null, "empty"), "—");
  assert.equal(evidenceWord("r0", run(null, null, { missing: true, finished: false }), "empty"), "missing");
  assert.equal(evidenceWord("r0", run("r0_replay", "pass", { finished: false }), "empty"), "running");
  assert.equal(evidenceWord("r0", run("r0_replay", "pass"), "empty"), "passed");
  assert.equal(evidenceWord("eval", run("baseline_import", "baseline"), "empty"), "baseline");
  assert.equal(evidenceWord("eval", run("r2", "fail"), "rules"), "failed");
});

test("actions per status follow the backend transitions", () => {
  const a = (status, previous_release_id = null) => releaseActions({ status, previous_release_id });
  assert.deepEqual(a("draft"), { evidence: true, approve: false, activate: false, rollback: false, reject: true });
  assert.deepEqual(a("evaluated"), { evidence: true, approve: true, activate: false, rollback: false, reject: true });
  assert.deepEqual(a("approved"), { evidence: false, approve: false, activate: true, rollback: false, reject: true });
  assert.equal(a("active").rollback, false, "release 0 has no previous: the switch is the answer");
  assert.equal(a("active", "x").rollback, true);
  for (const s of ["retired", "rejected"])
    assert.deepEqual(a(s, "x"), { evidence: false, approve: false, activate: false, rollback: false, reject: false });
});

test("small formatters", () => {
  assert.equal(actorLabel("admin:11111111-2222-3333-4444-555555555555"), "admin 11111111");
  assert.equal(actorLabel("11111111-2222-3333-4444-555555555555"), "admin 11111111");
  assert.equal(actorLabel("agent:s252-aa919"), "agent:s252-aa919");
  assert.equal(actorLabel(null), "—");
  assert.equal(monthStart("2026-10"), "2026-10-01");
  assert.equal(monthStart("2026-13"), null);
  assert.equal(monthStart(""), null);
  assert.equal(isUuid(" 11111111-2222-3333-4444-555555555555 "), true);
  assert.equal(isUuid("nope"), false);
  assert.equal(releaseTone("active"), "success");
  assert.equal(releaseTone("rejected"), "danger");
});

// AA-920 WM-25: the "Check now" card of the release drawer (POST /releases/{id}/post-activation-check, DRY RUN).
test("check verdict tones and sentences follow post_activation.verdict", () => {
  assert.equal(checkTone("pass"), "success");
  assert.equal(checkTone("violation"), "danger");
  assert.equal(checkTone("pending"), "warning");
  assert.equal(checkTone("not_applicable"), "neutral");
  const base = { n: 20, checked: 7, carried: 5 };
  assert.match(checkSentence({ ...base, verdict: "not_applicable", reason: "never activated" }), /never active/);
  assert.match(checkSentence({ ...base, verdict: "not_applicable" }), /empty release/);
  assert.match(checkSentence({ ...base, verdict: "violation" }), /moved nothing/);
  assert.equal(checkSentence({ ...base, carried: 20, verdict: "pass" }),
    "20 writes carry this release and none breaks a hard stop.");
  assert.equal(checkSentence({ ...base, verdict: "pending" }),
    "5 of the 20 writes needed carry this release so far, none breaking a hard stop (7 writes read).");
  assert.match(checkSentence({ n: 20, checked: 0, verdict: "pending" }), /^0 of the 20/, "a missing count reads 0");
});

test("every violation code check_write emits has a label, and no label names an issue id", () => {
  for (const code of ["qa_trace", "tenant_leak", "fingerprint_mismatch"]) assert.ok(CHECK_CODE_LABELS[code], code);
  for (const label of Object.values(CHECK_CODE_LABELS)) assert.doesNotMatch(label, /\b(AA|WM)-\d+/);
});

// AA-921 S302: the judge-calibration bar is three admin settings; the run card renders the run's own bar
test("kappaBar reads the run's bar and refuses a malformed one", () => {
  const bar = { min_kappa: 0.7, min_pairs: 20, min_per_label: 4 };
  assert.deepEqual(kappaBar({ calibration_bar: bar }), bar);
  assert.equal(kappaBar({}), null);
  assert.equal(kappaBar(null), null);
  assert.equal(kappaBar({ calibration_bar: { min_kappa: "0.7", min_pairs: 20, min_per_label: 4 } }), null);
  assert.equal(kappaBar({ calibration_bar: { min_kappa: 0.7, min_pairs: 20 } }), null);
});

test("the Releases copy states no kappa bar number: it renders the run's bar (EN and VI)", () => {
  const src = readFileSync(new URL("../app/admin/lab/writing-memory/releases.messages.ts", import.meta.url), "utf8");
  const lines = src.split("\n").filter((l) => /kappa|ngưỡng|cặp|pairs|label/i.test(l));
  for (const l of lines) assert.doesNotMatch(l, /(>=|Under|Dưới)\s*\d/, l.trim());
  for (const key of ["kappaCounts", "kappaNotCounts", "kappaBelow"]) {
    const n = src.split(`${key}: (b: KappaBar | null`).length - 1;
    assert.equal(n, 2, `${key} takes the bar in EN and VI`);
  }
});
