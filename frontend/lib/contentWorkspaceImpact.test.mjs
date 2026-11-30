// frontend/lib/contentWorkspaceImpact.test.mjs
// AA-1181 (e) — the impact box of the hand-made tour editor (lib/contentWorkspaceImpact.ts). Checks:
//   1. the URL of the impact read;
//   2. the agencies line: counts, own text, none, could not be read;
//   3. the TripPlanner line: the AA page counted unless hidden, agency sites only when readable;
//   4. the Booking line: plans and sellable, none, not available;
//   5. every message key the lines use exists in English and Vietnamese (app/admin/content-workspace/messages.ts) and
//      the editor's aside renders the box next to "Before you publish".
// Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  IMPACT_KEYS, aaPageKey, agenciesLine, bookingLine, impactUrl, tripplannerLine,
} from "./contentWorkspaceImpact.ts";

const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");
const tenants = (over = {}) => ({ available: true, count: 3, own_text: 0, items: [], hidden: 0, ...over });
const tp = (over = {}) => ({ available: true, aa_page: "updates", basis: "cis_catalog", agency_pages: 2,
  agency_pages_live: 1, items: [], hidden: 0, ...over });

test("1. the impact URL", () => {
  assert.equal(impactUrl("a b"), "/api/admin/content-workspace/tours/a%20b/impact");
});

test("2. the agencies line", () => {
  assert.deepEqual(agenciesLine(tenants()), { key: "impAgencies", args: [3] });
  assert.deepEqual(agenciesLine(tenants({ own_text: 1 })), { key: "impAgenciesOwn", args: [3, 1] });
  assert.deepEqual(agenciesLine(tenants({ count: 0 })), { key: "impAgenciesNone", args: [] });
  assert.deepEqual(agenciesLine(tenants({ available: false })), { key: "impAgenciesNA", args: [] });
});

test("3. the TripPlanner line", () => {
  assert.deepEqual(tripplannerLine(tp()), { key: "impTp", args: [3, 2, 1] });
  assert.deepEqual(tripplannerLine(tp({ aa_page: "appears", agency_pages: 0, agency_pages_live: 0 })),
    { key: "impTp", args: [1, 0, 0] });
  assert.deepEqual(tripplannerLine(tp({ aa_page: "hidden", agency_pages: 0, agency_pages_live: 0 })),
    { key: "impTp", args: [0, 0, 0] });
  assert.deepEqual(tripplannerLine(tp({ available: false })), { key: "impTpAaOnly", args: [1] });
  assert.equal(aaPageKey("appears"), "impAaAppears");
  assert.equal(aaPageKey("updates"), "impAaUpdates");
  assert.equal(aaPageKey("hidden"), "impAaHidden");
});

test("4. the Booking line", () => {
  assert.deepEqual(bookingLine({ available: true, plans: 2, sellable: 1, from_price: true }),
    { key: "impBooking", args: [2, 1] });
  assert.deepEqual(bookingLine({ available: true, plans: 0, sellable: 0, from_price: false }),
    { key: "impBookingNone", args: [] });
  assert.deepEqual(bookingLine({ available: false, plans: 0, sellable: 0, from_price: null }),
    { key: "impBookingNA", args: [] });
});

test("5. every key is in both languages and the aside renders the box", () => {
  const msgs = read("../app/admin/content-workspace/messages.ts");
  const at = msgs.indexOf("title: \"Khu làm nội dung\"");
  assert.ok(at > 0, "the Vietnamese catalogue starts with the page title");
  const en = msgs.slice(0, at);
  const vi = msgs.slice(at);
  for (const key of [...IMPACT_KEYS, "impTitle", "impIntro", "impError", "impHidden", "impTpBasis"]) {
    assert.match(en, new RegExp(`\\b${key}:`), `${key} in English`);
    assert.match(vi, new RegExp(`\\b${key}:`), `${key} in Vietnamese`);
  }
  assert.doesNotMatch(en + vi, /AA-\d+"/, "no issue id in UI text");
  const editor = read("../app/admin/content-workspace/_parts/TourWorkspaceEditor.tsx");
  assert.match(editor, /<Checklist [^\n]*\/>\n\s*<ImpactPanel tourId=\{view\.tour_id\} state=\{view\.state\} \/>/);
});
