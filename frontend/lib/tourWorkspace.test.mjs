// frontend/lib/tourWorkspace.test.mjs — AA-1436: the tour workspace's pure parts (where each edit button goes and who
// sees it, the missing-data order and count, days and places).
// Run: node --test --experimental-strip-types --no-warnings lib/tourWorkspace.test.mjs

import assert from "node:assert/strict";
import { test } from "node:test";

const W = await import("./tourWorkspace.ts");
const { canSeePage } = await import("./rbac.ts");

const upload = { summary: { tour_id: "6b0f4c1e-1436-4a00-9000-00000000aa02", entry_origin: "sheet" } };
const manual = { summary: { tour_id: "6b0f4c1e-1436-4a00-9000-00000000aa03", entry_origin: "manual" } };

test("page and API paths encode the key", () => {
  assert.equal(W.workspaceHref("a b"), "/admin/tours/a%20b");
  assert.equal(W.workspaceApi("k1"), "/api/admin/tour-workspace/k1");
});

test("every role that opens the workspace page reads it; the others do not", () => {
  for (const role of ["admin", "content_lead", "content", "viewer", "tenant_qa", "ai_ops"]) {
    assert.ok(canSeePage(role, "/admin/tours/k1"), role);
  }
  for (const role of ["customer_success", "support", "finance"]) assert.ok(!canSeePage(role, "/admin/tours/k1"), role);
});

test("the text edits go to the existing editor of the tour: Master Content drawer, or the content workspace", () => {
  assert.deepEqual(W.editLink("summary", upload, "content"),
    { href: `/admin/master-content?tour=${upload.summary.tour_id}`, write: true });
  assert.deepEqual(W.editLink("days", manual, "content"),
    { href: `/admin/content-workspace/${manual.summary.tour_id}`, write: true });
  assert.deepEqual(W.editLink("summary", upload, "viewer"),
    { href: `/admin/master-content?tour=${upload.summary.tour_id}`, write: false });
});

test("each part's button follows the editor's page rule and write capability", () => {
  assert.deepEqual(W.editLink("prices", upload, "admin"), { href: "/admin/reference-prices", write: true });
  assert.deepEqual(W.editLink("prices", upload, "content"), { href: "/admin/reference-prices", write: false });
  assert.equal(W.editLink("prices", upload, "viewer"), null);          // no reference_price.read
  assert.deepEqual(W.editLink("photos", upload, "content"), { href: "/admin/photos", write: true });
  assert.equal(W.editLink("photos", upload, "viewer"), null);
  assert.deepEqual(W.editLink("history", upload, "content"),
    { href: `/admin/review?tour_id=${upload.summary.tour_id}`, write: true });
  assert.equal(W.editLink("history", upload, "viewer").write, false);
});

test("missing items: gaps first (must, backlog), then info, then unreadable; only gaps are counted", () => {
  const items = [
    { id: "x", label: "No route", group: "a", kind: "info", status: "info" },
    { id: "y", label: "Places not built", group: "p", kind: "backlog", status: "gap" },
    { id: "z", label: "No atoms", group: "a", kind: "must", status: "gap" },
    { id: "w", label: "No photo", group: "p", kind: "backlog", status: "na", reason: "timeout" },
  ];
  assert.deepEqual(W.sortedItems(items).map((i) => i.id), ["z", "y", "x", "w"]);
  assert.equal(W.gapCount(items), 2);
  assert.equal(W.gapCount(undefined), 0);
  assert.equal(W.itemTone(items[2]), "danger");
  assert.equal(W.itemTone(items[1]), "warning");
  assert.equal(W.itemTone(items[3]), "neutral");
});

test("places by day and day labels", () => {
  const places = [{ day_index: 1, name: "Velmora" }, { day_index: 1, name: "Orsk" }, { day_index: 3, name: "Tamsk" }];
  assert.deepEqual(W.placesByDay(places), [{ day: 1, names: ["Velmora", "Orsk"] }, { day: 3, names: ["Tamsk"] }]);
  assert.deepEqual(W.placesByDay(undefined), []);
  assert.equal(W.dayLabel({ day: 2, last_day: 3 }), "2–3");
  assert.equal(W.dayLabel({ day: 4, last_day: 4 }), "4");
  assert.equal(W.stateTone("live"), "success");
});
