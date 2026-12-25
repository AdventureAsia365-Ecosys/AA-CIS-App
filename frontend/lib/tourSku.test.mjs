// AA-1427 step 2: the SKU field and the Tour SKUs list (lib/tourSku.ts). Invented tours and SKUs only.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  bulkItems, canSaveSku, normalSku, proposalFacts, proposalUrl, reasonNeeded, skuCheckUrl, skuFormatProblem, skuReportUrl, skuSaveUrl,
} from "./tourSku.ts";
import { reasonRule } from "./pageLimits.ts";

const RULE = reasonRule(3);

test("the SKU is normalised like the API stores it", () => {
  assert.equal(normalSku("  zq-01 "), "ZQ-01");
  assert.equal(normalSku("zq   01"), "ZQ 01");
  assert.equal(normalSku(null), "");
});

test("the format problem matches the API's", () => {
  assert.equal(skuFormatProblem(""), null);
  assert.equal(skuFormatProblem("zq"), "too_short");
  assert.equal(skuFormatProblem("ZQ-01"), null);
  assert.equal(skuFormatProblem("ZQ 01"), "bad_characters");
  assert.equal(skuFormatProblem("ZQ-"), "bad_characters");
  assert.equal(skuFormatProblem("Z".repeat(41)), "too_long");
});

test("a change of an existing SKU needs a reason, a first fill does not", () => {
  assert.equal(reasonNeeded(null, "ZQ-01"), false);
  assert.equal(reasonNeeded("ZQ-01", "zq-01"), false);
  assert.equal(reasonNeeded("ZQ-01", "ZQ-02"), true);
  assert.equal(reasonNeeded("ZQ-01", ""), true);
});

test("Save waits for a change, a good format, a free SKU and the reason", () => {
  const free = { sku: "ZQ-02", ok: true, problem: null, message: null, holders: [] };
  const taken = { sku: "ZQ-02", ok: false, problem: "sku_taken", message: "taken", holders: [] };
  assert.equal(canSaveSku({ current: null, typed: "zq-02", reason: "", check: free, rule: RULE }), true);
  assert.equal(canSaveSku({ current: null, typed: "zq-02", reason: "", check: taken, rule: RULE }), false);
  assert.equal(canSaveSku({ current: null, typed: "zq", reason: "", check: null, rule: RULE }), false);
  assert.equal(canSaveSku({ current: "ZQ-01", typed: "ZQ-01", reason: "abc", check: null, rule: RULE }), false);
  assert.equal(canSaveSku({ current: "ZQ-01", typed: "ZQ-02", reason: "ab", check: free, rule: RULE }), false);
  assert.equal(canSaveSku({ current: "ZQ-01", typed: "ZQ-02", reason: "abc", check: free, rule: RULE }), true);
  // the answer of an older check (another SKU) does not refuse the one typed now
  assert.equal(canSaveSku({ current: null, typed: "ZQ-03", reason: "", check: taken, rule: RULE }), true);
});

test("the URLs carry the normalised SKU and the filters", () => {
  assert.equal(skuCheckUrl(" zq-1 ", "t1"), "/api/admin/content-workspace/skus/check?sku=ZQ-1&tour_id=t1");
  assert.equal(skuSaveUrl("t 1"), "/api/admin/content-workspace/tours/t%201/sku");
  assert.equal(skuReportUrl({ view: "conflicts", country: "KR", q: " bay ", limit: 50, offset: 100 }),
    "/api/admin/content-workspace/skus?view=conflicts&country=KR&q=bay&limit=50&offset=100");
});

test("the list sends only the tours whose typed SKU changes", () => {
  const rows = [
    { tour_id: "a", name: "Lumen Lake Walk", country: null, country_iso2: null, entry_origin: null, sku: null, shared_by: 0 },
    { tour_id: "b", name: "Island Loop", country: null, country_iso2: null, entry_origin: null, sku: "ZQ-ICN", shared_by: 2 },
    { tour_id: "c", name: "Quiet Bay", country: null, country_iso2: null, entry_origin: null, sku: null, shared_by: 0 },
  ];
  assert.deepEqual(bulkItems(rows, { a: " zq-1 ", b: "zq-icn", c: "" }), [{ tour_id: "a", sku: "ZQ-1" }]);
  assert.deepEqual(bulkItems(rows, { b: "ZQ-ICN-02" }), [{ tour_id: "b", sku: "ZQ-ICN-02" }]);
});

test("the new format is a good SKU while typing", () => {
  assert.equal(skuFormatProblem("th-bkk-26001"), null);
});

test("the dry run's list sends its filters, a reason only for the undecided tours", () => {
  const base = { reason: "no_place_code", country: "LA", q: " mill ", limit: 50, offset: 50 };
  assert.ok(proposalUrl({ ...base, state: "undecided" })
    .endsWith("/skus/proposal?state=undecided&reason=no_place_code&country=LA&q=mill&limit=50&offset=50"));
  assert.ok(!proposalUrl({ ...base, state: "proposed" }).includes("reason"));
});

test("the facts of a tour are its places, codes and the SKU it would share", () => {
  assert.equal(proposalFacts({ places: ["Velmora", "Orrin"], codes: ["VLM"], wanted: "ZA-VLM-26028" }),
    "Velmora, Orrin · VLM · ZA-VLM-26028");
  assert.equal(proposalFacts({}), "");
});
