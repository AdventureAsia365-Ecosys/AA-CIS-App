// frontend/lib/runVoice.test.mjs
// AA-921 WM-27 (S301): the tone of a tenant release's R2 voice line agrees with the backend result words
// (services/writing_memory/voice_eval.voice_summary). Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";

import { voiceTone } from "./writingMemory.ts";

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
