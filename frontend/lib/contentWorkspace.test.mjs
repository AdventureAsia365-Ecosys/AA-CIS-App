// frontend/lib/contentWorkspace.test.mjs
// AA-1148 — the content workspace helpers (lib/contentWorkspace.ts) and its page rules. Checks:
//   1. a stored tour round-trips through the form and the API body (numbers as numbers, blanks as null);
//   2. list items split on commas / semicolons / lines and are added once each, case-blind;
//   3. day cards move (clamped) and duplicate as copies;
//   4. the unlinked report URL carries its filters;
//   5. the pages: every content reader opens them (the viewer too, read-only), the tenant desk roles do not; the
//      editor's write controls follow content.write and "link every suggestion" content.publish;
//   6. the tour type choices come from the options (admin data) and keep a type the tour holds that was removed;
//   7. the notes above the editor (sheet tour, reader role, live facts, two-person read-only facts);
//   8. AA-1181 (g): picking a supplier fills an empty country from its Booking record, never a chosen one;
//   9. AA-1181 (c): the place picker's catalog key, search URL, exact match and typed-place marks;
//  10. AA-1181 (d): the facts draft of a published tour: its routes, diff values and who may publish / discard it.
// Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";
import {
  addItems, bodyOf, duplicateDay, emptyDay, emptyForm, formKey, formOf, missingItems, moveDay, splitItems,
  noticeKeys, savedTypeLabel, stateTone, tourHref, tourTypeChoices, unlinkedUrl,
  exactPlace, groupPlaces, isTypedPlace, placeKey, placesUrl, supplierPrefill, supplierRecord, typedFromChecklist,
  DRAFT_TEXT_FIELDS, draftActions, draftValue, editorKey, factDraftApi, factDraftPublishUrl,
} from "./contentWorkspace.ts";
import { can, canSeePage } from "./rbac.ts";

const STORED = {
  name: "Zephyr Delta", summary: "Slow days.", nights: 2, country: "VN", supplier_id: "s-1",
  days: [{ title: "Arrive", places: ["Quillmoor"], meals: ["lunch"], overnight: "Lodge", description: "Boat." }],
  inclusions: ["Transport"], exclusions: [], group_min: 2, group_max: null, tour_type: "private",
  guide_languages: ["English"], best_time_to_go: "", saved_at: "2026-11-24T00:00:00+00:00",
};

test("1. a stored tour round-trips through the form and the body", () => {
  const form = formOf(STORED);
  assert.equal(form.nights, "2");
  assert.equal(form.group_max, "");
  const body = bodyOf(form);
  assert.equal(body.nights, 2);
  assert.equal(body.group_min, 2);
  assert.equal(body.group_max, null);
  assert.equal(body.country, "VN");
  assert.equal(body.tour_type, "private");
  assert.deepEqual(body.days, STORED.days.map((d) => ({ ...d, photos: [] })));   // AA-1181 f: no photos = []
  const blank = bodyOf(emptyForm());
  assert.equal(blank.country, null);
  assert.equal(blank.supplier_id, null);
  assert.equal(blank.nights, null);
  assert.equal(bodyOf({ ...form, nights: "2x" }).nights, null);
  assert.notEqual(formKey(form), formKey({ ...form, name: "Other" }));
  form.days[0].places.push("x");
  assert.deepEqual(STORED.days[0].places, ["Quillmoor"], "formOf copies the lists");
});

test("2. list items split and are added once each", () => {
  assert.deepEqual(splitItems(" Water, guide;\nTickets ,, "), ["Water", "guide", "Tickets"]);
  assert.deepEqual(addItems(["Water"], ["water", "Guide", "guide"]), ["Water", "Guide"]);
});

test("3. day cards move and duplicate", () => {
  const days = ["a", "b", "c"].map((title) => ({ ...emptyDay(), title }));
  assert.deepEqual(moveDay(days, 0, 2).map((d) => d.title), ["b", "c", "a"]);
  assert.deepEqual(moveDay(days, 2, -5).map((d) => d.title), ["c", "a", "b"]);
  assert.equal(moveDay(days, 1, 1), days);
  const dup = duplicateDay(days, 1);
  assert.deepEqual(dup.map((d) => d.title), ["a", "b", "b", "c"]);
  assert.notEqual(dup[1].places, dup[2].places);
});

test("4. the unlinked report URL and the page links", () => {
  assert.equal(unlinkedUrl({ limit: 50, offset: 0 }), "/api/admin/content-workspace/supplier-links?limit=50&offset=0");
  assert.equal(unlinkedUrl({ country: "VN", q: " mekong ", onlySuggested: true, limit: 20, offset: 40 }),
    "/api/admin/content-workspace/supplier-links?country=VN&q=mekong&only_suggested=true&limit=20&offset=40");
  assert.equal(tourHref("a b"), "/admin/content-workspace/a%20b");
  assert.equal(stateTone("live"), "success");
  assert.equal(stateTone("draft"), "info");
  assert.deepEqual(missingItems([{ key: "a", ok: false, required: true }, { key: "b", ok: false, required: false },
    { key: "c", ok: true, required: true }]).map((i) => i.key), ["a"]);
});

test("5. who opens the pages and who writes", () => {
  for (const path of ["/admin/content-workspace", "/admin/content-workspace/new",
    "/admin/content-workspace/supplier-links", "/admin/content-workspace/x"]) {
    for (const role of ["admin", "content_lead", "content", "viewer"]) assert.ok(canSeePage(role, path), `${role} ${path}`);
    for (const role of ["customer_success", "support", "finance"]) assert.ok(!canSeePage(role, path), `${role} ${path}`);
  }
  assert.ok(can("content", "content.write"));
  assert.ok(!can("viewer", "content.write"));
  assert.ok(!can("content", "content.publish"));
  assert.ok(can("content_lead", "content.publish"));
});

test("6. tour type choices are the options in force, plus the removed type a tour still holds", () => {
  const opts = [{ code: "zz_small", label: "Zz small group", label_vi: "Zz nhóm nhỏ" },
    { code: "zz_self", label: "Zz self-guided", label_vi: "" }];
  assert.deepEqual(tourTypeChoices(opts, "", null, "en"), [{ value: "zz_small", label: "Zz small group" },
    { value: "zz_self", label: "Zz self-guided" }]);
  assert.deepEqual(tourTypeChoices(opts, "zz_small", "Zz small group", "vi").map((o) => o.label),
    ["Zz nhóm nhỏ", "Zz self-guided"]);
  const kept = tourTypeChoices(opts, "zz_gone", "Zz gone type", "en");
  assert.deepEqual(kept.at(-1), { value: "zz_gone", label: "Zz gone type" });
  assert.equal(tourTypeChoices([], "zz_gone", null, "en")[0].label, "zz_gone");
});

test("7. the notes above the editor", () => {
  const live = { entry_origin: "manual", reason_required: true, editable: true, facts_two_person: false,
    facts: { tour_type_label: "Zz small group" } };
  assert.deepEqual(noticeKeys(live, true), ["liveNote"]);
  assert.deepEqual(noticeKeys({ ...live, editable: false, facts_two_person: true }, true), ["factsTwoPerson"]);
  assert.deepEqual(noticeKeys(live, false), ["readOnlyRole"]);
  assert.deepEqual(noticeKeys({ ...live, entry_origin: "sheet", reason_required: false, editable: false }, false),
    ["readOnlySheet", "readOnlyRole"]);
  assert.deepEqual(noticeKeys(null, true), []);
  assert.equal(savedTypeLabel(live), "Zz small group");
  assert.equal(savedTypeLabel(null), null);
});

const SUPS = [
  { id: "s-vn", code: "SUP-1", company_name: "Zz Delta Ways", categories: ["dmc"], country_code: "VN", status: "active" },
  { id: "s-xx", code: "SUP-2", company_name: "Zz Nowhere", categories: ["hotel"], country_code: "XX", status: "active" },
  { id: "s-none", code: null, company_name: "Zz Plain", categories: [], country_code: null, status: "pending" },
];
const COUNTRIES = [{ iso2: "VN", name: "Vietnam" }, { iso2: "LA", name: "Laos" }];

test("8. picking a supplier fills an empty country from its Booking record", () => {
  const blank = emptyForm();
  assert.deepEqual(supplierPrefill(blank, "s-vn", SUPS, COUNTRIES),
    { patch: { supplier_id: "s-vn", country: "VN" }, filled: ["country"] });
  // a country the person chose is never overwritten
  assert.deepEqual(supplierPrefill({ ...blank, country: "LA" }, "s-vn", SUPS, COUNTRIES),
    { patch: { supplier_id: "s-vn" }, filled: [] });
  // a code the form does not offer, no country, an unknown id, clearing the supplier: only the supplier changes
  for (const id of ["s-xx", "s-none", "s-gone", ""]) {
    assert.deepEqual(supplierPrefill(blank, id, SUPS, COUNTRIES), { patch: { supplier_id: id }, filled: [] });
  }
  // the record shown: from the list, else the linked one, else none
  assert.equal(supplierRecord("s-vn", SUPS, null)?.code, "SUP-1");
  const linked = { ...SUPS[1], id: "s-old", status: "inactive" };
  assert.equal(supplierRecord("s-old", [], linked)?.status, "inactive");
  assert.equal(supplierRecord("s-old", null, null), null);
  assert.equal(supplierRecord("", SUPS, linked), null);
});

test("9b. AA-1314: the picker's results by country, the tour's first, unknown last", () => {
  const at = (id, country, country_iso2) => ({ id, name: `Quillmoor ${id}`, country, country_iso2 });
  const results = [at("1", "Zorvania", "ZV"), at("2", null, null), at("3", "Kelda", "KD"), at("4", "Zorvania", "ZV"), at("5", "Velmora", "VM")];
  const shape = (country) => groupPlaces(results, country).map((g) => [g.country, g.items.map((r) => r.id)]);
  assert.deepEqual(shape("VM"), [["Velmora", ["5"]], ["Kelda", ["3"]], ["Zorvania", ["1", "4"]], [null, ["2"]]]);
  assert.deepEqual(shape(""), [["Kelda", ["3"]], ["Velmora", ["5"]], ["Zorvania", ["1", "4"]], [null, ["2"]]]);
  assert.deepEqual(groupPlaces([], "VM"), []);
});

test("9. the place picker: catalog key, search URL, exact match, typed marks", () => {
  assert.equal(placeKey("Hội An"), "hoi an");
  assert.equal(placeKey(" HOI-AN "), "hoi an");
  assert.equal(placeKey("Đà Lạt"), "da lat");
  assert.equal(placeKey("The Old Quarter"), "old quarter");
  assert.equal(placesUrl(" quill ", "VN"), "/api/admin/content-workspace/places?q=quill&country=VN");
  assert.equal(placesUrl("a&b", ""), "/api/admin/content-workspace/places?q=a%26b");
  const results = [{ id: "d-1", name: "Quillmoor Falls", country: "Vietnam", country_iso2: "VN" },
    { id: "d-2", name: "Quillmoor", country: "Vietnam", country_iso2: "VN" }];
  assert.equal(exactPlace("quillmoor", results)?.id, "d-2");
  assert.equal(exactPlace("Quill", results), undefined);
  const server = typedFromChecklist([
    { key: "day_places", ok: true, required: true, message: "", params: {} },
    { key: "day_places_catalog", ok: false, required: false, message: "", params: { missing: [2], places: ["Nowhere Bay"] } },
  ]);
  assert.deepEqual([...server], ["nowhere bay"]);
  assert.deepEqual([...typedFromChecklist(undefined)], []);
  assert.equal(isTypedPlace("Nowhere bay", {}, server), true);          // the API says typed
  assert.equal(isTypedPlace("Nowhere Bay", { "nowhere bay": "catalog" }, server), false);   // picked since
  assert.equal(isTypedPlace("Quiet Cove", { "quiet cove": "typed" }, new Set()), true);    // typed now
  assert.equal(isTypedPlace("Quillmoor", {}, server), false);
});

test("10. AA-1181 (d): the facts draft of a published tour", () => {
  assert.equal(factDraftApi("t 1"), "/api/admin/tours/t%201/fact-draft");
  assert.equal(factDraftPublishUrl("t-1", "2026-11-30T01:00:00+00:00"),
    "/api/admin/tours/t-1/fact-draft/publish?expected_version=2026-11-30T01%3A00%3A00%2B00%3A00");
  assert.equal(factDraftPublishUrl("t-1", null), "/api/admin/tours/t-1/fact-draft/publish");   // a sheet draft
  assert.equal(editorKey(null, undefined), "new:live");
  assert.equal(editorKey("t-1", { facts_draft: null }), "t-1:live");
  assert.equal(editorKey("t-1", { facts_draft: { id: 7 } }), "t-1:7");        // a new draft remounts the form
  assert.equal(draftValue(null), "—");
  assert.equal(draftValue(""), "—");
  assert.equal(draftValue("Drinks\nTips"), "Drinks\nTips");
  assert.equal(draftValue("x".repeat(300)).length, 241);              // 240 characters and the ellipsis
  assert.equal(draftValue(["p-1", "p-2"]), 2);                          // a day's photos: their count
  const draft = { id: 7, kind: "workspace", author: "admin:a", editors: ["admin:a"], reason: "zz", created_at: null,
    stale: [], fields: [] };
  assert.deepEqual(draftActions(draft, { publish: true, write: true }), { publish: true, discard: true, blocked: false });
  assert.deepEqual(draftActions(draft, { publish: false, write: true }), { publish: false, discard: true, blocked: false });
  assert.deepEqual(draftActions({ ...draft, stale: ["exclusions"] }, { publish: true, write: true }),
    { publish: false, discard: true, blocked: true });                 // a stale draft is only discarded
  assert.deepEqual(draftActions(null, { publish: true, write: true }), { publish: false, discard: false, blocked: false });
  // the served columns of the diff, as services/content_workspace/facts_draft.DIFF_COLS lists them (each has an
  // fd_<field> label: tsc checks the key in FactsDraftPanel, defineMessages the Vietnamese one)
  assert.deepEqual([...DRAFT_TEXT_FIELDS], ["src_name", "country", "provider", "supplier_id", "duration", "group_size",
    "src_summary", "src_itineraries", "inclusions", "exclusions", "src_description", "best_time_to_go"]);
  // the publish / discard rights follow the API policy (content.publish | review.act, content.write)
  assert.equal(can("content", "content.publish"), false);
  assert.equal(can("content_lead", "content.publish"), true);
  assert.equal(can("content", "content.write"), true);
});
