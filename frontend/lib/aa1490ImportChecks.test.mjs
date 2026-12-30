// frontend/lib/aa1490ImportChecks.test.mjs — AA-1490: the rows that need an itinerary are their own list, and the rows
// with a problem that does not skip them are listed before and after the save. Invented tours only. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const { outcomeLists, previewTotals } = await import("../app/admin/upload/uploadOutcome.ts");
const read = (p) => readFileSync(fileURLToPath(new URL(p, import.meta.url)), "utf8");
const MESSAGES = read("../app/admin/upload/PreviewOutcome.messages.ts");
const CHECKS_PY = read("../../services/ingestion/row_checks.py");
/** The English and the Vietnamese text of a message key. */
const words = (key) => [...MESSAGES.matchAll(new RegExp(`^    ${key}: "([^"]+)",$`, "gm"))].map((m) => m[1]);
const row = (reason, over = {}) => ({ src_name: "Zephyr Ridge Trek", sku: "LA-ZEP-26001", country: "Laos", reason, ...over });

const result = {
  blocked_count: 3,
  blocked_tours: [row("needs_itinerary"), row("empty_itinerary"), row("period_past")],
  check_tours: [row("net_price", { outcome: "ready", checks: [{ check: "net_price", blocking: false, cells: ["price_raw"], message: "" }] })],
};

test("a missing and a short itinerary are one list, apart from the other skipped rows", () => {
  assert.deepEqual(outcomeLists(result).map((l) => [l.kind, l.rows.map((r) => r.reason)]),
    [["needs", ["needs_itinerary", "empty_itinerary"]], ["blocked", ["period_past"]], ["checks", ["net_price"]]]);
  const n = previewTotals([result, undefined]);
  assert.deepEqual([n.blocked, n.needs, n.checks], [3, 2, 1]);
});

test("every check and every column the API can name has its words in both languages", () => {
  const checks = [...CHECKS_PY.matchAll(/^[A-Z_, ]+ = ("[a-z_]+"(?:, "[a-z_]+")*)$/gm)].flatMap((m) => m[1].match(/[a-z_]+/g));
  assert.ok(checks.includes("supplier_name") && checks.includes("elephant") && checks.length >= 14, checks.join());
  for (const c of checks) assert.equal(words(`r_${c}`).length, 2, c);
  const labels = CHECKS_PY.slice(CHECKS_PY.indexOf("CELL_LABELS = {"), CHECKS_PY.indexOf("TEXT_CELLS ="));
  const cells = [...labels.matchAll(/"([a-z_]+)":/g)].map((m) => m[1]);
  assert.ok(cells.length >= 12, cells.join());
  for (const c of [...cells, "group_size", "inclusions", "exclusions", "activities", "best_time_to_go", "duration"])
    assert.equal(words(`f_${c}`).length, 2, c);
});

test("the lists name the SKU of each row", () => {
  assert.match(read("../app/admin/upload/PreviewOutcome.tsx"), /id: "sku", header: t\("colSku"\)/);
});
