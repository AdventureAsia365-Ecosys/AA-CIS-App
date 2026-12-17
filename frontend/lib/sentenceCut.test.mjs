// frontend/lib/sentenceCut.test.mjs — AA-1428: "Remove this sentence" and the save that meets another person's, the pure
// parts (lib/sentenceCut.ts).
//   1. the text sent to the plan is the text in the editor, lists as lists;
//   2. several boxes are set at once, two highlights included; typing in one of them since the plan stops all of them;
//   3. Undo gives exactly the old edits back, other typing stays, and it is refused when the box itself was typed in;
//   4. a highlight that moved to another line is found where it is now, never on a line that only holds its words;
//   5. my edits on another person's text: different days are put together, the same day is a clash with both texts, the
//      same edit is none, a day that is gone stops it;
//   6. a day is found by its title and text after days were added, removed or renumbered, or share a number or a text;
//      else nothing is saved and both texts are shown; no mix of days out, in, moved and edited ever loses a text without
//      showing it, or puts an edit on another day;
//   7. several removals before one save: every place to edit stays listed until it is done, a day's title included, Undo
//      goes back one at a time, and a removal the person took back in the text itself is no removal any more;
//   8. every text is there in both languages, carries no issue id and never says that every place was found;
//   9. the preview's footer: a sentence that cannot go puts nothing in, any ticked sentence about a fee asks twice, and
//      the ticked sentences are what the save's audit row names.
// Invented text only. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
  askedFor, asksTwice, bothTexts, columnValue, cutNotes, editorFields, footerState, inText, openBoxes, openTodos, placeNow, putBack, putSlots, rebase, textWithCuts,
  undoable, untouched,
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

/** A review of [day number, body, title] days; without a title the day is called by its number. */
const numbered = (...days) => {
  const list = days.map(([n, body, title = `T${n}`], i) => ({ ...day(n, body, i), heading: `Day ${n} — ${title}` }));
  return { preamble: "", days: list, fields: { aa_itineraries: list.map((d) => d.heading + d.lead + d.body + d.trail).join("") } };
};
/** Days 1..N of these texts. A title belongs to its day and moves with it: the first word of the text. */
const trip = (...bodies) => numbered(...bodies.map((b, i) => [i + 1, b, b.split(/\W/)[0]]));
const bodiesOf = (out) => [...out.fields.aa_itineraries.matchAll(/Day (\d+) — [^\n]*\n([^\n]*)/g)].map((m) => [Number(m[1]), m[2]]);

test("6a. a day that was added, removed or renumbered: my edit stays with its text", () => {
  const was = trip("One.", "Two.", "Three.");
  const mine = { 2: "Three, cut." };
  let out = rebase(was, trip("Zero.", "One.", "Two.", "Three."), {}, mine, {});
  assert.deepEqual([bodiesOf(out), out.clashes], [[[1, "Zero."], [2, "One."], [3, "Two."], [4, "Three, cut."]], []]);
  out = rebase(was, trip("One.", "Three."), {}, mine, {});
  assert.deepEqual([bodiesOf(out), out.clashes], [[[1, "One."], [2, "Three, cut."]], []]);
  assert.equal(rebase(was, trip("One.", "Three."), {}, { 1: "Two, cut." }, {}), null);       // my day is gone
  assert.equal(rebase(was, trip("Zero.", "One.", "Two.", "Three, theirs."), {}, mine, {}), null);
  // one day out and one in: the numbers are the same, the days are not
  out = rebase(was, trip("One.", "Three.", "New."), {}, mine, {});
  assert.deepEqual([bodiesOf(out), out.clashes], [[[1, "One."], [2, "Three, cut."], [3, "New."]], []]);
  // a title follows its day, under the number it has now
  out = rebase(was, trip("Zero.", "One.", "Two.", "Three."), {}, {}, { 2: "Mine" });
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

test("6d. one day out and one in: an edited day never lands on another one", () => {
  const was = trip("One.", "Two.", "Three.");
  const [two, three] = [{ 1: "Two, mine." }, { 2: "Three, mine." }];
  const out = trip("One.", "Three.", "Four.");                              // Two removed, Four added at the end
  assert.equal(rebase(was, out, {}, two, {}), null);
  assert.equal(rebase(was, out, {}, { ...two, ...three }, {}), null);
  const put = trip("One.", "New.", "Two.");                                 // New put in at 2, Three removed
  assert.equal(rebase(was, put, {}, three, {}), null);
  assert.deepEqual(bodiesOf(rebase(was, put, {}, two, {})), [[1, "One."], [2, "New."], [3, "Two, mine."]]);
  // the day that moved was edited by them too: its own title says that it is another day
  const titled = (ws, ...titles) => ({ ...ws, days: ws.days.map((d, i) => ({ ...d, heading: `${d.heading_prefix}${titles[i]}` })) });
  const moved = titled(trip("One.", "Three, theirs.", "Four."), "Pier", "Caves", "Home");
  assert.equal(rebase(titled(was, "Pier", "Falls", "Caves"), moved, {}, two, {}), null);
  assert.equal(rebase(titled(was, "Pier", "", ""), titled(moved, "Pier", "", ""), {}, two, {}), null);       // no title, no proof
  const same = titled(trip("One.", "Two, theirs.", "Three."), "Pier", "Falls", "Caves");
  assert.deepEqual(rebase(titled(was, "Pier", "Falls", "Caves"), same, {}, two, {}).clashes,
    [{ field: "aa_itineraries", day: 2, theirs: "Two, theirs.", mine: "Two, mine." }]);
});

test("6e. every mix of one day out, one in and one edited: my text stands once, and what it replaces is shown", () => {
  const texts = ["One.", "Two.", "Three."];
  const was = trip(...texts);
  let certain = 0;
  for (let out = 0; out < 3; out++) for (let at = 0; at < 3; at++) for (let edit = -1; edit < 3; edit++) for (let mine = 1; mine < 8; mine++) {
    const theirs = texts.map((b, i) => (i === edit ? `${b} Theirs.` : b)).filter((_, i) => i !== out);
    theirs.splice(at, 0, "New.");
    const bodies = Object.fromEntries([0, 1, 2].filter((i) => mine & (1 << i)).map((i) => [i, `${texts[i]} Mine.`]));
    const r = rebase(was, trip(...theirs), {}, bodies, {});
    const what = JSON.stringify({ theirs, bodies });
    if (!r) continue;
    certain += 1;
    const now = bodiesOf(r).map((x) => x[1]);
    for (const m of Object.values(bodies)) assert.equal(now.filter((x) => x === m).length, 1, what);
    for (const t of theirs.filter((x) => !now.includes(x))) {
      const own = bodies[texts.indexOf(t)] !== undefined;                    // the day I edited, untouched by them
      assert.ok(own || r.clashes.some((c) => c.theirs === t), `${what}: ${t} is gone without a word`);
      assert.ok(own || !texts.includes(t), `${what}: ${t} is another day`);
    }
  }
  assert.ok(certain > 50, String(certain));
});

test("6f. not certain: both texts, every edit of mine in it", () => {
  const was = { ...numbered([1, "One."], [2, "Two."], [3, "Three."]), preamble: "Before." };
  was.fields.aa_summary = "A walk.";
  const now = numbered([1, "One."], [2, "Three."], [3, "Four."]);
  now.fields.aa_summary = "A walk, theirs.";
  const [plain, bodies, heads] = [{ aa_summary: "A walk, mine." }, { [PREAMBLE]: "Before, mine.", 1: "Two, mine." }, { 2: "Caves" }];
  assert.deepEqual(bothTexts(now, was, plain, bodies, heads), [
    { field: "aa_summary", day: null, theirs: "A walk, theirs.", mine: "A walk, mine." },
    { field: "aa_itineraries", day: null, part: "all", theirs: now.fields.aa_itineraries.trim(),
      mine: "Before, mine.\n\nDay 2 — T2\nTwo, mine.\n\nDay 3 — Caves\nThree." }]);
});

test("6g. the same text does not make it the same day: the title must be the same too", () => {
  const free = "Free day.";
  const days = (...list) => numbered(...list.map(([title, body], i) => [i + 1, body, title]));
  const [arrive, hue, hoiAn, hanoi, leave] = [["Arrive", "Land."], ["Hue", free], ["Hoi An", free], ["Hanoi", free], ["Leave", "Fly."]];
  const was = days(arrive, hue, hoiAn, leave);
  const mine = { 1: "Free day. See the Hue citadel." };
  assert.equal(rebase(was, days(arrive, hoiAn, hanoi, leave), {}, mine, {}), null);                // Hue out, Hanoi in
  // the two changed places: each edit goes with its day
  const swapped = rebase(was, days(arrive, hoiAn, hue, leave), {}, mine, {});
  assert.match(swapped.fields.aa_itineraries, /Day 2 — Hoi An\nFree day\.\n\nDay 3 — Hue\nFree day\. See the Hue citadel\./);
  assert.deepEqual(swapped.clashes, []);
  // the text stands once in both, under the title of another day: somewhere else, and at the same place
  const one = days(arrive, hue, leave);
  assert.equal(rebase(one, days(arrive, leave, hanoi), {}, mine, {}), null);
  assert.equal(rebase(one, days(arrive, hanoi, leave), {}, mine, {}), null);
  // the same title on another text: my title is not put on it unasked
  assert.equal(rebase(one, days(arrive, ["Hue", "Hike."], leave), {}, {}, { 1: "Hue, free" }), null);
  // a day that stayed as it was still takes my edit while they work on another one
  const other = rebase(was, days(arrive, hue, ["Hoi An", "Free day, theirs."], leave), {}, mine, {});
  assert.deepEqual([bodiesOf(other)[1], other.clashes], [[2, mine[1]], []]);
});

test("6h. all pairs of three-day trips: an edit goes in unasked only on a day with the title and text it was made on", () => {
  const kinds = ["A", "B", ""].flatMap((t) => ["x", "y", ""].map((b) => [t, b]));
  const trips = kinds.flatMap((a) => kinds.flatMap((b) => kinds.map((c) => [a, b, c])));
  const ws = trips.map((list) => numbered(...list.map(([t, b], i) => [i + 1, b, t])));
  const mine = { 0: "mine 0", 1: "mine 1" };
  let [unasked, moved] = [0, 0];
  for (let w = 0; w < ws.length; w += 5) for (let n = 0; n < ws.length; n++) {
    const r = rebase(ws[w], ws[n], {}, mine, {});
    if (!r || r.clashes.length) continue;
    unasked += 1;
    const got = r.fields.aa_itineraries.split("\n");
    for (const i of [0, 1]) {
      const at = [0, 1, 2].filter((k) => got[got.findIndex((l) => l.startsWith(`Day ${k + 1} `)) + 1] === mine[i]);
      const what = JSON.stringify({ was: trips[w], now: trips[n], i, at });
      assert.equal(at.length, 1, what);
      assert.deepEqual(trips[n][at[0]], trips[w][i], what);
      if (at[0] !== i) moved += 1;
    }
  }
  assert.ok(unasked > 100 && moved > 50, `${unasked} ${moved}`);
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

test("7b. a title to edit by hand stays listed until the title changed", () => {
  const ws = review();
  const title = { place: { field: "aa_itineraries", day_index: 0, item: null, part: "heading" }, words: "T1" };
  const body = { place: { field: "aa_itineraries", day_index: 0, item: null, part: null }, words: "T1" };
  const applied = [{ before: edits(), after: edits(), results: [], todo: [title, body, title] }];
  assert.deepEqual(openTodos(ws, edits(), applied), [title]);
  assert.deepEqual(openTodos(ws, edits({ titles: { 0: "T1 by the sea" } }), applied), [title]);
  assert.deepEqual(openTodos(ws, edits({ titles: { 0: "Arrive" } }), applied), []);
  assert.deepEqual(openTodos(ws, edits({ edits: { 0: "T1 is here." } }), applied), [title, body]);       // two places
});

test("7c. a removal taken back in the text itself is no removal any more", () => {
  const ws = review();
  const typed = edits({ edits: { 0: "One. Two. Typed." } });
  const cut = (before, results) => ({ before, after: putSlots(ws, before, results), results, todo: [] });
  const day1 = box("aa_itineraries", "One. Two. Typed.", "One. Typed.", { day_index: 0 });
  const one = cut(typed, [day1, box("aa_summary", "A walk. A chapel.", "A walk.")]);
  assert.equal(inText(ws, one.after, one), true);
  // "Undo changes" of the day: the stored text is back, the summary is still cut; Undo takes back what is left
  const undone = { ...one.after, edits: {} };
  assert.equal(inText(ws, undone, one), true);
  assert.equal(undoable(ws, undone, [one]), 0);
  const back = putBack(undone, one.before, openBoxes(ws, undone, one));
  assert.deepEqual([back.edits, back.plain.aa_summary], [{}, "A walk. A chapel."]);
  assert.equal(inText(ws, back, one), false);
  // two removals in one day, then the day's own undo: none is left
  const a = cut(typed, [day1]);
  const b = cut(a.after, [box("aa_itineraries", "One. Typed.", "Typed.", { day_index: 0 })]);
  assert.deepEqual([a, b].map((x) => inText(ws, b.after, x)), [true, true]);
  assert.deepEqual([a, b].map((x) => inText(ws, edits(), x)), [false, false]);
  assert.equal(undoable(ws, edits(), [a, b]), -1);
  // typing in it is not taking it back
  assert.equal(inText(ws, edits({ edits: { 0: "One. More." } }), a), true);
});

test("7d. the fields to read again, with the cuts in them", () => {
  const f = editorFields(review(), edits());
  const results = [box("aa_summary", "A walk. A chapel.", "A walk."), box("aa_highlights", "Pier", "", { item: 1 }),
    box("aa_highlights", "Bell", "Old bell", { item: 3 })];
  assert.equal(textWithCuts(f, results, "aa_summary"), "A walk.");
  assert.equal(textWithCuts(f, results, "aa_highlights"), "Falls\nInn\nOld bell");
  assert.equal(textWithCuts(f, [], "aa_highlights"), "Falls\nPier\nInn\nBell");
  assert.equal(textWithCuts(f, results, "seo_meta"), "");
});

test("8. the texts", () => {
  const src = readFileSync(fileURLToPath(new URL("../app/admin/review/sentenceCut.messages.ts", import.meta.url)), "utf8");
  const texts = src.slice(src.indexOf("export const CP"));
  assert.doesNotMatch(texts, /AA-\d+/);
  // the search can miss a number in words or a name: the text is about the search, never about the tour
  assert.match(texts, /othersNone: "The search found nothing to list here\. It looks for the same sentence, the same number of the same thing and the same name, and it can miss some\."/);
  assert.match(texts, /othersNone: "Máy không tìm thấy gì để liệt kê ở đây\. Máy tìm câu giống hệt, cùng số của cùng một thứ và cùng tên, và có thể bỏ sót\."/);
  assert.doesNotMatch(texts, /no identical sentence|không tìm thấy câu/i);
  // the same in both languages: an answer about riding names its place
  assert.match(texts, /policy: "This sentence is about elephant riding\. Answer it in the elephant riding finding\."/);
  assert.doesNotMatch(texts, /all places|every place|no other place|nowhere else|tất cả các chỗ|mọi chỗ|không còn chỗ nào/i);
});

const change = (id, o = {}) => ({ id, field: "aa_summary", day_index: null, item: null, start: 0, end: 3, old: `S${id}.`,
  match: "same", shared: [], sensitive: [], ticked: false, problem: null, ...o });

test("9. the footer and the audit of a preview", () => {
  const plan = (changes) => ({ changes, results: [], known: [] });
  const blocked = plan([change("t", { match: "target", problem: "only_sentence" }), change("c", { ticked: true })]);
  assert.equal(footerState(blocked, true).kind, "blocked");
  assert.equal(footerState(plan([change("t", { match: "target" })]), false).kind, "nothing");
  const fee = plan([change("t", { match: "target", ticked: true }), change("c", { ticked: true, sensitive: ["fee"] })]);
  assert.ok(asksTwice(fee));
  assert.deepEqual(footerState(fee, false), { kind: "confirm", n: 2 });
  assert.deepEqual(footerState(fee, true), { kind: "ready", n: 2 });
  const plain = plan([change("t", { match: "target", ticked: true }), change("c", { sensitive: ["fee"] })]);
  assert.ok(!asksTwice(plain));                         // a sentence about a fee that is not ticked asks nothing
  assert.deepEqual(footerState(plain, false), { kind: "ready", n: 1 });
  assert.deepEqual(cutNotes(fee).map((c) => c.sentence), ["St.", "Sc."]);
  // a "yes" is for the ticked sensitive sentences it was given for: one more ticked asks again
  assert.equal(askedFor(fee), "c");
  const more = plan([...fee.changes, change("d", { ticked: true, sensitive: ["permit"] })]);
  assert.notEqual(askedFor(more), askedFor(fee));
  assert.equal(askedFor(plain), "");
  assert.deepEqual(Object.keys(cutNotes(fee)[0]).sort(), ["day_index", "field", "item", "sentence"]);
});
