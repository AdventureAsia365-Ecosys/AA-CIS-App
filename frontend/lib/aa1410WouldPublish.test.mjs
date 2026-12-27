// frontend/lib/aa1410WouldPublish.test.mjs
// AA-1410 follow-up (S312): Today's "Decided for you" opens the Review Queue on ?would_publish=1; the queue sends the
// filter to the API, shows the badge, and offers "Approve N" (N = ticked rows that would have published) only where
// Approve is not refused (the API refuses the batch for that role anyway) and only while N > 0, so the kit bulk bar
// stays short for Assign / Regenerate at 390. The S1 page reads today's AI limit only while the confirm
// dialog is open. EN + VI copy, no issue ids in the UI text.
// Run: npm run test:unit (node --test with --experimental-strip-types).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf8");

test("the link filter is ?would_publish=1 and nothing else", async () => {
  const { wouldPublishFromSearch } = await import("./reviewPolicy.ts");
  assert.equal(wouldPublishFromSearch("would_publish=1"), true);
  assert.equal(wouldPublishFromSearch("policy=none&would_publish=1"), true);
  assert.equal(wouldPublishFromSearch("would_publish=true"), false);
  assert.equal(wouldPublishFromSearch(""), false);
});

test("the Today tile opens the filtered Review Queue", async () => {
  const { MY_WORK_TILES, tileHref } = await import("./myWork.ts");
  const tile = MY_WORK_TILES.find((t) => t.key === "s1_decided_for_you");
  assert.ok(tile);
  assert.equal(tile.capability, "review.act");
  assert.equal(tileHref(tile, { would_publish: "1" }), "/admin/review?would_publish=1");
});

test("the queue sends the filter, shows the badge and hides the batch approve where Approve is refused", () => {
  const api = read("../app/admin/review/reviewApi.ts");
  assert.match(api, /would_publish: q\.wouldPublish \? "1" : null/);
  assert.match(api, /\/api\/admin\/review-queue\/approve-batch/);
  const page = read("../app/admin/review/page.tsx");
  assert.match(page, /<WouldPublishBadge on=\{c\.row\.original\.wouldPublish\} \/>/);
  assert.match(page, /<ApproveWouldPublish rows=\{selectedRows\} hidden=\{approveRefused\}/);
  assert.match(page, /wouldPublish: wouldPublishFromSearch\(search\)/);
  const comp = read("../app/admin/review/WouldPublish.tsx");
  assert.match(comp, /if \(hidden \|\| ids\.length === 0\) return null;/);
});

test("the batch approve label is short and the title explains it", () => {
  const src = read("../app/admin/review/wouldPublish.messages.ts");
  assert.match(src, /approveSelected: \(n: number\) => `Approve \$\{n\}`,/);
  assert.match(src, /approveSelected: \(n: number\) => `Duyệt \$\{n\}`,/);
  assert.match(src, /approveTitle: \(n: number\) => `Approve the \$\{n\} ticked rows that would have published/);
});

test("the copy exists in English and Vietnamese without issue ids", () => {
  for (const rel of ["../app/admin/review/wouldPublish.messages.ts", "../app/admin/s1-rewrite/dailyLimit.messages.ts"]) {
    const src = read(rel);
    assert.match(src, /defineMessages\(/, rel);   // tsc checks that the Vietnamese catalogue has every key
    assert.doesNotMatch(src.replace(/^\/\/.*$/gm, ""), /AA-\d+/, rel);
  }
  assert.match(read("../app/admin/review/wouldPublish.messages.ts"), /badge: "Lẽ ra đã đăng"/);
});

test("the S1 page reads the limit only while the confirm dialog is open", () => {
  // AA-1305: the dialog is mounted only while it is open, and it holds the line.
  assert.match(read("../app/admin/s1-rewrite/page.tsx"), /\{showConfirm && \(\s+<StartRunDialog/);
  assert.match(read("../app/admin/s1-rewrite/StartRunDialog.tsx"), /<DailyLimitLine tours=\{n\} enabled \/>/);
  const line = read("../app/admin/s1-rewrite/DailyLimitLine.tsx");
  assert.match(line, /\/api\/admin\/s1\/daily-limit\?tours=/);
  assert.match(line, /enabled,/);
});

test("AA-1406 F4: a filter that finds nothing says so, the unfiltered queue keeps 'Review queue is empty'", async () => {
  const { filterEmpty } = await import("./reviewPolicy.ts");
  const none = { wouldPublish: false, country: "all", score: "all", policy: "all", tourId: null, closed: "all" };
  assert.equal(filterEmpty(none), null);
  assert.deepEqual(filterEmpty({ ...none, wouldPublish: true }),
    { title: "emptyWouldPublishTitle", body: "emptyWouldPublishBody" });
  assert.deepEqual(filterEmpty({ ...none, policy: "none" }), { title: "emptyFilteredTitle", body: "emptyFilteredBody" });
  assert.deepEqual(filterEmpty({ ...none, tourId: "t-1" }), { title: "emptyFilteredTitle", body: "emptyFilteredBody" });
  const { queueEmpty } = await import("./reviewPolicy.ts");
  assert.deepEqual(queueEmpty("me", { ...none, wouldPublish: true }),
    { from: "assign", title: "emptyMeTitle", body: "emptyMeBody" });   // the reviewer filter's own state first
  assert.deepEqual(queueEmpty("all", { ...none, wouldPublish: true }),
    { from: "page", title: "emptyWouldPublishTitle", body: "emptyWouldPublishBody" });
  assert.deepEqual(queueEmpty("all", none), { from: "page", title: "emptyTitle", body: "emptyBody" });
  const page = read("../app/admin/review/page.tsx");
  assert.match(page, /emptyTitle=\{empty\.title\}/);
  const messages = read("../app/admin/review/messages.ts");
  assert.match(messages, /emptyWouldPublishTitle: "No tour would have published"/);
});
