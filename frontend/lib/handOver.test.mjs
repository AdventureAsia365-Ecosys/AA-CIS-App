// frontend/lib/handOver.test.mjs
// AA-1406 / AA-1407 PR 3 (S313): Send for approval on every content draft kind. Send is off while the form is dirty, a
// call runs, the mark is current or the draft's checks do not pass (the API's reason is shown); Withdraw shows while a
// mark exists; an approver is warned when the draft changed since it was sent. The URLs of the four kinds; EN + VI
// copy without issue ids; the four editors use the one component.
// Run: npm run test:unit (node --test with --experimental-strip-types).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { handOverUrl, problemText, publishWarning, sendBlock, showWithdraw } from "./handOver.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf8");
const AT = "2026-12-15T02:00:00Z";

test("Send is off while dirty, busy, already sent or not checked; on otherwise", () => {
  const base = { mark: null, problem: null, dirty: false, idle: true };
  assert.equal(sendBlock(base), null);
  assert.equal(sendBlock({ ...base, idle: false }), "busy");
  assert.equal(sendBlock({ ...base, dirty: true }), "dirty");
  assert.equal(sendBlock({ ...base, mark: { at: AT, current: true } }), "sent");
  assert.equal(sendBlock({ ...base, mark: { at: AT, current: false } }), null, "changed since sent: send again");
  assert.equal(sendBlock({ ...base, problem: { code: "checks_not_passed", message: "stale" } }), "checks");
  assert.equal(sendBlock({ ...base, problem: "Run the checks" }), "checks");
});

test("Withdraw needs a mark and the hand-over role; the approver's warning", () => {
  assert.equal(showWithdraw(true, { current: true }), true);
  assert.equal(showWithdraw(true, { current: false }), true);
  assert.equal(showWithdraw(true, null), false);
  assert.equal(showWithdraw(false, { current: true }), false);
  assert.equal(publishWarning(true, { current: false }), "changed");
  assert.equal(publishWarning(true, { current: true }), "sent");
  assert.equal(publishWarning(true, null), null);
  assert.equal(publishWarning(false, { current: false }), null);
});

test("the routes of the four kinds", () => {
  assert.equal(handOverUrl("wording", "send", { tourId: "t1" }), "/api/admin/tours/t1/draft/send");
  assert.equal(handOverUrl("facts", "withdraw", { tourId: "t1" }), "/api/admin/tours/t1/fact-draft/withdraw");
  assert.equal(handOverUrl("supply", "send", { entityId: "e1", versionId: "v1" }),
    "/api/admin/supply-content/e1/versions/v1/send");
  assert.equal(handOverUrl("aa_content", "withdraw", { contentId: "c1" }), "/api/admin/aa-content/c1/draft/withdraw");
  assert.equal(problemText({ message: "A photo has no usage rights" }), "A photo has no usage rights");
  assert.equal(problemText(null), null);
});

test("the four editors hand over with the one component; copy in EN and VI without issue ids", () => {
  for (const [file, kind] of [["../app/admin/_components/TourDraftEditor.tsx", "wording"],
    ["../app/admin/_components/TourFactDraft.tsx", "facts"],
    ["../app/admin/content-workspace/_parts/FactsDraftPanel.tsx", "facts"],
    ["../app/admin/supply-content/SupplyContentDetail.tsx", "supply"],
    ["../app/admin/aa-content/AaContentEditor.tsx", "aa_content"]]) {
    const src = read(file);
    assert.match(src, new RegExp(`<HandOver kind="${kind}"`), file);
    assert.match(src, /<SentWarning /, file);
  }
  const messages = read("../app/admin/_components/handOver.messages.ts");
  assert.doesNotMatch(messages.slice(messages.indexOf("defineMessages(")), /AA-\d+/);
  assert.match(messages, /withdraw: "Withdraw"/);
  assert.match(messages, /withdraw: "Rút lại"/);
});
