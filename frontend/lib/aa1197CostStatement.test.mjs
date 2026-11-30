// frontend/lib/aa1197CostStatement.test.mjs
// AA-1197 slice 3: AI & spend › Spend › Statement — the pure helpers (lib/costStatement.ts), the BFF rule of the new
// backend paths, the tab wiring, the PDF buttons of Monthly bills and the messages (English and Vietnamese, no issue
// id). Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import {
  BASES, SPEND_STATEMENT_TAB, defaultStatementMonth, rowsOf, statementFilename, statementPath, validStatementMonth,
} from "./costStatement.ts";
import { attachmentName, downloadHeaders, isDownloadPath, withDownloadHeaders } from "./downloadHeaders.ts";
import { canReadAdminPath } from "./rbac.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf8");

test("the statement opens on the previous UTC month and refuses a future or malformed one", () => {
  assert.equal(defaultStatementMonth(new Date("2026-11-30T23:00:00Z")), "2026-10");
  assert.equal(defaultStatementMonth(new Date("2026-01-03T00:00:00Z")), "2025-12");
  assert.equal(validStatementMonth("2026-10", "2026-11"), true);
  assert.equal(validStatementMonth("2026-11", "2026-11"), true);
  assert.equal(validStatementMonth("2026-12", "2026-11"), false);
  assert.equal(validStatementMonth("2026-13", "2027-01"), false);
  assert.equal(validStatementMonth("", "2026-11"), false);
});

test("paths, file names and the rows of a basis", () => {
  assert.equal(statementPath("2026-10"), "/api/admin/cost-statement/2026-10");
  assert.equal(statementPath("2026-10", "csv"), "/api/admin/cost-statement/2026-10/csv");
  assert.equal(statementPath("2026-10", "pdf"), "/api/admin/cost-statement/2026-10/pdf");
  assert.equal(statementFilename("2026-10", "pdf"), "cost-statement-2026-10.pdf");
  assert.deepEqual(BASES, ["aws_bill", "ledger", "fixed_plan"]);
  const st = { rows: [{ key: "aws:infra", basis: "aws_bill" }, { key: "jev", basis: "ledger" }] };
  assert.deepEqual(rowsOf(st, "ledger").map((r) => r.key), ["jev"]);
  assert.deepEqual(rowsOf(undefined, "aws_bill"), []);
});

test("BFF: the AI & spend roles read the statement and the bill PDF", () => {
  for (const role of ["admin", "ai_ops", "finance"]) {
    assert.equal(canReadAdminPath(role, "cost-statement/2026-10/pdf"), true, role);
  }
  for (const role of ["content", "support", "viewer", "customer_success"]) {
    assert.equal(canReadAdminPath(role, "cost-statement/2026-10"), false, role);
  }
  assert.equal(canReadAdminPath("finance", "aws-bills/infra/2026-10/pdf"), true);
});

test("the Spend page lists the Statement tab, rendered by CostStatement", () => {
  const views = read("../app/admin/spend/SpendMonthViews.tsx");
  assert.match(views, /key: SPEND_STATEMENT_TAB, label: "tabStatement"/);
  assert.match(views, /return <CostStatement \/>/);
  assert.equal(SPEND_STATEMENT_TAB, "statement");
  const comp = read("../app/admin/spend/CostStatement.tsx");
  for (const piece of ["DataTable", "statementPath(month, kind)", 'type="month"', "st.rule", "left_out"]) {
    assert.ok(comp.includes(piece), piece);
  }
  assert.ok(!/acc[123]\b/.test(comp), "no internal account key in the tab");
  const bills = read("../app/admin/spend/AwsBills.tsx");
  assert.ok(bills.includes("RowPdfButton") && bills.includes("{ pdf: true"), "a PDF button per row and in the drawer");
});

test("messages: English and Vietnamese, the same keys, no issue id", () => {
  for (const file of ["../app/admin/spend/costStatement.messages.ts", "../app/admin/spend/awsBills.messages.ts"]) {
    const text = read(file);
    assert.ok(!/AA-\d+/.test(text.split("\n").filter((l) => !l.startsWith("//")).join("\n")), file);
  }
  const spend = read("../app/admin/spend/messages.ts");
  assert.match(spend, /tabStatement: "Statement"/);
  assert.match(spend, /tabStatement: "Bảng kê"/);
});

test("the admin BFF forwards the download headers for the Spend downloads only, and only in the backend's shapes", () => {
  const up = (h) => ({ get: (name) => h[name] ?? null });
  const good = {
    "content-disposition": 'attachment; filename="aws-bill-infra-2026-10-r1-closed.pdf"',
    "x-pdf-seal": "mismatch", "x-pdf-sha256": "a".repeat(64), "set-cookie": "zz=1",
  };
  assert.deepEqual(downloadHeaders("aws-bills/infra/2026-10/pdf", up(good)), {
    "content-disposition": good["content-disposition"], "x-pdf-seal": "mismatch", "x-pdf-sha256": "a".repeat(64),
  });
  assert.deepEqual(Object.keys(downloadHeaders("cost-statement/2026-10/csv",
    up({ "content-disposition": 'attachment; filename="cost-statement-2026-10.csv"' }))), ["content-disposition"]);
  assert.deepEqual(downloadHeaders("aws-bills", up(good)), {});                      // not a download
  assert.deepEqual(downloadHeaders("aws-bills/infra/2026-10", up(good)), {});
  assert.deepEqual(downloadHeaders("aws-bills/infra/2026-10/pdf", up({
    "content-disposition": 'inline; filename="x.pdf"', "x-pdf-seal": "<script>", "x-pdf-sha256": "zz",
  })), {});
  assert.equal(isDownloadPath("cost-statement/2026-10/pdf"), true);
  assert.equal(isDownloadPath("cost-statement/2026-10/../x"), false);
  assert.equal(attachmentName('attachment; filename="cost-statement-2026-10.pdf"'), "cost-statement-2026-10.pdf");
  assert.equal(attachmentName('attachment; filename="../x"'), null);
  assert.equal(attachmentName(null), null);
  assert.match(read("../app/api/admin/[...path]/route.ts"), /withDownloadHeaders\(pathStr, res, await answerStaffUpstream/);
  const set = {};
  const answer = { headers: { set: (n, v) => { set[n] = v; } } };
  assert.equal(withDownloadHeaders("cost-statement/2026-10/pdf", { headers: up(good) }, answer), answer);
  assert.deepEqual(Object.keys(set).sort(), ["content-disposition", "x-pdf-seal", "x-pdf-sha256"]);
});

test("usage text: one call is singular in English", () => {
  const text = read("../app/admin/spend/costStatement.messages.ts");
  assert.match(text, /n === 1 \? "1 call"/);
});
