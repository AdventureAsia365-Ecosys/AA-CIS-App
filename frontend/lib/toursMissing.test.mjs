// frontend/lib/toursMissing.test.mjs — AA-1316: the pure parts of Tours missing data (URLs, what a country misses most,
// the CSV of the whole filter), who sees the page and its menu entry, and where Data coverage and Reference prices open.
// Run: node --test --experimental-strip-types --no-warnings lib/toursMissing.test.mjs

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const M = await import("./toursMissing.ts");
const { ADMIN_IA } = await import("./adminIa.ts");
const { canSeeNavItem, canSeePage } = await import("./rbac.ts");
const { TAB_IDS, tabOf } = await import("./roleTabs.ts");

const item = (id, kind, missing, unknown = 0) => ({
  id, label: `Label ${id}`, group: "g", kind, drill: null, missing, expected: 0, unknown, reason: null });
const DATA = { items: [item("a", "must", 3), item("b", "backlog", 5), item("c", "info", 9), item("d", "must", null, 4)] };

test("the filter and the page go into the URLs, empty ones stay out", () => {
  assert.equal(M.toursMissingHref({}), "/admin/tours");
  assert.equal(M.toursMissingHref({ country: "Sri Lanka", item: "photo.tours" }),
    "/admin/tours?country=Sri+Lanka&item=photo.tours");
  assert.equal(M.toursMissingApi({ country: "", item: "a" }, 2, 50),
    "/api/admin/tours-missing-data?item=a&page=2&page_size=50");
  assert.deepEqual(["", "3", "0", "x", "1.5"].map(M.pageOf), [1, 3, 1, 1, 1]);
});

test("a country's top items: largest first, no information rows, none for zero or not known", () => {
  const top = M.topItems({ country: "X", live: 9, with_gap: 5, gaps: 8, missing: { a: 3, b: 5, c: 9, d: null } },
    M.itemsById(DATA), 3);
  assert.deepEqual(top.map((x) => [x.item.id, x.count]), [["b", 5], ["a", 3]]);
  assert.deepEqual(M.unknownItems(DATA).map((i) => i.id), ["d"]);
});

test("an item that could not be read is not known, and accepted gaps are said apart", () => {
  assert.deepEqual(M.listClaim(item("d", "must", null, 4)), { unread: true, accepted: 0, unknown: 0 });
  assert.deepEqual(M.listClaim({ ...item("a", "must", 0), expected: 2 }), { unread: false, accepted: 2, unknown: 0 });
  assert.deepEqual(M.listClaim(item("a", "must", 3, 1)), { unread: false, accepted: 0, unknown: 1 });
  assert.deepEqual(M.listClaim(item("a", "must", 0)), { unread: false, accepted: 0, unknown: 0 });
  assert.deepEqual(M.listClaim(undefined), { unread: false, accepted: 0, unknown: 0 });
});

test("the CSV holds every page of the filter, with labels instead of ids", async () => {
  const tours = Array.from({ length: 5 }, (_, i) => ({ catalog_key: `k${i}`, tour_id: `t${i}`, name: `Tour ${i}`,
    country: "X", gaps: 1, items: ["a", "b"], unknown: ["d"] }));
  const urls = [];
  const rows = await M.allTours({ country: "X" }, async (url) => {
    urls.push(url);
    const page = Number(new URL(url, "http://x").searchParams.get("page"));
    return { tours: { total: 5, page, page_size: 2, rows: tours.slice((page - 1) * 2, page * 2) } };
  });
  assert.equal(rows.length, 5);
  assert.equal(urls.length, 3);
  assert.ok(urls.every((u) => u.includes("country=X") && u.includes("page_size=200")));
  const words = { country: "Country", tour: "Tour", key: "Key", gaps: "Gaps", missing: "Missing", unknown: "Not known" };
  const cells = M.csvColumns(M.itemsById(DATA), words).map((c) => c.value(rows[0]));
  assert.deepEqual(cells, ["X", "Tour 0", "k0", 1, "Label a; Label b", "Label d"]);
});

test("the CSV stops when the list shrinks while it is read", async () => {
  const rows = await M.allTours({}, async () => ({ tours: { total: 3, page: 1, page_size: 200, rows: [] } }));
  assert.deepEqual(rows, []);
  // The API answers the last page for a page past its end: those rows are not added twice.
  const row = (id) => ({ tour_id: id });
  const short = [{ total: 3, page: 1, rows: [row("t1"), row("t2")] }, { total: 2, page: 1, rows: [row("t1"), row("t2")] }];
  assert.deepEqual((await M.allTours({}, async () => ({ tours: short.shift() }))).map((r) => r.tour_id), ["t1", "t2"]);
});

test("the menu entry stands next to Master Content and shows to the roles that open the tour workspace", () => {
  const items = ADMIN_IA.find((g) => g.label === "AA Catalogue").items;
  const at = items.findIndex((i) => i.href === "/admin/tours");
  assert.equal(items[at - 1].href, "/admin/master-content");
  for (const role of ["admin", "content_lead", "content", "viewer", "tenant_qa", "ai_ops"]) {
    assert.equal(canSeePage(role, "/admin/tours", null), true, role);
    assert.equal(canSeeNavItem(role, items[at], null), true, role);
  }
  for (const role of ["customer_success", "support", "finance"]) {
    assert.equal(canSeePage(role, "/admin/tours", null), false, role);
    assert.equal(canSeeNavItem(role, items[at], null), false, role);
  }
});

test("it follows the Master Content tab: the stored role tabs need no change, a tour's workspace stays open", () => {
  const entry = ADMIN_IA.flatMap((g) => g.items).find((i) => i.href === "/admin/tours");
  assert.equal(TAB_IDS.includes("tours"), false);
  assert.ok(TAB_IDS.includes(entry.withTab));
  assert.equal(tabOf("/admin/tours"), "master-content");
  assert.equal(tabOf("/admin/tours/"), "master-content");
  assert.equal(tabOf("/admin/tours/6b0f4c1e"), null);
  assert.equal(canSeeNavItem("content", entry, ["master-content"]), true);
  assert.equal(canSeeNavItem("content", entry, ["review"]), false);
  assert.equal(canSeePage("content", "/admin/tours", ["review"]), false);
  assert.equal(canSeePage("content", "/admin/tours/6b0f4c1e", ["review"]), true);
});

test("Data coverage links a row to its tours; the item list is the API's, none is typed in the page", () => {
  const page = readFileSync(new URL("../app/admin/data-coverage/page.tsx", import.meta.url), "utf8");
  assert.match(page, /r\.per_tour && r\.missing[\s\S]{0,120}toursMissingHref\(\{ item: r\.id \}\)/);
});

test("Reference prices opens on what needs work, counted, with all tours one click away", async () => {
  const { EMPTY_FILTERS, FILTERS } = await import("./referencePrices.ts");
  assert.equal(EMPTY_FILTERS.status, "needs_work");
  assert.equal(FILTERS[0], "needs_work");
  const src = readFileSync(new URL("../app/admin/reference-prices/ReferencePricesConsole.tsx", import.meta.url), "utf8");
  assert.match(src, /key: "needs_work"[^}]*value: c\.needs_work/);
  assert.match(src, /key: "all"[^}]*value: c\.all/);
});
