// frontend/lib/aa1491DuplicateReview.test.mjs — AA-1491: many rows of Duplicate Review with one decision. The rules of the
// plan, the match list, and the calls: one request per row, a failed row never stops the next. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { bulkPlan, parseMatchList } from "../app/admin/upload/reviewRows.ts";
import { decisionLabels } from "../app/admin/upload/stagingDecisions.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(`../app/admin/upload/${rel}`, import.meta.url)), "utf8");
const row = (id, more = {}) => ({ staging_id: id, matched_tour_id: `t-${id}`, incoming: {}, existing: {}, ...more });
const ids = (plan) => plan.rows.map((r) => r.staging_id);

test("a bulk decision takes only the rows that offer it and counts the others", () => {
  const rows = [
    row("a"), row("deleted", { matched_deleted: true }), row("hand", { matched_hand_made: true }),
    row("approver", { replace_needs_approver: true }), row("file", { matched_tour_id: null }), row("sent"),
  ];
  const replace = bulkPlan(rows, "replace", { sent: true });
  assert.deepEqual(ids(replace), ["a"]);
  assert.equal(replace.left, 4);
  assert.deepEqual(ids(bulkPlan(rows, "merge", { sent: true })), ["a", "approver"]);
  assert.deepEqual(ids(bulkPlan(rows, "create_new", { sent: true })), ["deleted", "hand", "file"]);
});

test("a row whose request failed can be sent again", () => {
  assert.deepEqual(ids(bulkPlan([row("a"), row("b")], "replace", { a: true, b: false })), ["b"]);
});

test("the confirm warns about much shorter itineraries, low likeness and one tour replaced twice", () => {
  const rows = [
    row("a", { much_shorter: true }), row("b", { low_likeness: true }),
    row("c", { matched_tour_id: "v1", matched_source_group_id: "g" }), row("d", { matched_tour_id: "v2", matched_source_group_id: "g" }),
  ];
  const { shorter, low, same } = bulkPlan(rows, "replace");
  assert.deepEqual({ shorter, low, same }, { shorter: 1, low: 1, same: 2 });
  const create = bulkPlan(rows, "create_new");
  assert.deepEqual([ids(create), create.shorter, create.low, create.same], [["b"], 0, 0, 0]);
});

test("low likeness offers Create a new tour", () => {
  assert.ok("create_new" in decisionLabels(row("a", { low_likeness: true })));
  assert.ok(!("create_new" in decisionLabels(row("a", { low_likeness: false }))));
});

test("a match list is read from commas, tabs, semicolons or spaces; a wrong line is named", () => {
  assert.deepEqual(parseMatchList("NEW-1, id-1\r\n\nNEW-2\tid-2\nNEW-3;id-3 \n"), {
    pairs: [{ sku: "NEW-1", tour_id: "id-1" }, { sku: "NEW-2", tour_id: "id-2" }, { sku: "NEW-3", tour_id: "id-3" }], bad: null,
  });
  assert.equal(parseMatchList("NEW-1, id-1\n\nNEW-2").bad, 3);
  assert.equal(parseMatchList("NEW-1 id-1 more").bad, 1);
  assert.deepEqual(parseMatchList("  \n"), { pairs: [], bad: null });
});

test("the preview, the tab choice and the save send the same match list", () => {
  assert.match(read("importApi.ts"), /dry_run: dryRun, tabs, matches \}/);
  assert.equal(read("useImport.ts").match(/tabs: f\.tabs, matches: f\.matches/g).length, 2);
  assert.match(read("WorkbookTabsPanel.tsx"), /tabs: chosen, matches: file\.matches/);
});

test("a bulk action uses the decision call of one row, row after row", () => {
  const src = read("useDecisions.ts");
  assert.match(src, /for \(const \[i, order\] of orders\.entries\(\)\)[\s\S]*await sendOne\(order\)/);
  assert.match(src, /sendDecision\(item, decision, choice\.merge, handMade\)/);
  assert.doesNotMatch(src, /fetch\(/);
});

test("both languages carry the same words, and the new reasons have a label", () => {
  const [en, vi] = read("DuplicateReview.messages.ts").split("\n  },\n")
    .map((part) => [...part.matchAll(/^ {4}(\w+):/gm)].map((m) => m[1]));
  assert.ok(en.length > 50);
  assert.deepEqual(vi, en);
  for (const key of ["r_similar_itinerary", "r_match_list"]) {
    assert.equal(read("PreviewOutcome.messages.ts").split(`    ${key}: `).length, 3, key);
  }
});
