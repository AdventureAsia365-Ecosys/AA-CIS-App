// frontend/lib/sentenceCut.ts — AA-1428: "Remove this sentence" on the Review Queue, the pure parts. The server plans a
// cut on the text in the editor (POST /admin/review-queue/{id}/sentences/plan, services/quality/sentence_cut.py) and
// answers with each changed text box, before and after. This file puts those boxes into the edits of the page:
//   - editorFields: the text in the editor as the columns the server reads (unsaved edits included);
//   - putSlots: every box is set only while its text is still the one the plan was made on, all of them or none; the
//     answer also gives the way back (Undo);
//   - rebase: my edits on the text another person saved in the meantime, and the places both of us changed.

import {
  PREAMBLE, draftFields, editedHeading, headingTitle, type CutProblem, type ReviewFinding,
  type ReviewWorkspace,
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
};

export type CutPlan = { changes: CutChange[]; results: CutResult[] };

export type Edits = { plain: Record<string, string>; edits: Record<number, string>; titles: Record<number, string> };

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

/** Where a finding's sentence is in the edited page: a highlight may stand on another line than when it was checked. */
export function placeNow(e: Edits, f: ReviewFinding): CutPlace {
  const place = { field: f.field, day_index: f.day_index, item: f.item };
  if (f.item == null) return place;
  const items = columnValue(f.field, e.plain[f.field] ?? "") as string[];
  const at = items.findIndex((x) => x.includes(f.check?.sentence ?? ""));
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

// ── two people on one review ─────────────────────────────────────────────────────────────────────────────────────

/** A place both people changed: the text we both started from, the other one's and mine. `day`: the itinerary. */
export type Clash = { field: string; day: number | null; theirs: string; mine: string };

export type Rebased = { fields: Record<string, unknown>; clashes: Clash[] };

/** My edited days and titles, keyed by the day number: the same day in the other text may have another index. */
function myDays(ws: ReviewWorkspace, bodies: Record<number, string>, heads: Record<number, string>) {
  return ws.days.filter((d) => d.index in bodies || d.index in heads)
    .map((d) => ({ was: d, body: bodies[d.index], title: heads[d.index] }));
}

/** My changes on the text `now` that another person saved: the fields to send, and the places we both changed. A day I
 * did not edit keeps their text. null: a day I edited is not there any more, so nothing can be put together. */
export function rebase(was: ReviewWorkspace, now: ReviewWorkspace, plain: Record<string, unknown>,
  bodies: Record<number, string>, heads: Record<number, string>): Rebased | null {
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
    const there = now.days.find((d) => d.day === m.was.day);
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
