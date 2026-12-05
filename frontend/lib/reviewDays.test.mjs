// frontend/lib/reviewDays.test.mjs
// AA-1375 / AA-1376 / AA-1377 — the Review Queue's per-day editor helpers (lib/reviewDays.ts). Checks:
//   1. joinDays: unedited pieces reassemble byte for byte; an edit changes only its day (trimmed); a day whose stored
//      body was empty gets its text under the heading, like the API's join_days;
//   2. visibleDays shows only days with a finding (or edited) unless "show all";
//   3. dayFindings orders block, confirm, warning; tourFindings keeps the day-less ones;
//   4. highlight slices by code points (an emoji before a span does not shift it) and skips overlaps;
//   5. sourceFor maps a ranged day to its source days;
//   6. canPublish: switch on, an edited copy saved, nothing blocks, every confirm code ticked, nothing unsaved;
//   7. draftFields rebuilds the itinerary only when a day changed;
//   8. the preamble: shown when no day can be read, when text sits before Day 1, or once edited; its edit becomes the
//      whole itinerary when there is no day, else keeps a blank line before Day 1; its findings are its own;
//   9. highlight marks fact lines copied from the source under the findings (a finding inside one stays visible);
//  10. a day title is edited after its locked "Day N — " prefix (an empty title keeps the heading); heading findings
//      are their own, never mixed with the body's.
// Invented text only. Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";
import {
  PREAMBLE, canPublish, confirmCodes, dayFindings, draftFields, editedHeading, headingFindings, headingTitle, highlight,
  joinDays, preambleFindings, showPreamble, sourceFor, tourFindings, visibleDays,
} from "./reviewDays.ts";

const day = (index, n, heading, lead, body, trail, findings = 0, last = n) => ({
  index, day: n, last_day: last, title: heading.split("— ")[1] ?? "", heading,
  heading_prefix: heading.slice(0, heading.indexOf("— ") + 2), lead, body, trail, findings,
});
const PRE = "Intro.\n\n";
const DAYS = [
  day(0, 1, "Day 1 — Arrive in Quillmoor", "\n", "Meet at the Brindle Inn.", "\n\n"),
  day(1, 2, "Day 2 — Larkspur ferns", "\n", "A stunning fern walk.", "\n\n", 1),
  day(2, 4, "Day 4-5 — Merrow island", "\n", "Two days on Merrow island.", "", 0, 5),
];
const TEXT = PRE + "Day 1 — Arrive in Quillmoor\nMeet at the Brindle Inn.\n\nDay 2 — Larkspur ferns\nA stunning fern walk."
  + "\n\nDay 4-5 — Merrow island\nTwo days on Merrow island.";

const f = (o) => ({ day: null, day_index: null, field: "aa_itineraries", item: null, start: null, end: null,
  code: "X", severity: "warning", message: "m", ...o });

test("joinDays reassembles and edits one day", () => {
  assert.equal(joinDays(PRE, DAYS), TEXT);
  assert.equal(joinDays(PRE, DAYS, { 1: "  A calm fern walk.  " }), TEXT.replace("A stunning fern walk.", "A calm fern walk."));
  const empty = [day(0, 1, "Day 1 — Arrive", "\n\n", "", ""), day(1, 2, "Day 2 — Walk", "\n", "By the river.", "")];
  assert.equal(joinDays("", empty, { 0: "Meet at the inn." }), "Day 1 — Arrive\nMeet at the inn.\n\nDay 2 — Walk\nBy the river.");
});

test("visibleDays shows the flagged and edited days unless show all", () => {
  assert.deepEqual(visibleDays(DAYS, false).map((d) => d.day), [2]);
  assert.deepEqual(visibleDays(DAYS, false, new Set([0])).map((d) => d.day), [1, 2]);
  assert.equal(visibleDays(DAYS, true).length, 3);
});

test("dayFindings orders by severity then position; tourFindings keeps day-less ones", () => {
  const all = [f({ day_index: 1, severity: "warning", start: 0, end: 2 }), f({ day_index: 1, severity: "block" }),
    f({ day_index: 1, severity: "confirm", start: 5, end: 8 }), f({ day_index: 0 }), f({ code: "DAY_MISSING", day: 3 }),
    f({ field: "seo_meta" })];
  assert.deepEqual(dayFindings(all, 1).map((x) => x.severity), ["block", "confirm", "warning"]);
  assert.deepEqual(tourFindings(all).map((x) => x.code), ["DAY_MISSING"]);
});

test("highlight slices by code points and skips overlaps", () => {
  const text = "🌿 A stunning fern walk.";
  const pieces = highlight(text, [f({ start: 4, end: 12, code: "FORBIDDEN_WORD" }), f({ start: 6, end: 9 })]);
  assert.deepEqual(pieces.map((p) => [p.text, p.finding?.code ?? null]), [
    ["🌿 A ", null], ["stunning", "FORBIDDEN_WORD"], [" fern walk.", null]]);
  assert.equal(pieces.map((p) => p.text).join(""), text);
  assert.deepEqual(highlight("", []), [{ text: "", finding: null, fact: false }]);
});

test("sourceFor maps a ranged day to its source days", () => {
  const src = [{ day: 3, last_day: 3, text: "c" }, { day: 4, last_day: 4, text: "d" }, { day: 5, last_day: 5, text: "e" }];
  assert.deepEqual(sourceFor(src, DAYS[2]).map((s) => s.day), [4, 5]);
});

test("canPublish needs the switch, a saved copy, no blocker and every tick", () => {
  const ws = { human_attest_publish: true, draft: { id: "d" }, findings: [f({ severity: "confirm", code: "FORBIDDEN_WORD" })] };
  assert.deepEqual(confirmCodes(ws.findings), ["FORBIDDEN_WORD"]);
  assert.equal(canPublish(ws, new Set(), false), false);
  assert.equal(canPublish(ws, new Set(["FORBIDDEN_WORD"]), false), true);
  assert.equal(canPublish(ws, new Set(["FORBIDDEN_WORD"]), true), false);           // unsaved edits
  assert.equal(canPublish({ ...ws, draft: null }, new Set(["FORBIDDEN_WORD"]), false), false);
  assert.equal(canPublish({ ...ws, human_attest_publish: false }, new Set(["FORBIDDEN_WORD"]), false), false);
  assert.equal(canPublish({ ...ws, findings: [f({ severity: "block" })] }, new Set(), false), false);
});

test("draftFields rebuilds the itinerary only when a day changed", () => {
  assert.deepEqual(draftFields({ preamble: PRE, days: DAYS }, {}, { aa_name: "N" }), { aa_name: "N" });
  const out = draftFields({ preamble: PRE, days: DAYS }, { 0: "Meet at the inn." }, {});
  assert.equal(out.aa_itineraries, TEXT.replace("Meet at the Brindle Inn.", "Meet at the inn."));
});

test("the preamble editor covers an itinerary with no readable day and text before Day 1", () => {
  assert.equal(showPreamble({ preamble: "Day 1: Arrive.", days: [] }, {}), true);
  assert.equal(showPreamble({ preamble: "", days: [] }, {}), true);                  // an empty itinerary
  assert.equal(showPreamble({ preamble: PRE, days: DAYS }, {}), true);
  assert.equal(showPreamble({ preamble: "", days: DAYS }, {}), false);
  assert.equal(showPreamble({ preamble: "", days: DAYS }, { [PREAMBLE]: "Pack light." }), true);
  // no day: the edit is the whole itinerary, trimmed
  assert.equal(joinDays("Day 1: Arrive.", [], { [PREAMBLE]: "  Day 1 — Arrive\nAt the inn.  " }), "Day 1 — Arrive\nAt the inn.");
  // with days: a blank line before Day 1, or nothing once emptied
  assert.equal(joinDays(PRE, DAYS, { [PREAMBLE]: "Pack light." }), TEXT.replace(PRE, "Pack light.\n\n"));
  assert.equal(joinDays(PRE, DAYS, { [PREAMBLE]: " " }), TEXT.replace(PRE, ""));
  const out = draftFields({ preamble: "Day 1: Arrive.", days: [] }, { [PREAMBLE]: "Day 1 — Arrive\nAt the inn." }, {});
  assert.equal(out.aa_itineraries, "Day 1 — Arrive\nAt the inn.");
});

test("preambleFindings keeps the itinerary findings with no day but a span; tourFindings the ones with no span", () => {
  const all = [f({ code: "DAY_HEADING_UNREADABLE", severity: "block", start: 0, end: 6 }),
    f({ code: "FORBIDDEN_WORD", severity: "confirm", start: 9, end: 12 }), f({ code: "DAY_MISSING", day: 3 }),
    f({ day_index: 0, start: 1, end: 2 })];
  assert.deepEqual(preambleFindings(all).map((x) => x.code), ["DAY_HEADING_UNREADABLE", "FORBIDDEN_WORD"]);
  assert.deepEqual(tourFindings(all).map((x) => x.code), ["DAY_MISSING"]);
});

test("highlight marks source fact lines under the findings", () => {
  const text = "Walk on.\nOvernight: Otterbrook hut\nEnd.";
  const pieces = highlight(text, [f({ start: 20, end: 30, code: "FORBIDDEN_WORD" })], [{ start: 9, end: 34 }]);
  assert.deepEqual(pieces.map((p) => [p.text, p.finding?.code ?? null, p.fact]), [
    ["Walk on.\n", null, false], ["Overnight: ", null, true], ["Otterbrook", "FORBIDDEN_WORD", true],
    [" hut", null, true], ["\nEnd.", null, false]]);
  assert.equal(pieces.map((p) => p.text).join(""), text);
});

test("a day title is edited after its locked prefix", () => {
  assert.equal(headingTitle(DAYS[2]), "Merrow island");
  assert.equal(editedHeading(DAYS[2], "  Merrow   cliffs \n"), "Day 4-5 — Merrow cliffs");
  assert.equal(editedHeading(DAYS[1], "   "), "Day 2 — Larkspur ferns");               // empty: the heading stays
  assert.equal(editedHeading({ heading: "Day 2 — Ferns\r", heading_prefix: "Day 2 — " }, "Calm ferns"), "Day 2 — Calm ferns\r");
  assert.equal(joinDays(PRE, DAYS, {}, { 1: "Calm ferns" }), TEXT.replace("Day 2 — Larkspur ferns", "Day 2 — Calm ferns"));
  assert.equal(joinDays(PRE, DAYS, { 1: "A calm walk." }, { 1: "Calm ferns" }),
    TEXT.replace("Day 2 — Larkspur ferns\nA stunning fern walk.", "Day 2 — Calm ferns\nA calm walk."));
  const out = draftFields({ preamble: PRE, days: DAYS }, {}, {}, { 0: "Arrive" });
  assert.equal(out.aa_itineraries, TEXT.replace("Day 1 — Arrive in Quillmoor", "Day 1 — Arrive"));
});

test("heading findings are their own", () => {
  const all = [f({ day_index: 1, part: "heading", start: 8, end: 16, severity: "confirm" }),
    f({ day_index: 1, start: 2, end: 10, severity: "block" })];
  assert.deepEqual(headingFindings(all, 1).map((x) => x.severity), ["confirm"]);
  assert.deepEqual(dayFindings(all, 1).map((x) => x.severity), ["block"]);
  const pieces = highlight(DAYS[1].heading, headingFindings(all, 1));
  assert.deepEqual(pieces.map((p) => p.text), ["Day 2 — ", "Larkspur", " ferns"]);
});
