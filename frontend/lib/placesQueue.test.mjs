// frontend/lib/placesQueue.test.mjs
// AA-1314 — Places opens on a counted work queue: the chips and their counts, the URL each pick asks for, and a text in
// both languages for every reason code of the API. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { blocksMap, bucketOf, countryOptions, queueChips, reasonScope, validityUrl } from "./placesQueue.ts";

const bucket = (dup, line, extra) => ({
  tours: 9, tours_flagged: 3,
  checks: { same_place: { items: dup, tours: 1, reasons: { near_duplicate: dup } }, not_a_pin: { items: line, tours: 1, reasons: { linear_feature: line } },
    duration: { items: extra, tours: 1, reasons: { extra_days: extra } } },
  gate: { reasons: ["near_duplicate", "linear_feature"], items: dup + line, tours: 2, pass: false },
});
const summary = { catalog: bucket(4, 3, 5), by_country: { Velmora: bucket(1, 0, 2), Kelda: bucket(3, 3, 3) } };
const F = { scope: "gate", country: "", check: "", reason: "", q: "", page: 1, pageSize: 50 };
const query = (over) => Object.fromEntries(new URL(validityUrl({ ...F, ...over }), "http://x").searchParams);

test("the chips count the findings of the report, for the picked country", () => {
  assert.deepEqual(queueChips(bucketOf(summary, "")).map((c) => [c.scope, c.count]),
    [["gate", 7], ["reason:near_duplicate", 4], ["reason:linear_feature", 3], ["all", 12]]);
  assert.deepEqual(queueChips(bucketOf(summary, "Velmora")).map((c) => c.count), [1, 1, 0, 3]);
  assert.equal(bucketOf(summary, "Nowhere"), summary.catalog);
});

test("a place with no point and a pin to check have their own chips, outside what blocks the map", () => {
  const b = bucket(4, 3, 5);
  b.checks.not_located = { items: 8, tours: 2, reasons: { place_not_confirmed: 6, place_not_known: 2 } };
  b.checks.pin_to_check = { items: 1, tours: 1, reasons: { partial_route: 1, far_from_hint: 0 } };
  assert.deepEqual(queueChips(b).map((c) => [c.scope, c.count]), [["gate", 7], ["reason:near_duplicate", 4], ["reason:linear_feature", 3],
    ["reason:place_not_confirmed", 6], ["reason:place_not_known", 2], ["reason:partial_route", 1], ["reason:far_from_hint", 0], ["all", 21]]);
  assert.deepEqual(["gate", "reason:near_duplicate", "reason:place_not_known", "reason:partial_route", "reason:far_from_hint", "all"].map((s) => blocksMap(s, b)), [true, true, false, false, false, false]);
});

test("the queue asks for what blocks the map; a reason chip and all findings ask for theirs", () => {
  const page = { page: "1", page_size: "50" };
  assert.deepEqual(query({}), { ...page, gate: "true" });
  assert.deepEqual(query({ scope: reasonScope("near_duplicate"), country: "Kelda" }), { ...page, country: "Kelda", reason: "near_duplicate" });
  assert.deepEqual(query({ scope: "all", check: "duration", reason: "extra_days", page: 2 }),
    { page: "2", page_size: "50", check: "duration", reason: "extra_days" });
  assert.deepEqual(query({ scope: "gate", check: "duration", reason: "extra_days" }), { ...page, gate: "true" }, "hidden filters do not count");
  assert.deepEqual(query({ q: " hue " }), { ...page, gate: "true", q: "hue" }, "the server searches every page");
});

test("the countries come from the report when the coverage could not be read", () => {
  assert.deepEqual(countryOptions(["Zorvania", "Kelda"], summary, ""), ["Kelda", "Zorvania"]);
  assert.deepEqual(countryOptions([], summary, "Zorvania"), ["Kelda", "Velmora", "Zorvania"]);
  assert.deepEqual(countryOptions([], undefined, ""), []);
});

test("every reason code of the API has a label and a what-to-do in English and Vietnamese", () => {
  const py = readFileSync(new URL("../../services/places/validity.py", import.meta.url), "utf8");
  const block = py.slice(py.indexOf("REASONS = {"), py.indexOf("}", py.indexOf("REASONS = {")));
  const codes = [...block.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
  assert.equal(codes.length, 16);
  const texts = readFileSync(new URL("../app/admin/places/queue.messages.ts", import.meta.url), "utf8");
  for (const code of codes) {
    assert.equal([...texts.matchAll(new RegExp(`^    ${code}: "`, "gm"))].length, 4, `${code}: label and to-do, EN and VI`);
  }
});
