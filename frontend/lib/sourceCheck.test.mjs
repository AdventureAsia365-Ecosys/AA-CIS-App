// frontend/lib/sourceCheck.test.mjs — AA-1428: the Review Queue's source check, the pure parts (lib/sourceCheck.ts).
//   1. an answer moves only its own sentence between `findings` and `kept`, with the day counts; everything else of the
//      loaded review is the same object, so typing that is not saved yet survives (no reload, no new text hash);
//   2. Undo brings the sentence back at its place; a sentence nothing doubts any more gets no card;
//   3. "Not in the source" puts that reason first;
//   4. the same words under another key are offered one by one, blocked ones and other sentences never;
//   5. a list item's place is counted in the whole text box, in code points;
//   6. "all answered" only without an open finding, an edit or a draft;
//   7. the key of a finding does not change when another one leaves the list;
//   8. a sentence the checker read in two pieces moves only when both are answered, and is no "same sentence" of itself;
//   9. every text is there in both languages, says "optional" / "không bắt buộc" and carries no issue id.
// Invented text only. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { allAnswered, answersWhole, applyAnswer, fieldSpan, sameSentence } from "./sourceCheck.ts";
import { navFindings } from "./reviewWorkspace.ts";

const check = (key, over = {}) => ({ sentence: "Breakfast is included at the hotel.", subject_key: key,
  subject_keys: [key], blocked: null, codes: ["CLAIM_UNCERTAIN"], answer: null, asked_again: false, missing: [], passage: null, elsewhere: null, compared: [], ...over });
const finding = (o) => ({ day: null, day_index: null, field: "aa_itineraries", item: null, start: 0, end: 10,
  code: "CLAIM_UNCERTAIN", severity: "warning", message: "m", part: null, ...o });
const ANSWER = { kind: "kept", basis: null, by: "u-1", by_name: "Lan Vo", at: "2026-12-17T08:00:00Z" };

const review = () => ({
  review_status: "pending", text_sha: "sha", text_from: "version", draft: null, preamble: "", fields: { aa_highlights: ["🌄 Falls", "The old pier at dusk"] },
  days: [{ index: 0, day: 1, findings: 2 }, { index: 1, day: 2, findings: 1 }],
  findings: [
    finding({ day: 1, day_index: 0, start: 40, code: "MEAL_CLAIM_UNBACKED", severity: "confirm" }),
    finding({ day: 1, day_index: 0, check: check("k1") }),
    finding({ day: 2, day_index: 1, check: check("k2") }),
    finding({ field: "aa_summary", check: check("k3", { sentence: "The old chapel stands on the hill." }) }),
  ],
  kept: [], counts: { block: 0, confirm: 1, warning: 3 },
});

test("1. a Keep moves its own sentence and nothing else", () => {
  const ws = review();
  const now = applyAnswer(ws, ["k1"], ANSWER);
  assert.deepEqual(now.kept.map((f) => [f.check.subject_key, f.check.answer.by_name]), [["k1", "Lan Vo"]]);
  assert.deepEqual(now.findings.map((f) => f.check?.subject_key ?? f.code), ["MEAL_CLAIM_UNBACKED", "k2", "k3"]);
  assert.deepEqual(now.days.map((d) => d.findings), [1, 1]);
  assert.deepEqual(now.counts, { block: 0, confirm: 1, warning: 2 });
  assert.equal(now.fields, ws.fields);
  assert.equal(now.text_sha, ws.text_sha);
  assert.equal(ws.kept.length, 0, "the loaded review itself is not changed");
});

test("2. Undo puts it back at its place; without a doubt left it has no card", () => {
  const kept = applyAnswer(review(), ["k2"], ANSWER);
  const back = applyAnswer(kept, ["k2"], null);
  assert.equal(back.kept.length, 0);
  assert.deepEqual(new Set(back.findings.map((f) => f.check?.subject_key)), new Set([undefined, "k1", "k2", "k3"]));
  assert.equal(back.findings.find((f) => f.check?.subject_key === "k2").check.answer, null);
  const calm = { ...review(), findings: [], kept: [finding({ check: check("k9", { codes: [], answer: ANSWER }) })] };
  assert.deepEqual(applyAnswer(calm, ["k9"], null).findings, []);
});

test("3. the mark of a reviewer is the first reason and stays an open finding", () => {
  const now = applyAnswer(review(), ["k3"], { ...ANSWER, kind: "unsupported" });
  const f = now.findings.find((x) => x.check?.subject_key === "k3");
  assert.deepEqual(f.check.codes, ["MARKED_UNSUPPORTED", "CLAIM_UNCERTAIN"]);
  assert.equal(f.code, "MARKED_UNSUPPORTED");
  assert.deepEqual(applyAnswer(now, ["k3"], null).findings.find((x) => x.check?.subject_key === "k3").check.codes, ["CLAIM_UNCERTAIN"]);
});

test("4. the same words on another day are asked, not kept along", () => {
  const now = applyAnswer(review(), ["k1"], ANSWER);
  assert.deepEqual(sameSentence(now, now.kept[0]).map((f) => f.day), [2]);
  const blocked = { ...now, findings: now.findings.map((f) => (f.check ? { ...f, check: { ...f.check, blocked: "policy" } } : f)) };
  assert.deepEqual(sameSentence(blocked, now.kept[0]), []);
});

test("5. a highlight's place counts the lines before it in code points", () => {
  const ws = review();
  assert.deepEqual(fieldSpan(ws, finding({ field: "aa_highlights", item: 1, start: 4, end: 12 })), { start: 12, end: 20 });
  assert.deepEqual(fieldSpan(ws, finding({ field: "aa_summary", start: 3, end: 9 })), { start: 3, end: 9 });
  assert.equal(fieldSpan(ws, finding({ field: "seo_meta", start: null, end: null })), null);
});

test("6. all answered", () => {
  const done = { ...review(), findings: [], kept: [finding({ check: check("k1", { answer: ANSWER }) })] };
  assert.equal(allAnswered(done, false), true);
  assert.equal(allAnswered(done, true), false);
  assert.equal(allAnswered({ ...done, draft: { id: "d" } }, false), false);
  assert.equal(allAnswered({ ...done, kept: [] }, false), false);
  assert.equal(allAnswered(review(), false), false);
  assert.equal(allAnswered({ ...done, review_status: "approved" }, false), false);
});

test("7. the keys of the findings that stay do not change", () => {
  const ws = review();
  const keys = (w) => new Map(navFindings(w.findings).map((n) => [n.finding.check?.subject_key ?? n.finding.code, n.key]));
  const [before, after] = [keys(ws), keys(applyAnswer(ws, ["k1"], ANSWER))];
  for (const [k, v] of after) assert.equal(v, before.get(k), k);
});

test("8. a sentence in two pieces", () => {
  const church = (over = {}) => finding({ field: "aa_summary", start: 50, end: 90,
    check: check("a", { subject_keys: ["a", "b"], sentence: "The church of St. Orla is old.", ...over }) });
  const ws = { ...review(), findings: [church()] };
  assert.equal(applyAnswer(ws, ["a"], ANSWER).findings.length, 1, "one piece kept: still open");
  assert.equal(answersWhole(ws, ["a"]), false);
  assert.equal(answersWhole(ws, ["zz"]), false);
  const now = applyAnswer(ws, ["a", "b"], ANSWER);
  assert.deepEqual([now.findings.length, now.kept.length, answersWhole(ws, ["a", "b"])], [0, 1, true]);
  assert.equal(applyAnswer(now, ["a", "b"], null).findings.length, 1);
  assert.equal(applyAnswer(ws, ["b"], { ...ANSWER, kind: "unsupported" }).findings[0].code, "MARKED_UNSUPPORTED");
  assert.deepEqual(sameSentence(ws, church()), []);
});

test("9. the texts", () => {
  const src = readFileSync(fileURLToPath(new URL("../app/admin/review/sourceCheck.messages.ts", import.meta.url)), "utf8");
  const texts = src.slice(src.indexOf("export const SF"));
  assert.doesNotMatch(texts, /AA-\d+|Jev|subject_key/);
  assert.match(texts, /badge: "Check against the source · optional"/);
  assert.match(texts, /badge: "Đối chiếu với nguồn · không bắt buộc"/);
  assert.doesNotMatch(texts, /bằng chứng|proof|evidence/i);
});
