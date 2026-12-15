// frontend/lib/sheetReconcile.test.mjs
// AA-1415 — AA Catalogue › Sheet reconcile: the filters, the CSV (the reason in words, no formula cells), the words of
// every API code in English and Vietnamese, the page's route, navigation and who may open it. Invented tours only.
// Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { toCsv } from "../app/_kit/core/csv.ts";
import { ADMIN_IA } from "./adminIa.ts";
import { canSeePage } from "./rbac.ts";
import { FILTERS, REASONS, STATUSES, csvCell, csvColumns, filterRows, sourceText } from "./sheetReconcile.ts";

const read = (p) => readFileSync(fileURLToPath(new URL(p, import.meta.url)), "utf8");
/** The English and the Vietnamese text of a message key. */
const words = (key) => [...read("../app/admin/upload/reconcile/messages.ts").matchAll(new RegExp(`^    ${key}: "([^"]+)",$`, "gm"))].map((m) => m[1]);

const row = (over = {}) => ({
  id: "KV-01", status: "matched", reason: "match", country: "Laos", sheet_key: "KV-01", sheet_title: "Zephyr Ridge Trek",
  days: 3, cis_tour_id: "11111111-1111-4111-8111-111111111111", cis_title: "Zephyr Ridge Trek", score: 1, diffs: [],
  file: "KAVORA (new template)", tab: "Tour Data", row: 12, ...over,
});
const ROWS = [
  row({ id: "KV-02", sheet_key: "KV-02", sheet_title: "Café Lumen Walk", status: "missing", reason: "no_itinerary",
    cis_tour_id: null, cis_title: null, score: null }),
  row({ reason: "removal_still_active", diffs: [{ field: "days", kind: "differs", sheet: 3, cis: 4 }] }),
  row({ id: "c9", status: "cis_only", reason: "no_sheet_row", country: "Bhutan", sheet_key: null, sheet_title: null,
    cis_title: "Orrin Pass Ride", score: null, file: null, tab: null, row: null }),
];
const ids = (f) => filterRows(ROWS, { q: "", country: "", status: "", ...f }).map((r) => r.id);

test("the filters: country, status, the removal list still active, different fields, a name without accents", () => {
  assert.deepEqual(ids({}), ["KV-02", "KV-01", "c9"]);
  assert.deepEqual(ids({ country: "Bhutan" }), ["c9"]);
  assert.deepEqual(ids({ status: "missing" }), ["KV-02"]);
  assert.deepEqual(ids({ status: "removal_active" }), ["KV-01"]);
  assert.deepEqual(ids({ status: "differs" }), ["KV-01"]);
  assert.deepEqual(ids({ q: "cafe" }), ["KV-02"]);
  assert.deepEqual(ids({ q: "orrin" }), ["c9"], "a tour only CIS has is found by its CIS name");
  assert.deepEqual(ids({ q: "orrin", country: "Laos" }), []);
});

test("where a tour is in the sheets", () => {
  assert.equal(sourceText(row(), (n) => `row ${n}`), "KAVORA (new template) › Tour Data › row 12");
  assert.equal(sourceText(ROWS[2], (n) => `row ${n}`), "");
});

test("the CSV holds the reason in words and never a formula cell", () => {
  const w = { status: (s) => s.toUpperCase(), reason: (r) => `why ${r.reason}`, diffs: (r) => String(r.diffs.length),
    columns: { status: "Status", country: "Country", sheet: "Tour", key: "Key", reason: "Reason", diffs: "Diffs", cis: "CIS",
      cisId: "ID", score: "Score", file: "File", tab: "Tab", row: "Row" } };
  const [head, first] = toCsv([row({ sheet_title: '=HYPERLINK("x")' })], csvColumns(w)).split("\n");
  assert.equal(head, "Status,Country,Tour,Key,Reason,Diffs,CIS,ID,Score,File,Tab,Row");
  assert.match(first, /^MATCHED,Laos,"'=HYPERLINK\(""x""\)",KV-01,why match,0,/);
  for (const bad of ["=1", "+1", "-1", "@x"]) assert.equal(csvCell(bad), `'${bad}`);
  assert.equal(csvCell("Zephyr - 3 days"), "Zephyr - 3 days");
  assert.equal(csvCell(null), "");
});

test("every status, filter and reason code has its words in both languages", () => {
  const keys = [...STATUSES.map((s) => `s_${s}`), ...FILTERS.map((f) => `f_${f}`), ...REASONS.map((r) => `r_${r}`)];
  for (const k of keys) {
    assert.equal(words(k).length, 2, `${k}: one English and one Vietnamese text`);
    assert.equal(new Set(words(k)).size, 2, `${k} is translated`);
  }
});

test("the codes are the ones the API sends (services/ingestion/sheet_reconcile.py)", () => {
  const py = read("../../services/ingestion/sheet_reconcile.py");
  for (const code of [...STATUSES, ...REASONS]) assert.ok(py.includes(`"${code}"`), code);
  for (const field of ["title", "days", "itinerary", "itinerary_days", "highlights", "inclusions", "exclusions",
    "best_time_to_go", "price_text"]) {
    assert.ok(py.includes(`"${field}"`) && words(`d_${field}`).length === 2, field);
  }
});

test("the page sits under AA Catalogue and opens for the people who may upload tours, not for the viewer", () => {
  const catalogue = ADMIN_IA.find((g) => g.label === "AA Catalogue");
  assert.ok(catalogue.items.some((i) => i.href === "/admin/upload/reconcile" && i.label === "Sheet reconcile"));
  for (const role of ["admin", "content_lead", "content"]) assert.ok(canSeePage(role, "/admin/upload/reconcile"), role);
  for (const role of ["viewer", "finance", "support"]) assert.ok(!canSeePage(role, "/admin/upload/reconcile"), role);
});

test("the page only reads", () => {
  const page = read("../app/admin/upload/reconcile/page.tsx");
  assert.doesNotMatch(page, /useMutation|method: "(POST|PUT|PATCH|DELETE)"|apiPost|apiPatch|apiPut|apiDelete/);
});
