// frontend/lib/sentenceCut.test.mjs — AA-1428: "Remove this sentence" and the save that meets another person's, the pure
// parts (lib/sentenceCut.ts).
//   1. the text sent to the plan is the text in the editor, lists as lists;
//   2. several boxes are set at once, two highlights included; typing in one of them since the plan stops all of them;
//   3. Undo gives exactly the old edits back, other typing stays, and it is refused when the box itself was typed in;
//   4. a highlight that moved to another line is found where it is now;
//   5. my edits on another person's text: different days are put together, the same day is a clash with both texts, the
//      same edit is none, a day that is gone stops it;
//   6. every text is there in both languages, carries no issue id and never says that every place was found.
// Invented text only. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { columnValue, editorFields, placeNow, putBack, putSlots, rebase, untouched } from "./sentenceCut.ts";
import { PREAMBLE } from "./reviewDays.ts";

const day = (n, body, index = n - 1) => ({ index, day: n, last_day: n, title: `T${n}`, heading: `Day ${n} — T${n}`,
  heading_prefix: `Day ${n} — `, lead: "\n", body, trail: "\n\n", findings: 0, source_facts: [] });
const review = (bodies = ["One. Two.", "Three. Four."], summary = "A walk. A chapel.") => {
  const days = bodies.map((b, i) => day(i + 1, b));
  return { preamble: "", days, fields: { aa_summary: summary, aa_highlights: ["Falls", "Pier", "Inn", "Bell"],
    aa_itineraries: days.map((d) => d.heading + d.lead + d.body + d.trail).join("") } };
};
const edits = (over = {}) => ({ plain: { aa_summary: "A walk. A chapel.", aa_highlights: "Falls\n\nPier\nInn\nBell", seo_keywords_used: "walk",
  aa_itineraries: "ignored" }, edits: {}, titles: {}, ...over });
const box = (field, before, after, o = {}) => ({ field, day_index: null, item: null, before, after, leaning: [], ...o });

test("1. the plan reads what is in the editor", () => {
  const f = editorFields(review(), edits({ edits: { 1: "Three, typed." } }));
  assert.deepEqual(f.aa_highlights, ["Falls", "Pier", "Inn", "Bell"]);
  assert.match(f.aa_itineraries, /Day 2 — T2\nThree, typed\./);
  assert.match(f.aa_itineraries, /Day 1 — T1\nOne\. Two\./);
  assert.ok(!("seo_keywords_used" in f));
  assert.deepEqual(columnValue("aa_highlights", " a \n\nb"), ["a", "b"]);
});

test("2. all boxes or none", () => {
  const ws = review();
  const results = [box("aa_summary", "A walk. A chapel.", "A walk."), box("aa_highlights", "Pier", "", { item: 1 }),
    box("aa_highlights", "Bell", "", { item: 3 }), box("aa_itineraries", "One. Two.", "One.", { day_index: 0 })];
  const out = putSlots(ws, edits(), results);
  assert.equal(out.plain.aa_summary, "A walk.");
  assert.equal(out.plain.aa_highlights, "Falls\n\nInn");
  assert.deepEqual(out.edits, { 0: "One." });
  assert.equal(putSlots(ws, edits({ edits: { 0: "One. Two. And more." } }), results), null);
  assert.equal(putSlots(ws, edits({ plain: { ...edits().plain, aa_highlights: "Falls\nPiers\nInn\nBell" } }), results), null);
  const pre = putSlots({ ...ws, preamble: "Before. Text.\n\n" }, edits(), [box("aa_itineraries", "Before. Text.", "Before.")]);
  assert.deepEqual(pre.edits, { [PREAMBLE]: "Before." });
});

test("3. Undo", () => {
  const ws = review();
  const before = edits({ edits: { 1: "Three, typed." } });
  const results = [box("aa_summary", "A walk. A chapel.", "A walk."), box("aa_itineraries", "One. Two.", "One.", { day_index: 0 })];
  const after = putSlots(ws, before, results);
  const typed = { ...after, edits: { ...after.edits, 1: "Three, typed again." } };
  assert.equal(untouched(ws, typed, after, results), true);
  const back = putBack(typed, before, results);
  assert.deepEqual(back.edits, { 1: "Three, typed again." });
  assert.equal(back.plain.aa_summary, "A walk. A chapel.");
  assert.equal(untouched(ws, { ...after, edits: { ...after.edits, 0: "One. More." } }, after, results), false);
});

test("4. where a highlight is now", () => {
  const f = { field: "aa_highlights", day_index: null, item: 3, check: { sentence: "Bell" } };
  assert.equal(placeNow(edits(), f).item, 3);
  assert.equal(placeNow(edits({ plain: { aa_highlights: "Bell\nFalls" } }), f).item, 0);
  assert.equal(placeNow(edits(), { field: "aa_summary", day_index: null, item: null, check: { sentence: "x" } }).item, null);
});

test("5. my edits on the text another person saved", () => {
  const was = review();
  const now = review(["One. Two.", "Three, theirs."], "A walk, theirs.");
  let out = rebase(was, now, { aa_highlights: ["Falls"] }, { 0: "One, mine." }, {});
  assert.deepEqual(out.clashes, []);
  assert.match(out.fields.aa_itineraries, /One, mine\.[\s\S]*Three, theirs\./);
  out = rebase(was, now, { aa_summary: "A walk, mine." }, { 1: "Three, mine." }, {});
  assert.deepEqual(out.clashes, [{ field: "aa_summary", day: null, theirs: "A walk, theirs.", mine: "A walk, mine." },
    { field: "aa_itineraries", day: 2, theirs: "Three, theirs.", mine: "Three, mine." }]);
  assert.match(out.fields.aa_itineraries, /Three, mine\./);
  assert.deepEqual(rebase(was, now, { aa_summary: "A walk, theirs." }, {}, {}).clashes, []);
  assert.equal(rebase(was, review(["One. Two."]), {}, { 1: "Three, mine." }, {}), null);
  // the other person added a day in front: my day is found by its number, not its place
  const shifted = { ...now, days: [day(0, "Zero.", 0), day(1, "One. Two.", 1), day(2, "Three.", 2)] };
  assert.match(rebase(was, shifted, {}, { 0: "One, mine." }, {}).fields.aa_itineraries, /Day 1 — T1\nOne, mine\./);
  const renamed = rebase(was, { ...was, days: [{ ...was.days[0], heading: "Day 1 — Theirs" }, was.days[1]] }, {}, {}, { 0: "Mine" });
  assert.deepEqual(renamed.clashes, [{ field: "aa_itineraries", day: 1, theirs: "Theirs", mine: "Mine" }]);
});

test("6. the texts", () => {
  const src = readFileSync(fileURLToPath(new URL("../app/admin/review/sentenceCut.messages.ts", import.meta.url)), "utf8");
  const texts = src.slice(src.indexOf("export const CP"));
  assert.doesNotMatch(texts, /AA-\d+/);
  assert.match(texts, /Không tìm thấy câu giống hệt hoặc có cùng số\/tên\./);
  assert.doesNotMatch(texts, /all places|every place|no other place|nowhere else|tất cả các chỗ|mọi chỗ|không còn chỗ nào/i);
});
