// frontend/lib/runVoice.test.mjs
// AA-921 WM-27 (S301): the tone of a tenant release's R2 voice line agrees with the backend result words
// (services/writing_memory/voice_eval.voice_summary). Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";

import { voiceFacts, voiceTone } from "./writingMemory.ts";

test("a lower distance with no copied example is green", () => {
  assert.equal(voiceTone({ result: "lower", paired: 2, lower: 2, candidate_mean: 0.3, control_mean: 0.5 }), "success");
});

test("a copied example or no gain is red, whatever the distances", () => {
  assert.equal(voiceTone({ result: "carried_over", carried_over: 1, candidate_mean: 0.1, control_mean: 0.9 }), "danger");
  assert.equal(voiceTone({ result: "not_lower", paired: 2, candidate_mean: 0.6, control_mean: 0.5 }), "danger");
});

test("nothing measured, or no voice block, is muted", () => {
  assert.equal(voiceTone({ result: "not_measured", paired: 0 }), "muted");
  assert.equal(voiceTone(undefined), "muted");
  assert.equal(voiceTone(null), "muted");
});

test("the voice line's numbers: measured only with a pair and both means; copies and overlaps counted", () => {
  assert.deepEqual(voiceFacts({ result: "lower", paired: 2, lower: 1, candidate_mean: 0.25, control_mean: 0.5 }),
    { line: ["0.250", "0.500", 1, 2], copied: 0, overlap: 0 });
  assert.deepEqual(voiceFacts({ result: "not_measured", paired: 0, carried_over: 1, target_overlap: 2 }),
    { line: null, copied: 1, overlap: 2 });
});
