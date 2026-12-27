// frontend/lib/regenerateRefusal.test.mjs — AA-1305: a refused Regenerate says why. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { regenerateRefusal } from "./regenerateRefusal.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(`../app/admin/review/${rel}`, import.meta.url)), "utf8");
const refused = { code: "tours_refused", message: "Already rewriting.", tours: [{ tour_id: "t", name: "T", reason: "in_progress" }] };

test("a tour being rewritten reads in the page's words, else in the server's", () => {
  assert.equal(regenerateRefusal(refused, "đang được viết lại"), "đang được viết lại");
  assert.equal(regenerateRefusal(refused), "Already rewriting.");
});

test("every other refusal keeps the server's text, and no text leaves the page's fallback", () => {
  assert.equal(regenerateRefusal({ code: "daily_ai_limit", message: "Limit reached." }, "x"), "Limit reached.");
  assert.equal(regenerateRefusal("Plain text", "x"), "Plain text");
  for (const none of [undefined, null, "", {}, { message: 5 }, [{ msg: "bad" }]]) assert.equal(regenerateRefusal(none, "x"), null);
});

test("the page has the words in both languages and also tells a refusal when other tours started", () => {
  assert.equal(read("messages.ts").match(/regenInProgress:/g)?.length, 2);
  assert.match(read("RegenerateModal.tsx"), /inProgressMessage: t\("regenInProgress"\)/);
  assert.match(read("RegenerateModal.tsx"), /if \(errors\.length > 0\) toast\.error/);
});
