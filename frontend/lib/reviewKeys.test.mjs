// frontend/lib/reviewKeys.test.mjs — AA-1303: the neighbours of a record. The keys: lib/kitShortcuts.test.mjs and
// tests/e2e/admin-routes/review-panel.spec.ts. Run: npm run test:unit
import assert from "node:assert/strict";
import { test } from "node:test";
import { neighbours } from "./reviewKeys.ts";

test("neighbours follow the list and stop at its ends", () => {
  const ids = ["a", "b", "c"];
  assert.deepEqual(neighbours(ids, "a"), { index: 0, prev: null, next: "b" });
  assert.deepEqual(neighbours(ids, "b"), { index: 1, prev: "a", next: "c" });
  assert.deepEqual(neighbours(ids, "c"), { index: 2, prev: "b", next: null });
  assert.deepEqual(neighbours(["a"], "a"), { index: 0, prev: null, next: null });
});

test("a record that is not in the list goes to the first one; an empty list goes nowhere", () => {
  assert.deepEqual(neighbours(["a", "b"], "x"), { index: -1, prev: null, next: "a" });
  assert.deepEqual(neighbours([], "x"), { index: -1, prev: null, next: null });
});
