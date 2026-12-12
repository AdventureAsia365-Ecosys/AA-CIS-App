// frontend/lib/reviewWorkspace.test.mjs
// AA-1376 (S305 UX rework) — the Review Queue workspace helpers (lib/reviewWorkspace.ts). Checks:
//   1. relocateSpans follows a span while the text around it changes, drops it once its words are rewritten, and
//      counts code points (an emoji before a span does not shift it); cpToUnit turns code points into UTF-16 units;
//   2. navFindings orders the findings as the page reads: itinerary-wide, before Day 1, each day (heading, then text
//      in text order), then the other fields in tab order; stepIndex wraps both ways;
//   3. progress counts the days with a finding and every finding;
//   4. publishBlock gives one reason in step order; stepStates marks the first step not done as current;
//   5. wordDiff marks an appended stray word as added and keeps the rest the same;
//   6. dayChanges pairs days by their number (a renamed day is one change), skips unchanged days and trailing blank
//      lines, and lists a removed day; fieldChanges compares lists item by item;
//   7. workspaceAccess opens only a pending review for editing and publishing (a published, superseded, approved or
//      rejected review is read only, whatever the role).
// Invented text only. Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";
import {
  cpToUnit, dayBlocks, dayChanges, fieldChanges, fieldText, navFindings, progress, publishBlock, relocateSpans,
  reviewClosed, stepIndex, stepStates, wordDiff, workspaceAccess,
} from "./reviewWorkspace.ts";

const f = (o) => ({ day: null, day_index: null, field: "aa_itineraries", item: null, start: null, end: null,
  code: "X", severity: "warning", message: "m", part: null, ...o });

test("1. relocateSpans follows the words, drops rewritten ones, counts code points", () => {
  const orig = "A stunning walk to the stunning lake.";
  const spans = [{ start: 2, end: 10 }, { start: 23, end: 31 }];
  assert.deepEqual(relocateSpans(orig, orig, spans), spans);
  // Text added before the first span: both spans move, each to its own occurrence.
  const moved = relocateSpans(orig, "Today: a stunning walk to the stunning lake.", spans);
  assert.deepEqual(moved, [{ start: 9, end: 17 }, { start: 30, end: 38 }]);
  // Both words rewritten: neither span is shown any more.
  assert.deepEqual(relocateSpans(orig, "A fine walk to the fine lake.", spans), [null, null]);
  // Code points: the emoji is one character for the API's offsets.
  const emoji = "🌄 A stunning walk";
  assert.deepEqual(relocateSpans(emoji, `x${emoji}`, [{ start: 4, end: 12 }]), [{ start: 5, end: 13 }]);
  assert.equal(cpToUnit(emoji, 4), 5);
  assert.equal(cpToUnit("plain", 3), 3);
  assert.deepEqual(relocateSpans("abc", "abc!", [{ start: 2, end: 2 }]), [null]);
});

test("2. navFindings reads like the page; stepIndex wraps", () => {
  const list = [
    f({ field: "seo_meta", code: "META" }),
    f({ day_index: 1, start: 30, end: 35, code: "B2" }),
    f({ day_index: 1, start: 3, end: 8, code: "B1" }),
    f({ day_index: 1, start: 0, end: 4, part: "heading", code: "H1" }),
    f({ day_index: 0, start: 5, end: 9, code: "A" }),
    f({ start: 1, end: 3, code: "PRE" }),
    f({ code: "TOUR" }),
    f({ field: "aa_name", code: "NAME" }),
  ];
  const nav = navFindings(list);
  assert.deepEqual(nav.map((n) => n.finding.code), ["TOUR", "PRE", "A", "H1", "B1", "B2", "NAME", "META"]);
  assert.deepEqual(nav[3].target, { kind: "heading", dayIndex: 1 });
  assert.deepEqual(nav[7].target, { kind: "field", field: "seo_meta" });
  assert.equal(new Set(nav.map((n) => n.key)).size, nav.length, "keys are unique");
  assert.equal(stepIndex(3, null, 1), 0);
  assert.equal(stepIndex(3, null, -1), 2);
  assert.equal(stepIndex(3, 2, 1), 0);
  assert.equal(stepIndex(3, 0, -1), 2);
  assert.equal(stepIndex(0, null, 1), null);
});

test("3. progress counts days with a finding and every finding", () => {
  const ws = { days: [], findings: [
    f({ day_index: 1, start: 0, end: 2 }), f({ day_index: 1, start: 4, end: 6 }), f({ day_index: 3, start: 0, end: 1 }),
    f({ start: 0, end: 1 }), f({ field: "seo_meta" }), f({}),
  ] };
  assert.deepEqual(progress(ws), { days: 3, findings: 6 });
});

test("4. publishBlock follows the steps; stepStates marks the current step", () => {
  const base = { dirty: false, hasDraft: true, mustFix: 0, attest: true, confirmed: true, checksPassed: false };
  assert.equal(publishBlock(base), null);
  assert.equal(publishBlock({ ...base, dirty: true, mustFix: 2 }), "unsaved");
  assert.equal(publishBlock({ ...base, hasDraft: false }), "noDraft");
  assert.equal(publishBlock({ ...base, mustFix: 1 }), "mustFix");
  assert.equal(publishBlock({ ...base, confirmed: false }), "confirm");
  assert.equal(publishBlock({ ...base, attest: false }), "attestOff");
  assert.equal(publishBlock({ ...base, attest: false, checksPassed: true }), null);
  assert.deepEqual(stepStates({ ...base, dirty: true, confirmed: false }),
    { fix: "done", save: "current", confirm: "todo", publish: "todo" });
  assert.deepEqual(stepStates({ ...base, mustFix: 1 }), { fix: "current", save: "done", confirm: "done", publish: "todo" });
  assert.deepEqual(stepStates(base), { fix: "done", save: "done", confirm: "done", publish: "current" });
});

test("5. wordDiff marks an appended stray word", () => {
  const before = "Overnight: Tarnwick Lodge. Meals: breakfast.";
  const pieces = wordDiff(before, `${before} gentle`);
  assert.deepEqual(pieces, [{ text: before, kind: "same" }, { text: " gentle", kind: "add" }]);
  const swap = wordDiff("a stunning view", "a fine view");
  assert.deepEqual(swap, [
    { text: "a ", kind: "same" }, { text: "stunning", kind: "del" }, { text: "fine", kind: "add" },
    { text: " view", kind: "same" },
  ]);
  assert.deepEqual(wordDiff("", ""), []);
  assert.deepEqual(wordDiff("x", ""), [{ text: "x", kind: "del" }]);
});

test("6. dayChanges pairs days by number; fieldChanges compares lists", () => {
  const before = "Intro line.\n\nDay 1 — Arrive in Quillmoor\nMeet at the inn.\n\nDay 2 — Ridge\nA stunning walk.\n\n"
    + "Day 3 — Depart\nFly home.";
  const after = "Intro line.\n\nDay 1 — Arrive in Quillmoor\nMeet at the inn.\n\n\nDay 2 — Larkspur ridge\nA fine walk.\n\n"
    + "Day 3 — Depart\nFly home. gentle";
  assert.deepEqual(dayBlocks(before).map((b) => b.key), ["before", "1", "2", "3"]);
  const changes = dayChanges(before, after);
  assert.deepEqual(changes.map((c) => c.key), ["2", "3"], "Day 1 differs only by a blank line");
  assert.equal(changes[0].label, "Day 2 — Larkspur ridge");
  assert.ok(changes[1].pieces.some((p) => p.kind === "add" && p.text.includes("gentle")));
  const removed = dayChanges("Day 1 — A\nx\n\nDay 2 — B\ny", "Day 1 — A\nx");
  assert.deepEqual(removed.map((c) => [c.key, c.after]), [["2", ""]]);
  assert.deepEqual(dayBlocks("## Day 4-5: Merrow\nTwo days.").map((b) => b.key), ["4-5"]);

  assert.equal(fieldText(["a", "b"]), "a\nb");
  assert.equal(fieldText('["a","b"]'), "a\nb");
  assert.equal(fieldText(null), "");
  const fc = fieldChanges(
    { aa_name: "Lakes", aa_highlights: ["Ridge walk", "Boat"], seo_meta: "Short." },
    { aa_name: "Lakes", aa_highlights: '["Ridge walk","Boat ride"]', seo_meta: "Short. " },
  );
  assert.deepEqual(fc.map((c) => c.field), ["aa_highlights"]);
});

test("1b. relocateSpans: one of two flagged words rewritten keeps the other; two findings on one word share it", () => {
  const orig = "A stunning walk to the stunning lake.";
  const spans = [{ start: 2, end: 10 }, { start: 23, end: 31 }];
  assert.deepEqual(relocateSpans(orig, "A fine walk to the stunning lake.", spans), [null, { start: 19, end: 27 }]);
  assert.deepEqual(relocateSpans(orig, "A stunning walk to the lake.", spans), [{ start: 2, end: 10 }, null]);
  const same = [{ start: 2, end: 10 }, { start: 2, end: 10 }];
  assert.deepEqual(relocateSpans(orig, `${orig} More.`, same), same);
});

test("7. workspaceAccess: only a pending review is editable", () => {
  const editor = { canWrite: true, canAct: true, canPublish: true, draftConflict: false, reviewStatus: "pending" };
  assert.deepEqual(workspaceAccess(editor),
    { readOnly: false, closed: false, canLabel: true, mayPublish: true, refusal: null });
  for (const status of ["superseded", "approved", "rejected", "dismissed"]) {
    assert.equal(reviewClosed(status), true);
    assert.deepEqual(workspaceAccess({ ...editor, reviewStatus: status }),
      { readOnly: true, closed: true, canLabel: true, mayPublish: false, refusal: null });
  }
  assert.equal(reviewClosed("pending"), false);
  assert.equal(workspaceAccess({ ...editor, canWrite: false }).readOnly, true);
  assert.equal(workspaceAccess({ ...editor, draftConflict: true }).readOnly, true);
  assert.equal(workspaceAccess({ ...editor, canAct: false, canPublish: false }).mayPublish, false);
  assert.equal(workspaceAccess({ ...editor, canAct: false }).mayPublish, true);
});

test("7b. AA-1407 workspaceAccess: a refused publish shows who approves instead of the button", () => {
  const writer = { canWrite: true, canAct: true, canPublish: false, draftConflict: false, reviewStatus: "pending" };
  assert.deepEqual(workspaceAccess({ ...writer, publishRefusal: "approval_required" }),
    { readOnly: false, closed: false, canLabel: true, mayPublish: false, refusal: "approval_required" });
  assert.equal(workspaceAccess({ ...writer, publishRefusal: null }).mayPublish, true);
  // an older API without the flag keeps the button (the API refuses with its message)
  assert.equal(workspaceAccess(writer).mayPublish, true);
  assert.equal(workspaceAccess(writer).refusal, null);
  // a closed review shows neither
  assert.deepEqual(workspaceAccess({ ...writer, reviewStatus: "approved", publishRefusal: "approval_required" }),
    { readOnly: true, closed: true, canLabel: true, mayPublish: false, refusal: null });
});
