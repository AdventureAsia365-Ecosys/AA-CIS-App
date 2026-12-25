// frontend/lib/reviewWorkspace.ts — AA-1376 (S305 UX rework): the pure parts of the Review Queue workspace page
// (app/admin/review/[id]). lib/reviewDays.ts cuts the itinerary into days and marks the findings; this file adds what
// the page needs around one editor per day:
//   - relocateSpans: a finding's span (code points of the text the API checked) found again in the text the person is
//     editing, so the highlight follows the words while they type and disappears once they are rewritten;
//   - cpToUnit: a code-point offset as a UTF-16 offset (textarea selection);
//   - navFindings: every finding in reading order with where it sits (heading, day text, text before Day 1, field),
//     for the next / previous buttons and the J / K keys;
//   - workspaceAccess: who may edit / publish; a review that is no longer pending is read only;
//   - publishBlock / stepStates: the steps of the action bar (fix -> save -> confirm -> publish) and the one reason
//     Publish to Master is not ready;
//   - dayChanges / fieldChanges / wordDiff: the before / after of each changed day and field, shown in the confirm
//     step, so a stray word typed by mistake is seen before it goes live.

import { noteRefusal, showPublish } from "./publishRefusal.ts";
import type { ReviewFinding, ReviewWorkspace, Severity, Span } from "./reviewDays";

// ── Spans in edited text ─────────────────────────────────────────────────────────────────────────────────────────

/** Each span of `original` found again in `edited` (code points): the same text at the occurrence nearest to where it
 * was (after the length change of the edits before it), one occurrence per span; null when the words are gone (two
 * flagged "stunning" with one rewritten: one span stays, the other is gone). */
export function relocateSpans(original: string, edited: string, spans: Span[]): (Span | null)[] {
  if (original === edited) return spans.map((s) => ({ ...s }));
  const a = Array.from(original);
  const b = Array.from(edited);
  const shift = b.length - a.length;
  // Every (span, occurrence) pair with its distance: nearest to where the span was, or to where it would be if every
  // edit sat before it. The closest pairs are matched first, one occurrence per span and one span per occurrence.
  const pairs: { i: number; at: number; len: number; from: number; dist: number }[] = [];
  spans.forEach((s, i) => {
    const start = Math.max(0, s.start);
    const end = Math.min(a.length, s.end);
    if (end <= start) return;
    for (const at of occurrences(b, a.slice(start, end))) {
      pairs.push({ i, at, len: end - start, from: start, dist: Math.min(Math.abs(at - start), Math.abs(at - start - shift)) });
    }
  });
  pairs.sort((x, y) => x.dist - y.dist || x.i - y.i);
  const out: (Span | null)[] = spans.map(() => null);
  // An occurrence is taken by the first span matched to it; a span with the same place (two findings on one word)
  // shares it.
  const taken = new Map<string, number>();
  for (const p of pairs) {
    const k = `${p.at}:${p.len}`;
    if (out[p.i] || (taken.has(k) && taken.get(k) !== p.from)) continue;
    taken.set(k, p.from);
    out[p.i] = { start: p.at, end: p.at + p.len };
  }
  return out;
}

/** Every start (code points) of `needle` in `hay`. */
function occurrences(hay: string[], needle: string[]): number[] {
  const out: number[] = [];
  if (!needle.length) return out;
  outer: for (let i = 0; i + needle.length <= hay.length; i++) {
    for (let j = 0; j < needle.length; j++) if (hay[i + j] !== needle[j]) continue outer;
    out.push(i);
  }
  return out;
}

/** A code-point offset of `text` as a UTF-16 offset (what a textarea's selection counts). */
export function cpToUnit(text: string, cp: number): number {
  return Array.from(text).slice(0, Math.max(0, cp)).join("").length;
}

// ── Finding navigation ───────────────────────────────────────────────────────────────────────────────────────────

/** Where a finding sits in the workspace. */
export type FindingTarget =
  | { kind: "heading"; dayIndex: number }
  | { kind: "body"; dayIndex: number }
  | { kind: "preamble" }
  | { kind: "tour" }
  | { kind: "field"; field: string };

export type NavFinding = { key: string; finding: ReviewFinding; target: FindingTarget };

/** The plain fields in the order the "Other fields" tab shows them. */
export const PLAIN_FIELD_ORDER = [
  "aa_name", "aa_subtitle", "seo_title", "aa_summary", "aa_description", "mobile_card_text", "seo_meta",
  "aa_highlights", "seo_keywords_used",
] as const;

function targetOf(f: ReviewFinding): FindingTarget {
  if (f.field !== "aa_itineraries") return { kind: "field", field: f.field };
  if (f.day_index == null) return f.start == null ? { kind: "tour" } : { kind: "preamble" };
  return f.part === "heading" ? { kind: "heading", dayIndex: f.day_index } : { kind: "body", dayIndex: f.day_index };
}

/** A stable key of a finding: its place and code; `i` counts identical findings, so a finding that leaves the list (an
 * answered source check) does not rename the others. */
export function findingKey(f: ReviewFinding, i: number): string {
  return [f.field, f.day_index ?? "-", f.item ?? "-", f.part ?? "body", f.start ?? "-", f.end ?? "-", f.code, i].join(":");
}

function rankOf(t: FindingTarget): [number, number, number] {
  switch (t.kind) {
    case "tour": return [0, 0, 0];
    case "preamble": return [1, 0, 0];
    case "heading": return [2, t.dayIndex, 0];
    case "body": return [2, t.dayIndex, 1];
    case "field": {
      const i = (PLAIN_FIELD_ORDER as readonly string[]).indexOf(t.field);
      return [3, i < 0 ? PLAIN_FIELD_ORDER.length : i, 0];
    }
  }
}

/** Every finding in reading order: the itinerary-wide ones, the text before Day 1, each day (heading, then text, in
 * text order), then the other fields in tab order. */
export function navFindings(findings: ReviewFinding[]): NavFinding[] {
  const seen = new Map<string, number>();
  const items = findings.map((finding) => {
    const base = findingKey(finding, 0);
    const n = seen.get(base) ?? 0;
    seen.set(base, n + 1);
    return { key: findingKey(finding, n), finding, target: targetOf(finding) };
  });
  return items.sort((x, y) => {
    const [a, b] = [rankOf(x.target), rankOf(y.target)];
    return a[0] - b[0] || a[1] - b[1] || a[2] - b[2] || (x.finding.item ?? -1) - (y.finding.item ?? -1)
      || (x.finding.start ?? -1) - (y.finding.start ?? -1);
  });
}

/** The index after `current` (wrapping), or before it with `step` -1; the first (or last) when none is current. */
export function stepIndex(count: number, current: number | null, step: 1 | -1): number | null {
  if (count === 0) return null;
  if (current == null || current < 0 || current >= count) return step === 1 ? 0 : count - 1;
  return (current + step + count) % count;
}

/** "2 days to fix · 5 findings": the days (and the text before Day 1) with a finding, and every finding. */
export function progress(ws: Pick<ReviewWorkspace, "days" | "findings">): { days: number; findings: number } {
  const days = new Set<string>();
  for (const f of ws.findings) {
    if (f.field !== "aa_itineraries") continue;
    if (f.day_index != null) days.add(`d${f.day_index}`);
    else if (f.start != null) days.add("pre");
  }
  return { days: days.size, findings: ws.findings.length };
}

/** The count per severity. */
export function severityCounts(findings: ReviewFinding[]): Record<Severity, number> {
  const out: Record<Severity, number> = { block: 0, confirm: 0, warning: 0 };
  for (const f of findings) out[f.severity] += 1;
  return out;
}

// ── Access ───────────────────────────────────────────────────────────────────────────────────────────────────────

export type AccessInput = {
  /** content.write: may edit and save a draft. */
  canWrite: boolean;
  /** review.act: may label the source check and publish. */
  canAct: boolean;
  /** content.publish: may publish. */
  canPublish: boolean;
  /** Another person's open draft holds the tour. */
  draftConflict: boolean;
  /** The review's status (pending, approved, rejected, superseded, dismissed, ...). */
  reviewStatus: string;
  /** AA-1407: the server's publish refusal for this caller (lib/publishRefusal.ts); undefined from an older API. */
  publishRefusal?: string | null;
};

/** A review the API has closed (published, approved, rejected, superseded, dismissed) is never edited again: a save
 * on it would start a new draft from the closed version's text, so only a pending review opens editable. */
export function reviewClosed(status: string): boolean {
  return status !== "pending";
}

/** What the signed-in person may do on this review (the BFF and the API check every call again). */
export function workspaceAccess(a: AccessInput): {
  readOnly: boolean; closed: boolean; canLabel: boolean; mayPublish: boolean; refusal: string | null;
} {
  const closed = reviewClosed(a.reviewStatus);
  const holds = !closed && (a.canAct || a.canPublish);
  return {
    readOnly: closed || !a.canWrite || a.draftConflict,
    closed,
    canLabel: a.canAct,
    // AA-1407: a refused publish is replaced by the note that says who approves (`refusal`)
    mayPublish: showPublish(holds, a.publishRefusal),
    refusal: noteRefusal(holds, a.publishRefusal),
  };
}

// ── Steps of the action bar ──────────────────────────────────────────────────────────────────────────────────────

export type PublishBlock =
  | "unsaved"        // edits not saved yet
  | "noDraft"        // nothing edited and saved: there is no copy to publish
  | "mustFix"        // a "Must fix" finding is left in the saved copy
  | "confirm"        // a confirmation is not ticked
  | "attestOff"      // publishing on a person's word is off: run the checks first
  | null;

export type StepInput = {
  dirty: boolean;
  hasDraft: boolean;
  mustFix: number;
  /** Publishing on a person's word is allowed (the setting). */
  attest: boolean;
  /** Every confirmation is ticked. */
  confirmed: boolean;
  /** The checks of the saved copy passed (the path when attest is off). */
  checksPassed: boolean;
};

/** The one reason Publish to Master cannot be pressed yet, in step order; null when it can. */
export function publishBlock(s: StepInput): PublishBlock {
  if (s.dirty) return "unsaved";
  if (!s.hasDraft) return "noDraft";
  if (s.mustFix > 0) return "mustFix";
  if (s.attest) return s.confirmed ? null : "confirm";
  return s.checksPassed ? null : "attestOff";
}

export type StepState = "done" | "current" | "todo";

/** The state of each step: the first step not done is the current one. */
export function stepStates(s: StepInput): { fix: StepState; save: StepState; confirm: StepState; publish: StepState } {
  const done = {
    fix: s.mustFix === 0,
    save: !s.dirty && s.hasDraft,
    confirm: s.attest ? s.confirmed : s.checksPassed,
    publish: false,
  };
  const order = ["fix", "save", "confirm", "publish"] as const;
  const first = order.find((k) => !done[k]);
  const state = (k: (typeof order)[number]): StepState => (done[k] ? "done" : k === first ? "current" : "todo");
  return { fix: state("fix"), save: state("save"), confirm: state("confirm"), publish: state("publish") };
}

// ── Before / after ───────────────────────────────────────────────────────────────────────────────────────────────

export type WordPiece = { text: string; kind: "same" | "del" | "add" };

/** Word-level difference of two texts (words and the spaces between them are tokens). Large texts with little in
 * common fall back to "all removed, all added" (the table would be too big to be useful anyway). */
export function wordDiff(before: string, after: string): WordPiece[] {
  if (before === after) return before ? [{ text: before, kind: "same" }] : [];
  const a = tokens(before);
  const b = tokens(after);
  // Common head and tail first: an appended word costs nothing.
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head++;
  let tail = 0;
  while (tail < a.length - head && tail < b.length - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++;
  const mid = lcsPieces(a.slice(head, a.length - tail), b.slice(head, b.length - tail));
  return merge([
    ...a.slice(0, head).map((text) => ({ text, kind: "same" as const })),
    ...mid,
    ...a.slice(a.length - tail).map((text) => ({ text, kind: "same" as const })),
  ]);
}

const MAX_CELLS = 400_000;   // technical-constant: memory bound of the text comparison

function tokens(s: string): string[] {
  return s.split(/(\s+)/).filter((x) => x !== "");
}

function lcsPieces(a: string[], b: string[]): WordPiece[] {
  if (!a.length || !b.length || a.length * b.length > MAX_CELLS) {
    return [...a.map((text) => ({ text, kind: "del" as const })), ...b.map((text) => ({ text, kind: "add" as const }))];
  }
  return walkTable(a, b, lcsTable(a, b));
}

/** dp[i][j] = the length of the longest common run of a[i..] and b[j..]. */
function lcsTable(a: string[], b: string[]): Uint32Array[] {
  const dp: Uint32Array[] = Array.from({ length: a.length + 1 }, () => new Uint32Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  }
  return dp;
}

/** The pieces along the table: kept, removed (from a) and added (from b) tokens in order. */
function walkTable(a: string[], b: string[], dp: Uint32Array[]): WordPiece[] {
  const out: WordPiece[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { out.push({ text: a[i], kind: "same" }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) out.push({ text: a[i++], kind: "del" });
    else out.push({ text: b[j++], kind: "add" });
  }
  for (; i < a.length; i++) out.push({ text: a[i], kind: "del" });
  for (; j < b.length; j++) out.push({ text: b[j], kind: "add" });
  return out;
}

function merge(pieces: WordPiece[]): WordPiece[] {
  const out: WordPiece[] = [];
  for (const p of pieces) {
    const last = out[out.length - 1];
    if (last && last.kind === p.kind) last.text += p.text;
    else out.push({ ...p });
  }
  return out;
}

/** A day heading at the start of a line ("Day 4 — …", "## Day 4-5: …", "**Day 2**"): its day range as a key. */
const DAY_LINE_RE = /^[\s#*_>-]*Day\s+(\d+)(?:\s*[-–]\s*(\d+))?\b/i;

type Block = { key: string; label: string; text: string };

/** The itinerary cut at its day heading lines: the text before the first heading ("before"), then one block per day,
 * keyed by its day range so the same day is paired across two versions even when its title changed. */
export function dayBlocks(text: string): Block[] {
  const out: Block[] = [];
  let cur: Block = { key: "before", label: "", text: "" };
  for (const line of (text ?? "").split("\n")) {
    const m = DAY_LINE_RE.exec(line);
    if (m) {
      out.push(cur);
      const key = m[2] && m[2] !== m[1] ? `${m[1]}-${m[2]}` : m[1];
      cur = { key, label: line.trim(), text: line };
    } else {
      cur.text = cur.text ? `${cur.text}\n${line}` : line;
      if (cur.key === "before" && !cur.text.trim()) cur.text = "";
    }
  }
  out.push(cur);
  return out.filter((b) => b.key !== "before" || b.text.trim() !== "");
}

export type DayChange = {
  key: string;
  /** The day's heading after the edit (before it, for a removed day); "" for the text before Day 1. */
  label: string;
  before: string;
  after: string;
  pieces: WordPiece[];
};

/** The days whose text differs between `before` (the version the review is about) and `after` (the copy to publish),
 * in the order of `after`, removed days last. Trailing spaces and blank lines at a day's end do not count. */
export function dayChanges(before: string, after: string): DayChange[] {
  const old = new Map(dayBlocks(before).map((b) => [b.key, b]));
  const out: DayChange[] = [];
  const seen = new Set<string>();
  for (const b of dayBlocks(after)) {
    seen.add(b.key);
    const a = old.get(b.key);
    const [x, y] = [(a?.text ?? "").trimEnd(), b.text.trimEnd()];
    if (x !== y) out.push({ key: b.key, label: b.label, before: x, after: y, pieces: wordDiff(x, y) });
  }
  for (const [key, a] of old) {
    if (seen.has(key)) continue;
    const x = a.text.trimEnd();
    out.push({ key, label: a.label, before: x, after: "", pieces: wordDiff(x, "") });
  }
  return out;
}

export type FieldChange = { field: string; before: string; after: string; pieces: WordPiece[] };

/** A field's value as one text (a list: one item per line). */
export function fieldText(v: unknown): string {
  if (v == null) return "";
  if (Array.isArray(v)) return v.map(String).join("\n");
  if (typeof v === "string") {
    const s = v.trim();
    if (s.startsWith("[")) {
      try {
        const p = JSON.parse(s);
        if (Array.isArray(p)) return p.map(String).join("\n");
      } catch {
        /* plain text that starts with a bracket */
      }
    }
    return v;
  }
  return String(v);
}

/** The plain fields whose value differs between the two versions, in tab order. */
export function fieldChanges(before: Record<string, unknown>, after: Record<string, unknown>,
  fields: readonly string[] = PLAIN_FIELD_ORDER): FieldChange[] {
  const out: FieldChange[] = [];
  for (const f of fields) {
    const [x, y] = [fieldText(before[f]).trim(), fieldText(after[f]).trim()];
    if (x !== y) out.push({ field: f, before: x, after: y, pieces: wordDiff(x, y) });
  }
  return out;
}
