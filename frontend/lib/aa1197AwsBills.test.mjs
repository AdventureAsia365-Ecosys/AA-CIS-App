// frontend/lib/aa1197AwsBills.test.mjs
// AA-1197 slice 1: AI & spend › Spend › Monthly bills — the pure helpers (lib/awsBills.ts), the BFF rules of the new
// backend paths, the tab wiring and the messages (English and Vietnamese, no issue id). Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import {
  accountText, billPath, billRows, canClose, csvFilename, monthText, pdfFilename, sealNote, statusTone,
} from "./awsBills.ts";
import { canReadAdminPath, canWriteAdminPath } from "./rbac.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf8");

const month = (account_key, m, status, extra = {}) => ({
  bill_id: 1, account_key, month: m, revision: 1, status, estimated: status === "estimated", fetched_at: null,
  final_at: null, closed_at: null, closed_by: null, unblended_total: 1, net_unblended_total: 1, tax_total: 0,
  credit_total: 0, refund_total: 0, marketplace_total: 0, ...extra,
});

test("status tones: estimated warns, final is success, closed is neutral", () => {
  assert.equal(statusTone("estimated"), "warning");
  assert.equal(statusTone("final"), "success");
  assert.equal(statusTone("closed"), "neutral");
});

test("rows: one per account and month, newest month first, then the API's account order", () => {
  const rows = billRows({
    settings: { refresh_enabled: true, close_day: 5, accounts: ["infra", "llm_fallback"] },
    accounts: [
      { account_key: "infra", label: "Main infrastructure", account_id: "<infra-account-id>", configured: true,
        refreshed: true, months: [month("infra", "2026-11", "estimated"), month("infra", "2026-10", "final")] },
      { account_key: "llm_fallback", label: "LLM fallback", account_id: null, configured: true, refreshed: true,
        months: [month("llm_fallback", "2026-11", "estimated")] },
    ],
  });
  assert.deepEqual(rows.map((r) => `${r.account_key}:${r.month}`),
    ["infra:2026-11", "llm_fallback:2026-11", "infra:2026-10"]);
  assert.equal(rows[0].label, "Main infrastructure");
  assert.deepEqual(billRows(undefined), []);
});

test("the account is named by its ID and role, never by an internal key", () => {
  assert.equal(accountText("LLM fallback", "<infra-account-id>"), "<infra-account-id> · LLM fallback");
  assert.equal(accountText("LLM fallback", null), "LLM fallback");
});

test("close: administrator only, final month only", () => {
  assert.equal(canClose("admin", "final"), true);
  assert.equal(canClose("admin", "estimated"), false);
  assert.equal(canClose("admin", "closed"), false);
  for (const role of ["ai_ops", "finance", "viewer", ""]) assert.equal(canClose(role, "final"), false);
});

test("paths and the CSV file name", () => {
  assert.equal(billPath("infra", "2026-10"), "/api/admin/aws-bills/infra/2026-10");
  assert.equal(billPath("infra", "2026-10", { csv: true, revision: 2 }), "/api/admin/aws-bills/infra/2026-10/csv?revision=2");
  assert.equal(billPath("infra", "2026-10", { close: true }), "/api/admin/aws-bills/infra/2026-10/close");
  assert.equal(billPath("infra", "2026-10", { pdf: true, revision: 1 }), "/api/admin/aws-bills/infra/2026-10/pdf?revision=1");
  assert.equal(pdfFilename({ account_key: "infra", month: "2026-10", revision: 1, status: "closed" }),
    "aws-bill-infra-2026-10-r1-closed.pdf");
  assert.equal(csvFilename({ account_key: "infra", month: "2026-10", revision: 1, status: "closed" }),
    "aws-bill-infra-2026-10-r1-closed.csv");
  assert.equal(monthText("2026-10"), "October 2026");
  assert.equal(monthText("bad"), "bad");
});

test("seal notes: sealed or matching is fine, a mismatch is an alarm, pending and unresolved are plain notes", () => {
  const seal = (state) => ({ state, sha256: null, rendered_sha256: "x", match: null, renderer: "r", generated_at: null });
  assert.deepEqual(sealNote(seal("sealed")), { key: "sealOk", alarm: false });
  assert.deepEqual(sealNote(seal("match")), { key: "sealOk", alarm: false });
  assert.deepEqual(sealNote(seal("mismatch")), { key: "sealMismatch", alarm: true });
  assert.deepEqual(sealNote(seal("unsealed")), { key: "sealPending", alarm: false });
  assert.deepEqual(sealNote(seal("unresolved")), { key: "sealUnresolved", alarm: false });
  assert.equal(sealNote(seal("unavailable")), null);
  assert.equal(sealNote(null), null);
});

test("BFF: the AI & spend roles read the bills; refresh and close are writes of admin / ai_ops only", () => {
  for (const role of ["admin", "ai_ops", "finance"]) assert.equal(canReadAdminPath(role, "aws-bills"), true, role);
  for (const role of ["content", "support", "viewer"]) assert.equal(canReadAdminPath(role, "aws-bills"), false, role);
  assert.equal(canWriteAdminPath("admin", "POST", "aws-bills/infra/2026-10/close"), true);
  assert.equal(canWriteAdminPath("ai_ops", "POST", "aws-bills/refresh"), true);
  assert.equal(canWriteAdminPath("finance", "POST", "aws-bills/refresh"), false);
  assert.equal(canWriteAdminPath("viewer", "POST", "aws-bills/infra/2026-10/close"), false);
});

test("the Spend page has the Monthly bills tab, rendered by AwsBills with its own month view", () => {
  const page = read("../app/admin/spend/page.tsx");
  assert.match(page, /\.\.\.MONTH_VIEW_TAB_ITEMS/);
  assert.match(read("../app/admin/spend/SpendMonthViews.tsx"), /key: SPEND_BILLS_TAB, label: "tabBills"/);
  assert.match(page, /<MonthView tab=\{tab\}/);
  assert.match(read("./awsBills.ts"), /export const SPEND_BILLS_TAB = "bills";/);
  assert.match(read("../app/admin/spend/SpendMonthViews.tsx"), /return <AwsBills \/>/);
  const comp = read("../app/admin/spend/AwsBills.tsx");
  for (const piece of ["ConfirmModal", "Drawer", "DataTable", "WriteOnly", "canClose(role, b.status, b.invoice_pending)",
    "billPath(b.account_key, b.month, { csv: true"]) assert.ok(comp.includes(piece), piece);
  assert.ok(!/acc[123]\b/.test(comp), "no internal account key in the tab");
});

test("messages: English and Vietnamese, the same keys, no issue id", () => {
  const text = read("../app/admin/spend/awsBills.messages.ts");
  assert.ok(!/AA-\d+/.test(text.split("\n").filter((l) => !l.startsWith("//")).join("\n")));
  const spend = read("../app/admin/spend/messages.ts");
  assert.match(spend, /tabBills: "Monthly bills"/);
  assert.match(spend, /tabBills: "Hoá đơn tháng"/);
});
