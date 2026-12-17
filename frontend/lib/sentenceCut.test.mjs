// frontend/lib/sentenceCut.test.mjs — AA-1428: "Remove this sentence" and the save that meets another person's, the pure
// parts (lib/sentenceCut.ts).
//   1. the text sent to the plan is the text in the editor, lists as lists;
//   2. several boxes are set at once, two highlights included; typing in one of them since the plan stops all of them;
//   3. Undo gives exactly the old edits back, other typing stays, and it is refused when the box itself was typed in;
//   4. a highlight that moved to another line is found where it is now, never on a line that only holds its words;
//   5. my edits on another person's text: different days are put together, the same day is a clash with both texts, the
//      same edit is none, a day that is gone stops it;
//   6. a day is found by its text after days were added, removed or renumbered, or share a number; else nothing is saved;
//   7. several removals before one save: every place to edit stays listed until it is done, Undo goes back one at a time;
//   8. every text is there in both languages, carries no issue id and never says that every place was found.
// Invented text only. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
  columnValue, editorFields, openTodos, placeNow, putBack, putSlots, rebase, undoable, untouched,
} from "./sentenceCut.ts";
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
const box = (field, before, after, o = {}) => ({ field, day_index: null, item: null, before, after, leaning: [], half: [], ...o });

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

test("4b. the line that is the sentence, not a line with the same words in it", () => {
  const at = (item, sentence, lines) => placeNow(edits({ plain: { aa_highlights: lines.join("\n") } }),
    { field: "aa_highlights", day_index: null, item, check: { sentence } }).item;
  const [long, short] = ["Hanoi Old Quarter food tour", "Hanoi Old Quarter"];
  assert.equal(at(1, short, [long, short]), 1);
  assert.equal(at(0, long, [long, short]), 0);
  assert.equal(at(2, short, [long, short]), 1);                      // moved up
  assert.equal(at(1, short, [short, short]), 1);                     // its own line first
  assert.equal(at(1, short, [long, "Hanoi old lanes"]), 1);          // edited by hand: never the other highlight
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

/** A review of [day number, body] pairs. */
const numbered = (...days) => {
  const list = days.map(([n, body], i) => day(n, body, i));
  return { preamble: "", days: list, fields: { aa_itineraries: list.map((d) => d.heading + d.lead + d.body + d.trail).join("") } };
};
const bodiesOf = (out) => [...out.fields.aa_itineraries.matchAll(/Day (\d+) — [^\n]*\n([^\n]*)/g)].map((m) => [Number(m[1]), m[2]]);

test("6a. a day that was added, removed or renumbered: my edit stays with its text", () => {
  const was = numbered([1, "One."], [2, "Two."], [3, "Three."]);
  const mine = { 2: "Three, cut." };
  let out = rebase(was, numbered([1, "Zero."], [2, "One."], [3, "Two."], [4, "Three."]), {}, mine, {});
  assert.deepEqual([bodiesOf(out), out.clashes], [[[1, "Zero."], [2, "One."], [3, "Two."], [4, "Three, cut."]], []]);
  out = rebase(was, numbered([1, "One."], [2, "Three."]), {}, mine, {});
  assert.deepEqual([bodiesOf(out), out.clashes], [[[1, "One."], [2, "Three, cut."]], []]);
  assert.equal(rebase(was, numbered([1, "One."], [2, "Three."]), {}, { 1: "Two, cut." }, {}), null);       // my day is gone
  assert.equal(rebase(was, numbered([1, "Zero."], [2, "One."], [3, "Two."], [4, "Three, theirs."]), {}, mine, {}), null);
  // one day out and one in: the numbers are the same, the days are not
  out = rebase(was, numbered([1, "One."], [2, "Three."], [3, "New."]), {}, mine, {});
  assert.deepEqual([bodiesOf(out), out.clashes], [[[1, "One."], [2, "Three, cut."], [3, "New."]], []]);
  // a title follows its day, under the number it has now
  out = rebase(was, numbered([1, "Zero."], [2, "One."], [3, "Two."], [4, "Three."]), {}, {}, { 2: "Mine" });
  assert.match(out.fields.aa_itineraries, /Day 4 — Mine\nThree\./);
});

test("6b. two days with the same number: each edit on its own day, or nothing", () => {
  const was = numbered([1, "One."], [2, "First two."], [2, "Second two."], [3, "Three."]);
  const mine = { 1: "First two, mine.", 2: "Second two, mine." };
  let out = rebase(was, numbered([1, "One, theirs."], [2, "First two."], [2, "Second two."], [3, "Three."]), {}, mine, {});
  assert.deepEqual(bodiesOf(out), [[1, "One, theirs."], [2, "First two, mine."], [2, "Second two, mine."], [3, "Three."]]);
  assert.deepEqual(out.clashes, []);
  assert.equal(rebase(was, numbered([1, "One."], [2, "First two."], [2, "Second two, theirs."], [3, "Three."]), {}, mine, {}), null);
  const twins = numbered([1, "Same."], [1, "Same."], [2, "Two."]);
  out = rebase(twins, numbered([1, "Same."], [1, "Same."], [2, "Two, theirs."]), {}, { 1: "Same, mine." }, {});
  assert.deepEqual(bodiesOf(out), [[1, "Same."], [1, "Same, mine."], [2, "Two, theirs."]]);
  assert.equal(rebase(twins, numbered([1, "Same."], [2, "Two."]), {}, { 1: "Same, mine." }, {}), null);
});

test("6c. text that was one block and is days now is not put in front of them", () => {
  const was = { preamble: "All in one.", days: [], fields: { aa_itineraries: "All in one." } };
  assert.equal(rebase(was, numbered([1, "One."]), {}, { [PREAMBLE]: "All in one, mine." }, {}), null);
  const now = { preamble: "Theirs.", days: [], fields: { aa_itineraries: "Theirs." } };
  assert.equal(rebase(was, now, {}, { [PREAMBLE]: "All in one, mine." }, {}).clashes.length, 1);
});

test("7. two removals before one save", () => {
  const ws = review();
  const start = edits({ plain: { ...edits().plain, aa_summary: "A chapel. It is old. An inn. It is new." } });
  const todo = (field, words, o = {}) => ({ place: { field, day_index: null, item: null, ...o }, words });
  const one = { before: start, results: [box("aa_summary", "A chapel. It is old. An inn. It is new.", "It is old. An inn. It is new.")],
    todo: [todo("aa_summary", "It is old."), todo("aa_itineraries", "Three.", { day_index: 1 })] };
  one.after = putSlots(ws, start, one.results);
  const two = { before: one.after, results: [box("aa_summary", "It is old. An inn. It is new.", "It is old. It is new.")],
    todo: [todo("aa_summary", "It is new."), todo("aa_summary", "It is old.")] };
  two.after = putSlots(ws, one.after, two.results);
  const words = (now, list) => openTodos(ws, now, list).map((x) => x.words);
  assert.deepEqual(words(two.after, [one, two]), ["It is old.", "Three.", "It is new."]);       // one of each
  const done = { ...two.after, edits: { 1: "Four." } };
  assert.deepEqual(words(done, [one, two]), ["It is old.", "It is new."]);                      // edited: off the list
  assert.equal(undoable(ws, two.after, [one, two]), 1);
  const back = putBack(two.after, two.before, two.results);
  assert.equal(back.plain.aa_summary, "It is old. An inn. It is new.");
  assert.equal(undoable(ws, back, [one]), 0);
  assert.equal(putBack(back, one.before, one.results).plain.aa_summary, start.plain.aa_summary);
  // typing in the text of the last one does not lock an earlier one in another text
  const day1 = { before: start, results: [box("aa_itineraries", "One. Two.", "One.", { day_index: 0 })], todo: [] };
  day1.after = putSlots(ws, start, day1.results);
  const sum = { before: day1.after, results: one.results, todo: [] };
  sum.after = putSlots(ws, day1.after, sum.results);
  const typed = { ...sum.after, plain: { ...sum.after.plain, aa_summary: "Typed." } };
  assert.equal(undoable(ws, typed, [day1, sum]), 0);
  assert.equal(undoable(ws, { ...typed, edits: { 0: "Typed too." } }, [day1, sum]), -1);
});

test("8. the texts", () => {
  const src = readFileSync(fileURLToPath(new URL("../app/admin/review/sentenceCut.messages.ts", import.meta.url)), "utf8");
  const texts = src.slice(src.indexOf("export const CP"));
  assert.doesNotMatch(texts, /AA-\d+/);
  // a name the source has is searched for and not listed: the text says so, and never that there is no such sentence
  assert.match(texts, /othersNone: "No identical sentence was found, and none with the same number of the same thing or with a name that the source does not have\."/);
  assert.match(texts, /othersNone: "Không tìm thấy câu giống hệt, câu có cùng số của cùng một thứ, hoặc câu có cùng tên mà nguồn không có\."/);
  assert.doesNotMatch(texts, /all places|every place|no other place|nowhere else|tất cả các chỗ|mọi chỗ|không còn chỗ nào/i);
});
