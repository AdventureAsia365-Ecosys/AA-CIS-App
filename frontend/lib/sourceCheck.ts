// frontend/lib/sourceCheck.ts — AA-1428: the pure parts of the Review Queue's source check (a doubtful sentence beside
// what the supplier wrote, and the reviewer's answer). The API (GET /admin/review-queue/{id}/findings) sends each open
// sentence in `findings` and each kept one in `kept`, both with a `check`; services/quality/sentence_source.py.
//   - applyAnswer: an answer put into the loaded review without a reload, so typing that is not saved yet is never lost;
//   - sameSentence: the other places that hold the same words under another key (a day is compared with its own source
//     day), asked one by one, never answered along;
//   - fieldSpan: a finding's place in the text box of a plain field (a list is one item per line there);
//   - allAnswered: nothing left to look at, nothing edited: the review only waits for its approver.

import type { ReviewFinding, ReviewWorkspace, SentenceAnswer, Span } from "./reviewDays";
import { fieldText } from "./reviewWorkspace.ts";

export const isSourceCheck = (f: ReviewFinding): boolean => f.check != null;

/** The loaded review after an answer about one sentence (null: the answer was taken back). Every place under the same
 * key moves together: kept ones to `kept`, the others back to `findings`. The text and the edits are not touched. */
export function applyAnswer(ws: ReviewWorkspace, key: string, answer: SentenceAnswer | null): ReviewWorkspace {
  const mine = (f: ReviewFinding) => f.check?.subject_key === key;
  const told = (f: ReviewFinding): ReviewFinding => {
    const check = f.check!;
    const codes = check.codes.filter((c) => c !== "MARKED_UNSUPPORTED");
    const marked = answer?.kind === "unsupported" ? ["MARKED_UNSUPPORTED", ...codes] : codes;
    return { ...f, code: marked[0] ?? f.code, check: { ...check, codes: marked, answer, asked_again: false } };
  };
  const moved = [...ws.findings, ...(ws.kept ?? [])].filter(mine).map(told);
  const kept = answer?.kind === "kept";
  const open = ws.findings.filter((f) => !mine(f));
  // nothing doubts it and nobody answers for it: the sentence has no card at all
  const back = kept ? [] : moved.filter((f) => f.check!.codes.length > 0);
  const findings = inOldOrder(ws.findings, [...open, ...back]);
  return {
    ...ws, findings, kept: [...(ws.kept ?? []).filter((f) => !mine(f)), ...(kept ? moved : [])],
    days: ws.days.map((d) => ({ ...d, findings: findings.filter((f) => f.day_index === d.index).length })),
    counts: { block: count(findings, "block"), confirm: count(findings, "confirm"), warning: count(findings, "warning") },
  };
}

const count = (list: ReviewFinding[], severity: string) => list.filter((f) => f.severity === severity).length;

const placeOf = (f: ReviewFinding) => [f.field, f.day_index, f.item, f.start, f.part ?? ""].join(":");

/** The findings that stay keep their order; one that changed keeps its place, one that came back goes last. */
function inOldOrder(before: ReviewFinding[], now: ReviewFinding[]): ReviewFinding[] {
  const rank = new Map(before.map((f, i) => [placeOf(f), i]));
  return [...now].sort((a, b) => (rank.get(placeOf(a)) ?? before.length) - (rank.get(placeOf(b)) ?? before.length));
}

const squashed = (s: string) => s.split(/\s+/).filter(Boolean).join(" ").toLowerCase();

/** The open places with the same words as `f` under another key, one per key, in reading order. */
export function sameSentence(ws: ReviewWorkspace, f: ReviewFinding): ReviewFinding[] {
  const mine = f.check;
  if (!mine) return [];
  const words = squashed(mine.sentence);
  const others = ws.findings.filter((o) => o.check?.blocked === null && o.check.subject_key !== mine.subject_key
    && squashed(o.check.sentence) === words);
  return others.filter((o, i) => others.findIndex((x) => x.check!.subject_key === o.check!.subject_key) === i);
}

const overlaps = (a: ReviewFinding, b: ReviewFinding) => a.start! < b.end! && b.start! < a.end!;

/** The elephant riding finding on the words of a source-check finding. */
export function ridingOf(ws: ReviewWorkspace, f: ReviewFinding): ReviewFinding | undefined {
  const place = (x: ReviewFinding) => [x.field, x.day_index, x.item, x.part ?? ""].join(":");
  return ws.findings.find((x) => x.code === "ELEPHANT_RIDING" && place(x) === place(f) && overlaps(x, f));
}

/** Where a finding stands in the text box of its field (code points); null without a place. */
export function fieldSpan(ws: Pick<ReviewWorkspace, "fields">, f: ReviewFinding): Span | null {
  if (f.start == null || f.end == null) return null;
  if (f.item == null) return { start: f.start, end: f.end };
  const before = fieldText(ws.fields[f.field]).split("\n").slice(0, f.item);
  const off = before.reduce((n, line) => n + Array.from(line).length + 1, 0);
  return { start: off + f.start, end: off + f.end };
}

/** Every doubt is answered by a Keep and nothing was edited: there is nothing to save or publish from here. */
export function allAnswered(ws: ReviewWorkspace, dirty: boolean): boolean {
  return !dirty && !ws.draft && ws.review_status === "pending" && ws.findings.length === 0 && (ws.kept ?? []).length > 0;
}
