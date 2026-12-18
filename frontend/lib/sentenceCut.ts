// frontend/lib/sentenceCut.ts — AA-1428: "Remove this sentence" on the Review Queue, the pure parts. The server plans a
// cut on the text in the editor (POST /admin/review-queue/{id}/sentences/plan, services/quality/sentence_cut.py) and
// answers with each changed text box, before and after. This file puts those boxes into the edits of the page:
//   - editorFields: the text in the editor as the columns the server reads (unsaved edits included);
//   - putSlots: every box is set only while its text is still the one the plan was made on, all of them or none; the
//     answer also gives the way back (Undo);
//   - inText, undoable, openTodos: several removals before one save, taken back one at a time, with every place still to
//     edit;
//   - rebase: my edits on the text another person saved in the meantime, and the places both of us changed; bothTexts:
//     the two texts when it is not certain which day an edit belongs to.

import {
  PREAMBLE, draftFields, editedHeading, headingTitle, type CutProblem, type ReviewDay,
  type ReviewFinding, type ReviewWorkspace,
} from "./reviewDays.ts";
import { fieldText } from "./reviewWorkspace.ts";

/** One text box: a field, one highlight, the text before day 1 (the itinerary without a day), a day. */
export type CutPlace = { field: string; day_index: number | null; item: number | null; day?: number | null; part?: string | null };

export type CutChange = CutPlace & {
  id: string; start: number; end: number; old: string;
  match: "target" | "same" | "fact"; shared: string[]; sensitive: string[]; ticked: boolean; problem: CutProblem | null;
};

export type CutResult = CutPlace & {
  before: string; after: string;
  /** The sentence after a cut that opens with "It", "There" ...: it may be about the one that goes. */
  leaning: { start: number; end: number; text: string }[];
  /** What stays beside a cut and may be half a sentence ("The house of Cmdr."). */
  half: string[];
};

/** `known`: names that also stand in other sentences and are not in `changes`, because the source has them. */
export type CutPlan = { changes: CutChange[]; results: CutResult[]; known: string[] };

export type Edits = { plain: Record<string, string>; edits: Record<number, string>; titles: Record<number, string> };

/** Does "Put into the text" ask a second time? When any ticked sentence is about a fee, a permit, an age ... */
export const asksTwice = (plan: CutPlan): boolean => plan.changes.some((c) => c.ticked && c.sensitive.length > 0);

/** The ticked sentences the second question is about: a "yes" holds for this set only, a newly ticked one asks again. */
export const askedFor = (plan: CutPlan): string => plan.changes.filter((c) => c.ticked && c.sensitive.length > 0)
  .map((c) => c.id).sort().join("|");

/** What the preview's footer says: the sentence itself cannot go (then nothing else goes either), nothing ticked, the
 * second question first, or how many sentences go. */
export function footerState(plan: CutPlan, sure: boolean): { kind: "blocked" | "nothing" | "confirm" | "ready"; n: number } {
  const n = plan.changes.filter((c) => c.ticked).length;
  if (plan.changes[0]?.problem) return { kind: "blocked", n };
  if (n === 0) return { kind: "nothing", n };
  return { kind: asksTwice(plan) && !sure ? "confirm" : "ready", n };
}

/** One sentence a removal took out, as the draft save's audit row names it. */
export type CutNote = { field: string; day_index: number | null; item: number | null; sentence: string };

/** The ticked sentences of a plan. */
export const cutNotes = (plan: CutPlan): CutNote[] => plan.changes.filter((c) => c.ticked)
  .map((c) => ({ field: c.field, day_index: c.day_index, item: c.item, sentence: c.old }));

const LISTS = new Set(["aa_highlights", "seo_keywords_used"]);

/** A text box of the page as the column it is stored in (a list: one item per line, empty lines dropped). */
export function columnValue(field: string, text: string): unknown {
  return LISTS.has(field) ? text.split("\n").map((s) => s.trim()).filter(Boolean) : text;
}

/** The text columns of the page with the edits in them. */
export function editorFields(ws: ReviewWorkspace, e: Edits): Record<string, unknown> {
  const plain = Object.fromEntries(Object.keys(e.plain).filter((f) => !["aa_itineraries", "seo_keywords_used"].includes(f))
    .map((f) => [f, columnValue(f, e.plain[f])]));
  return { aa_itineraries: fieldText(ws.fields.aa_itineraries), ...plain, ...draftFields(ws, e.edits, {}, e.titles) };
}

/** Where a finding's sentence is in the edited page. A highlight may stand on another line than when it was checked: the
 * line that still IS the sentence, its own first. A line that only holds the same words is another highlight, so without
 * such a line the place stays, and the server says when the sentence is not there any more. */
export function placeNow(e: Edits, f: ReviewFinding): CutPlace {
  const place = { field: f.field, day_index: f.day_index, item: f.item };
  if (f.item == null) return place;
  const items = columnValue(f.field, e.plain[f.field] ?? "") as string[];
  const sentence = (f.check?.sentence ?? "").trim();
  if (items[f.item] === sentence) return place;
  const at = items.indexOf(sentence);
  return { ...place, item: at < 0 ? f.item : at };
}

/** The line of the nth item of a list's text box (empty lines are not items); -1 when there is none. */
function itemLine(lines: string[], item: number): number {
  return lines.map((l, i) => (l.trim() ? i : -1)).filter((i) => i >= 0)[item] ?? -1;
}

function dayText(ws: ReviewWorkspace, e: Edits, i: number): string | null {
  const stored = i === PREAMBLE ? ws.preamble : ws.days.find((d) => d.index === i)?.body;
  return e.edits[i] ?? stored ?? null;
}

/** The edits with one box set to `to`, or null when its text is not `from` any more. */
function putOne(ws: ReviewWorkspace, e: Edits, at: CutPlace, from: string, to: string): Edits | null {
  if (at.field === "aa_itineraries") {
    const i = at.day_index ?? PREAMBLE;
    const now = dayText(ws, e, i);
    return now?.trim() === from.trim() ? { ...e, edits: { ...e.edits, [i]: to } } : null;
  }
  const now = e.plain[at.field] ?? "";
  const next = at.item == null ? (now === from ? to : null) : putItem(now, at.item, from, to);
  return next === null ? null : { ...e, plain: { ...e.plain, [at.field]: next } };
}

/** A list's text box with one item set to `to` (its line goes when that is empty); null when the item is another. */
function putItem(text: string, item: number, from: string, to: string): string | null {
  const lines = text.split("\n");
  const n = itemLine(lines, item);
  if (n < 0 || lines[n].trim() !== from.trim()) return null;
  return (to.trim() ? lines.map((l, i) => (i === n ? to : l)) : lines.filter((_, i) => i !== n)).join("\n");
}

/** Every changed box put into the edits, the last highlight first (a removed line moves the ones after it); null when
 * one of them was typed in since the plan was made: nothing is changed then. */
export function putSlots(ws: ReviewWorkspace, e: Edits, results: CutResult[]): Edits | null {
  let out: Edits | null = e;
  for (const r of [...results].sort((a, b) => (b.item ?? 0) - (a.item ?? 0))) {
    out = out && putOne(ws, out, r, r.before, r.after);
  }
  return out;
}

/** Are the boxes a cut changed still as it left them (so Undo can put the old edits back without losing typing)? */
export function untouched(ws: ReviewWorkspace, now: Edits, after: Edits, results: CutResult[]): boolean {
  return results.every((r) => (r.field === "aa_itineraries"
    ? dayText(ws, now, r.day_index ?? PREAMBLE) === dayText(ws, after, r.day_index ?? PREAMBLE)
    : now.plain[r.field] === after.plain[r.field]));
}

/** A field as it reads with the cuts of a preview in it, for reading it again (a list: one item per line). */
export function textWithCuts(fields: Record<string, unknown>, results: CutResult[], field: string): string {
  const now = (item: number | null, text: string) => results.find((r) => r.field === field && r.item === item)?.after ?? text;
  const value = fields[field];
  if (Array.isArray(value)) return value.map((v, i) => now(i, String(v))).filter((v) => v.trim()).join("\n");
  return now(null, String(value ?? ""));
}

/** The edits of now with the boxes of a cut as they were before it. */
export function putBack(now: Edits, before: Edits, results: CutResult[]): Edits {
  const out = { plain: { ...now.plain }, edits: { ...now.edits }, titles: now.titles };
  for (const r of results) {
    if (r.field !== "aa_itineraries") out.plain[r.field] = before.plain[r.field];
    else {
      const i = r.day_index ?? PREAMBLE;
      if (i in before.edits) out.edits[i] = before.edits[i];
      else delete out.edits[i];
    }
  }
  return out;
}

// ── several removals before one save ─────────────────────────────────────────────────────────────────────────────

/** A place the person still edits by hand after a cut, with the words to look at. */
export type Todo = { place: CutPlace; words: string };

/** One removal put into the text: the edits before and after it. */
export type Applied = { before: Edits; after: Edits; results: CutResult[]; todo: Todo[]; cuts?: CutNote[] };

/** The boxes of a removal that do not hold their old text again (the day's own "Undo changes" puts the stored one back). */
export function openBoxes(ws: ReviewWorkspace, now: Edits, a: Applied): CutResult[] {
  return a.results.filter((r) => {
    if (r.field !== "aa_itineraries") return now.plain[r.field] !== a.before.plain[r.field];
    const i = r.day_index ?? PREAMBLE;
    const text = dayText(ws, now, i);
    return text !== dayText(ws, a.before, i) && text !== dayText(ws, { plain: {}, edits: {}, titles: {} }, i);
  });
}

/** Is a removal still in the text? Not when the person took every box of it back. */
export const inText = (ws: ReviewWorkspace, now: Edits, a: Applied): boolean => openBoxes(ws, now, a).length > 0;

/** Which removal Undo takes back: the newest one whose text nobody touched since (a later removal counts); -1: none. */
export function undoable(ws: ReviewWorkspace, now: Edits, applied: Applied[]): number {
  return applied.findLastIndex((a) => inText(ws, now, a) && untouched(ws, now, a.after, openBoxes(ws, now, a)));
}

/** The text of a place now; a day's title is a place of its own. */
function placeText(ws: ReviewWorkspace, now: Edits, p: CutPlace): string {
  if (p.field !== "aa_itineraries") return now.plain[p.field] ?? "";
  if (p.part !== "heading") return dayText(ws, now, p.day_index ?? PREAMBLE) ?? "";
  const d = ws.days.find((x) => x.index === p.day_index);
  return d ? now.titles[d.index] ?? headingTitle(d) : "";
}

/** The places of every removal still to edit by hand, one of each; a place whose words are gone is done. */
export function openTodos(ws: ReviewWorkspace, now: Edits, applied: Applied[]): Todo[] {
  const key = (x: Todo) => [x.place.field, x.place.day_index ?? "", x.place.part ?? "", x.words].join(":");
  const all = applied.flatMap((a) => a.todo).filter((x) => placeText(ws, now, x.place).includes(x.words));
  return all.filter((x, i) => all.findIndex((y) => key(y) === key(x)) === i);
}

// ── two people on one review ─────────────────────────────────────────────────────────────────────────────────────

/** A place both people changed: the other one's text and mine. `day`: the itinerary; `part` "all": all of its days. */
export type Clash = { field: string; day: number | null; part?: "all"; theirs: string; mine: string };

export type Rebased = { fields: Record<string, unknown>; clashes: Clash[] };

/** My edited days and titles. */
function myDays(ws: ReviewWorkspace, bodies: Record<number, string>, heads: Record<number, string>) {
  return ws.days.filter((d) => d.index in bodies || d.index in heads)
    .map((d) => ({ was: d, body: bodies[d.index], title: heads[d.index] }));
}

const sameText = (a: ReviewDay, b: ReviewDay) => a.body === b.body;
const sameTitle = (a: ReviewDay, b: ReviewDay) => headingTitle(a) === headingTitle(b);

/** Did every day stay where it was? Equal day numbers do not show it (one day out and one in leaves 1..N), so each day
 * must also keep its title and its text at its place. One of the two may have changed, when the other one stands once in
 * both texts and what changed stands at no other place now. */
function daysStayed(was: ReviewWorkspace, now: ReviewWorkspace): boolean {
  const text = (d: ReviewDay) => d.body;
  const once = (value: string, pick: (d: ReviewDay) => string) =>
    value.trim() !== "" && [was, now].every((w) => w.days.filter((x) => pick(x) === value).length === 1);
  const gone = (value: string, pick: (d: ReviewDay) => string) => value.trim() === "" || !now.days.some((x) => pick(x) === value);
  return was.days.length === now.days.length && was.days.every((d, i) => {
    const here = now.days[i];
    if (d.day !== here.day || d.last_day !== here.last_day) return false;
    if (sameText(d, here) && sameTitle(d, here)) return true;
    if (sameText(d, here)) return once(d.body, text) && gone(headingTitle(d), headingTitle);
    return sameTitle(d, here) && once(headingTitle(d), headingTitle) && gone(d.body, text);
  });
}

/** The day of the other text that is my day `d`, or null when that is not certain. A day with the same title and text is
 * found wherever it stands now, when there is one such day in both texts; the text alone does not show it ("Free day."
 * can be any day). Any other day is found only by its place, while every day stayed where it was. */
function sameDay(was: ReviewWorkspace, now: ReviewWorkspace, d: ReviewDay): ReviewDay | null {
  const [mine, theirs] = [was, now].map((w) => w.days.filter((x) => sameText(x, d) && sameTitle(x, d)));
  if (mine.length === 1 && theirs.length === 1 && (d.body + headingTitle(d)).trim() !== "") return theirs[0];
  return daysStayed(was, now) ? now.days[was.days.indexOf(d)] : null;
}

/** Where my edit goes, or null. When they changed the half of the day that I did not (its title, its text), it may be
 * another day now, and no clash would show it: not certain either. */
function dayFor(was: ReviewWorkspace, now: ReviewWorkspace, m: ReturnType<typeof myDays>[number]): ReviewDay | null {
  const there = sameDay(was, now, m.was);
  if (!there) return null;
  const asItWas = (m.body !== undefined || sameText(m.was, there)) && (m.title !== undefined || sameTitle(m.was, there));
  return asItWas ? there : null;
}

/** The text before day 1 is another thing once days were made of it, or taken away. */
const sameFrame = (was: ReviewWorkspace, now: ReviewWorkspace) => (was.days.length === 0) === (now.days.length === 0);

/** My changes on the text `now` that another person saved: the fields to send, and the places we both changed. A day I
 * did not edit keeps their text. null: a day I edited cannot be found for certain, so nothing is put together. */
export function rebase(was: ReviewWorkspace, now: ReviewWorkspace, plain: Record<string, unknown>,
  bodies: Record<number, string>, heads: Record<number, string>): Rebased | null {
  if (PREAMBLE in bodies && !sameFrame(was, now)) return null;
  const clashes: Clash[] = [];
  const clash = (field: string, day: number | null, before: string, theirs: string, mine: string) => {
    if (before !== theirs && theirs !== mine) clashes.push({ field, day, theirs, mine });
  };
  for (const [f, v] of Object.entries(plain)) {
    clash(f, null, fieldText(was.fields[f]), fieldText(now.fields[f]), fieldText(v));
  }
  if (PREAMBLE in bodies) clash("aa_itineraries", null, was.preamble, now.preamble, bodies[PREAMBLE]);
  const newBodies: Record<number, string> = PREAMBLE in bodies ? { [PREAMBLE]: bodies[PREAMBLE] } : {};
  const newHeads: Record<number, string> = {};
  for (const m of myDays(was, bodies, heads)) {
    const there = dayFor(was, now, m);
    if (!there) return null;
    if (m.body !== undefined) {
      newBodies[there.index] = m.body;
      clash("aa_itineraries", m.was.day, m.was.body, there.body, m.body);
    }
    if (m.title !== undefined) {
      newHeads[there.index] = m.title;
      clash("aa_itineraries", m.was.day, headingTitle(m.was), headingTitle(there), headingTitle({ ...m.was, heading: editedHeading(m.was, m.title) }));
    }
  }
  return { fields: draftFields(now, newBodies, plain, newHeads), clashes };
}

/** Both texts when `rebase` gives none: each field I edited, and the saved itinerary beside every day I edited. */
export function bothTexts(now: ReviewWorkspace, was: ReviewWorkspace, plain: Record<string, unknown>,
  bodies: Record<number, string>, heads: Record<number, string>): Clash[] {
  const fields = Object.entries(plain).map(([field, v]) => ({ field, day: null, theirs: fieldText(now.fields[field]), mine: fieldText(v) }));
  const days = myDays(was, bodies, heads).map((m) => `${editedHeading(m.was, m.title).trim()}\n${m.body ?? m.was.body}`);
  const mine = [bodies[PREAMBLE], ...days].filter((x) => x !== undefined).map((x) => x.trim()).join("\n\n");
  return [...fields, { field: "aa_itineraries", day: null, part: "all", theirs: fieldText(now.fields.aa_itineraries).trim(), mine }];
}
