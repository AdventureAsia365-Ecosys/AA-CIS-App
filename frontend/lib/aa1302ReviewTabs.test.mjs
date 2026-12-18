// frontend/lib/aa1302ReviewTabs.test.mjs
// AA-1302 (S315): the Review Queue's three tabs (which tab a link opens, the API's ?tab=, the counts), one Open button
// per row with the decisions behind its menu, the reason as words in both languages (no English sentence left in the
// Vietnamese view), and the "updating TripPlanner / Booking / agencies" line until the tour sync check passes.
// Run: npm run test:unit (node --test with --experimental-strip-types).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { blockReason, hintKey, syncLine, tabAssignPolicy, tabForStatus, tabFromSearch, tabListPolicy } from "./reviewTabs.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf8");

test("a link opens its tab; older links never hide a row they used to list", () => {
  assert.equal(tabFromSearch(""), "fix");
  assert.equal(tabFromSearch("tab=ready"), "ready");
  assert.equal(tabFromSearch("tab=policy&policy=none"), "policy");   // ?tab= wins
  assert.equal(tabFromSearch("tab=bogus"), "fix");
  assert.equal(tabFromSearch("policy=elephant_riding"), "policy");
  // My work's tile counts Needs a fix + Ready to approve: no tab, the list keeps its policy filter
  assert.equal(tabFromSearch("policy=none"), "all");
  assert.equal(tabListPolicy("all", "none"), "none");
  // Today's "Decided for you": the rows the batch approve takes, whatever tab they sit in
  assert.equal(tabFromSearch("would_publish=1"), "all");
  assert.equal(tabFromSearch("tour_id=t-1"), "all");                // one tour may sit in any tab
  assert.equal(tabFromSearch("policy=none&tour_id=t-1"), "all");    // Today's review_waiting item (open_items.py)
  assert.equal(tabFromSearch("policy=elephant_riding&tour_id=t-1"), "all");
  assert.equal(tabFromSearch("tab=fix&tour_id=t-1"), "fix");        // a person's pick, kept in the URL
});

test("a tab is its own policy filter; with no tab the link's ?policy= holds", () => {
  assert.equal(tabListPolicy("ready", "none"), "all");
  assert.equal(tabListPolicy("fix", "elephant_riding"), "all");
  assert.equal(tabListPolicy("all", "all"), "all");
});

test("tabs belong to the pending view; Assign unassigned keeps the tab's policy rows", () => {
  assert.equal(tabForStatus("pending", "policy"), "policy");
  assert.equal(tabForStatus("approved", "policy"), "all");
  assert.equal(tabAssignPolicy("policy"), "elephant_riding");
  assert.equal(tabAssignPolicy("fix"), "none");
  assert.equal(tabAssignPolicy("ready"), "none");
  assert.equal(tabAssignPolicy("all"), "all");
  assert.equal(tabAssignPolicy("all", "none"), "none");             // the ?policy=none link's rows
  assert.equal(tabAssignPolicy("ready", "elephant_riding"), "none");
});

test("the reason of a row comes from the same inputs as the API's label", () => {
  assert.deepEqual(blockReason("needs_human", ["UNSUPPORTED_NUMBER", "FACT_CHECK_MANUAL_CHECK", "X"], [], 8),
    { kind: "needs_human", why: ["whyFactCheck", "whyNumber"] });
  assert.deepEqual(blockReason("needs_human", [], [], 8), { kind: "needs_human", why: ["whyManual"] });
  assert.deepEqual(blockReason("hard", ["SEO_META_TOO_LONG"], [{ code: "SEO_META_TOO_LONG", field: "seo_meta" },
    { code: "SEO_META_TOO_LONG", field: "seo_meta" }, { code: "OTHER", field: "aa_name" }], 8),
  { kind: "hard", where: [{ code: "SEO_META_TOO_LONG", field: "seo_meta" }], codes: ["SEO_META_TOO_LONG"] });
  assert.deepEqual(blockReason("low_quality", [], [], 6.2), { kind: "low_quality", score: 6.2 });
  assert.deepEqual(blockReason("other", [], [], 7.5), { kind: "other" });
  assert.equal(hintKey("needs_human"), "hint_needs_human");
  assert.equal(hintKey("bogus"), null);
  assert.equal(hintKey(undefined), null);
});

test("one wording set: every reason, hint, tab and sync key has a Vietnamese text of its own", () => {
  const src = read("../app/admin/review/queue.messages.ts");
  const split = src.indexOf("\n  },\n  {\n");
  assert.ok(split > 0, "the catalogue has an English and a Vietnamese half");
  const keys = (part) => [...part.matchAll(/^ {4}([A-Za-z_]+):/gm)].map((m) => m[1]);
  const en = keys(src.slice(0, split));
  const vi = keys(src.slice(split));
  assert.deepEqual(vi, en);
  for (const k of ["whyFactCheck", "whyProductTruth", "whyNumber", "whyClaim", "whyManual", "blockOther", "tabFix",
    "tabReady", "tabPolicy", "open", "syncUpdating", "syncNotInStep"]) assert.ok(en.includes(k), k);
  for (const c of ["raw_insufficient", "needs_human", "writer_tone", "transient", "hard", "low_quality", "other"]) {
    assert.ok(en.includes(`hint_${c}`), c);
  }
  // a Vietnamese line never repeats its English text
  const text = (part) => new Map([...part.matchAll(/^ {4}([A-Za-z_]+): "([^"]*)"/gm)].map((m) => [m[1], m[2]]));
  const enText = text(src.slice(0, split));
  for (const [k, v] of text(src.slice(split))) assert.notEqual(v, enText.get(k), `${k} is not translated`);
  assert.match(src, /TripPlanner, Booking và các đại lý/);
  assert.doesNotMatch(src.replace(/^\/\/.*$/gm, ""), /AA-\d+/);
});

test("the queue no longer shows the API's English label or hint", () => {
  const page = read("../app/admin/review/page.tsx");
  assert.doesNotMatch(page, /\{b\.label\}/);
  assert.doesNotMatch(page, /c\.row\.original\.hint/);
  assert.match(page, /<RowReason item=\{c\.row\.original\} \/>/);
});

test("the sync line shows until the tour sync check passes", () => {
  assert.equal(syncLine(undefined), null);
  assert.equal(syncLine({ state: "in_step", published: 0, since: null, run: null }), null);
  assert.equal(syncLine({ state: "updating", published: 2, since: "2026-12-18T03:00:00Z", run: null }), "updating");
  assert.equal(syncLine({ state: "not_in_step", published: 1, since: "x", run: { status: "failed", started_at: "y" } }),
    "not_in_step");
  assert.equal(syncLine({ state: "unknown", published: 0, since: null, run: null }), null);
  const line = read("../app/admin/review/SyncLine.tsx");
  assert.match(line, /queryKey: \["review-queue-sync"\]/);
  assert.match(read("../app/admin/review/page.tsx"), /invalidateQueries\(\{ queryKey: \["review-queue-sync"\] \}\)/);
});

test("one Open button per row; the decisions sit behind its menu and follow the old rules", () => {
  const page = read("../app/admin/review/page.tsx");
  const cell = read("../app/admin/review/RowActions.tsx");
  assert.match(page, /<RowActions item=\{c\.row\.original\}/);
  assert.equal((cell.match(/testId="review-open"/g) ?? []).length, 1);
  assert.match(cell, /<RowMenu items=\{menuItems\(p, t\)\}/);
  assert.match(cell, /if \(!p\.approveRefused\) \{/);                  // AA-1407: no Approve for an approval role
  assert.match(cell, /if \(item\.retryable\) \{/);                     // AA-728: no Regenerate on a policy review
  assert.doesNotMatch(page, /<Select value=\{filterPolicy\}/);          // the tabs replace the policy select
  assert.match(page, /filterStatus === "pending" && <QueueTabs active=\{tab\}/);
  assert.match(read("../app/admin/review/QueueTabs.tsx"), /urlParam="tab"/);
});

test("the API is asked for the tab", () => {
  const api = read("../app/admin/review/reviewApi.ts");
  assert.match(api, /setFilters\(qs, \{ tab: q\.tab \}\)/);
  assert.match(api, /\/api\/admin\/review-queue\/sync/);
});
