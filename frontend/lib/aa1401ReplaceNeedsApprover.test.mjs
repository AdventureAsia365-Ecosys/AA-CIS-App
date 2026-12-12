// frontend/lib/aa1401ReplaceNeedsApprover.test.mjs
// AA-1401: a published tour is replaced by an administrator or a content lead. When the staging list says the
// caller's Replace would be refused (replace_needs_approver, computed by the API), Duplicate Review leaves Replace out
// and a calm note explains Merge and Keep both (EN + VI, no issue ids). Display only: the API refuses on its own.
// Run: npm run test:unit (node --test with --experimental-strip-types).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf8");

test("Duplicate Review leaves Replace out when it needs an approver", async () => {
  const { decisionLabels } = await import("../app/admin/upload/stagingDecisions.ts");
  assert.deepEqual(Object.keys(decisionLabels({ replace_needs_approver: true })), ["bypass", "merge", "keep_both"]);
  assert.deepEqual(Object.keys(decisionLabels({ replace_needs_approver: true, matched_other_provider: true })),
    ["bypass", "merge", "create_new", "keep_both"]);
  // a caller who may replace keeps the four choices (the AA-1187 order)
  assert.deepEqual(Object.keys(decisionLabels({ replace_needs_approver: false })),
    ["bypass", "merge", "replace", "keep_both"]);
  assert.deepEqual(Object.keys(decisionLabels({})), ["bypass", "merge", "replace", "keep_both"]);
  // a deleted or hand-made match keeps its own choices
  assert.deepEqual(Object.keys(decisionLabels({ matched_deleted: true, replace_needs_approver: true })),
    ["bypass", "restore", "create_new"]);
  assert.deepEqual(Object.keys(decisionLabels({ matched_hand_made: true, replace_needs_approver: true })),
    ["bypass", "create_new"]);
});

test("the row explains who replaces, in English and Vietnamese, in a muted note", () => {
  const page = read("../app/admin/upload/MatchNote.tsx");
  assert.match(page, /!!item\.replace_needs_approver && !item\.matched_deleted && !item\.matched_hand_made/);
  assert.match(page, /t\("replaceNeedsApprover"\)/);
  assert.match(page, /data-testid="replace-needs-approver"[\s\S]{0,200}color: K\.muted/);
  const lines = read("../app/admin/upload/messages.ts").split("\n")
    .filter(l => l.trim().startsWith("replaceNeedsApprover:"));
  assert.equal(lines.length, 2, "replaceNeedsApprover in EN and VI");
  for (const l of lines) assert.doesNotMatch(l, /AA-\d+/);
});
