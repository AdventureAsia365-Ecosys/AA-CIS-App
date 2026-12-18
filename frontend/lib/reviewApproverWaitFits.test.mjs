// frontend/lib/reviewApproverWaitFits.test.mjs
// S312 (live UI check of the approver note): on the Review Queue, "Waiting for <assignee>, due <date>" sat inside the
// Actions cell's one-line button row (white-space: nowrap) and ran past the table's right edge at 1440 px. The note now
// renders on its own line under Dismiss / Reject and wraps inside a bounded width.
// Run: npm run test:unit (node --test with --experimental-strip-types).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf8");

test("the approver note is not inside the non-wrapping button row", () => {
  const page = read("../app/admin/review/RowActions.tsx");   // AA-1302: the Actions cell moved out of page.tsx
  const row = page.indexOf('whiteSpace: "nowrap", flexWrap: "nowrap"');
  assert.ok(row > 0, "the Actions cell keeps its one-line button row");
  const rowEnd = page.indexOf("</div>", row);
  const note = page.indexOf("<ApproverWait", row);
  assert.ok(note > rowEnd, "ApproverWait renders after the button row closes");
  assert.ok(!page.slice(row, rowEnd).includes("ApproverWait"), "no approver note inside the nowrap row");
});

test("the approver note wraps inside a bounded width", () => {
  const modal = read("../app/admin/review/AssignModal.tsx");
  const start = modal.indexOf('data-testid="review-approver-wait"');
  assert.ok(start > 0);
  const style = modal.slice(start, modal.indexOf(">", modal.indexOf("}}", start)));
  assert.match(style, /whiteSpace: "normal"/);
  assert.match(style, /maxWidth: WAIT_MAX_WIDTH/);
  assert.match(style, /overflowWrap: "anywhere"/);
  assert.match(modal, /const WAIT_MAX_WIDTH = \d+;/);
});
