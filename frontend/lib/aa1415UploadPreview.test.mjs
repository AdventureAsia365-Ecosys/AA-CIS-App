// frontend/lib/aa1415UploadPreview.test.mjs
// AA-1415 — the Upload preview keeps rows that are saved with an empty field, rows held for Duplicate Review and rows
// skipped apart, so "skipped" only counts rows that are not saved. Invented tours only. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const { outcomeLists, previewTotals } = await import("../app/admin/upload/uploadOutcome.ts");
const read = (p) => readFileSync(fileURLToPath(new URL(p, import.meta.url)), "utf8");
/** The English and the Vietnamese text of a message key. */
const words = (key) => [...read("../app/admin/upload/PreviewOutcome.messages.ts").matchAll(new RegExp(`^    ${key}: "([^"]+)",$`, "gm"))].map((m) => m[1]);
const r = (reason) => ({ src_name: "Zephyr Ridge Trek", country: "Laos", reason });

test("the totals of several files; a file not parsed yet counts 0", () => {
  const a = { ready_count: 91, warning_count: 43, blocked_count: 6, review_count: 0 };
  const b = { ready_count: 3, review_count: 3 };
  assert.deepEqual(previewTotals([a, undefined, b]), { ready: 94, review: 3, blocked: 6, warnings: 43, needs: 0, checks: 0 });
});

test("each outcome is its own list, and an empty list is not shown", () => {
  const lists = outcomeLists({ warning_tours: [r("missing_fields")], blocked_tours: [r("missing_name")], review_tours: [] });
  assert.deepEqual(lists.map((l) => [l.kind, l.rows.length]), [["blocked", 1], ["warnings", 1]]);
  assert.deepEqual(outcomeLists(undefined), []);
});

test("every reason the API sends has its words in both languages", () => {
  const py = read("../../services/ingestion/upload_preview.py");
  for (const reason of ["duplicate_tour", "duplicate_in_file", "duplicate_of_existing", "empty_itinerary", "not_a_tour",
    "thin_itinerary", "missing_name", "missing_fields"]) {
    assert.ok(py.includes(reason), reason);
    assert.equal(new Set(words(`r_${reason}`)).size, 2, reason);
  }
  for (const f of ["country", "duration", "price_raw"]) assert.equal(new Set(words(`f_${f}`)).size, 2, f);
});

test("the page draws the outcome from one component", () => {
  const page = read("../app/admin/upload/ImportFlow.tsx") + read("../app/admin/upload/FileCard.tsx");
  for (const part of ["<PreviewCards", "<PreviewBadges", "<PreviewOutcome"]) assert.ok(page.includes(part), part);
  assert.ok(!page.includes("blocked_count"), "no second count of blocked rows on the page");
});
