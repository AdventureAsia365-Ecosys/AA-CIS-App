// frontend/lib/aa1488ImportNothingLost.test.mjs — AA-1488: nothing is lost silently at import. No decision is preselected
// in Duplicate Review (the old default discarded the row), a row nobody decided can be opened again, every skipped row is
// listed after the save, and the other tabs of a workbook stay reachable. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { canConfirm, decidedRows, decisionLabels } from "../app/admin/upload/stagingDecisions.ts";
import { outcomeLists, rowPlace } from "../app/admin/upload/uploadOutcome.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(`../app/admin/upload/${rel}`, import.meta.url)), "utf8");
const rows = [{ staging_id: "a" }, { staging_id: "b" }, { staging_id: "c" }];

test("a row nobody decided is never sent, and Confirm needs at least one decision", () => {
  assert.deepEqual(decidedRows(rows, {}), []);
  assert.equal(canConfirm(false, rows, {}, {}), false);
  assert.deepEqual(decidedRows(rows, { b: "replace", c: "bypass" }, { c: true }), [rows[1]]);
  assert.equal(canConfirm(false, rows, { b: "replace" }, {}), true);
  assert.equal(canConfirm(false, rows, { b: "replace" }, {}, { b: true }), false);
  assert.equal(canConfirm(false, rows, { b: "merge" }, { b: { ready: false } }), false);
  assert.equal(canConfirm(false, rows, { b: undefined }, {}), false);
  const src = read("DuplicateReview.tsx") + read("ReviewCells.tsx");
  assert.doesNotMatch(src, /\?\? "bypass"/);
  assert.match(src, /<option value="">\{t\("decLater"\)\}<\/option>/);
});

test("Create a new tour is offered when the row may be another tour", () => {
  for (const why of ["matched_other_name", "twice_in_file"]) {
    assert.ok("create_new" in decisionLabels({ [why]: true }), why);
    assert.ok("create_new" in decisionLabels({ [why]: true, replace_needs_approver: true }), why);
  }
  assert.ok(!("create_new" in decisionLabels({ matched_tour_id: "t1" })));
  assert.deepEqual(Object.keys(decisionLabels({ matched_tour_id: null })), ["bypass", "create_new"]);
});

test("every skipped row is listed with its place and reason after the save", () => {
  const skipped = [{ src_name: "Amber Quay", country: null, source_tab: "North", source_row_from: 12, reason: "empty_itinerary" }];
  assert.deepEqual(outcomeLists({ blocked_tours: skipped }).map((l) => [l.kind, l.rows.length]), [["needs", 1]]);
  assert.equal(rowPlace(skipped[0], (n) => `row ${n}`), "North, row 12");
  assert.equal(rowPlace({ src_name: "x", country: null, reason: "y" }, String), "");
  assert.match(read("FileCard.tsx"), /<PreviewOutcome result=\{\{ blocked_tours: file\.commitResult\?\.skipped_rows, check_tours: file\.commitResult\?\.check_rows \}\} \/>/);
  const words = read("PreviewOutcome.messages.ts");
  for (const r of ["r_same_itinerary", "r_insert_failed", "r_duplicate_in_file", "r_sku_shared"]) {
    assert.equal(words.split(`${r}:`).length, 3, `${r} in EN and VI`);
  }
});

test("a file imported before still shows its tabs, and waiting rows can be opened again", () => {
  assert.match(read("WorkbookTabsPanel.tsx"), /file\.status === "parsed" \|\| file\.status === "blocked-file"/);
  assert.match(read("ImportFlow.tsx"), /<WaitingReview openIds=\{flow\.dupBatchIds\}/);
  assert.match(read("WaitingReview.tsx"), /fetch\("\/api\/admin\/upload-staging"\)/);
});
