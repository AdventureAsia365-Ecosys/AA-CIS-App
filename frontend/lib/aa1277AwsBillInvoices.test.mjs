// frontend/lib/aa1277AwsBillInvoices.test.mjs
// AI & spend › Spend › Monthly bills, the Invoice panel (a reseller invoice as a month's official AWS bill): the pure
// helpers (lib/awsBillInvoices.ts), the official figure and the close rule (lib/awsBills.ts), the BFF rules of the new
// backend paths, and the messages (English and Vietnamese, no issue id). Run: npm run test:unit.

import assert from "node:assert/strict";
import { formatUsd } from "../app/_kit/core/format.ts";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import {
  MAX_INVOICE_PDF_BYTES, base64ToBytes, bytesToBase64, canRecordInvoice, decisionsFor, deltaShare, invoiceFormErrors,
  invoicePath, todayUtc,
} from "./awsBillInvoices.ts";
import { canClose, officialTotal } from "./awsBills.ts";
import { canReadAdminPath, canWriteAdminPath } from "./rbac.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf8");
const form = (over = {}) => ({
  invoice_number: "ZZ-INV-2026-11", invoice_date: "2026-12-03", amount_usd: "231.40",
  file: { name: "zz invoice.pdf", size: 1200, type: "application/pdf" }, note: "", ...over,
});

test("the invoice paths", () => {
  assert.equal(invoicePath("infra", "2026-11"), "/api/admin/aws-bills/infra/2026-11/invoices");
  assert.equal(invoicePath("infra", "2026-11", { id: 7, action: "approve" }),
    "/api/admin/aws-bills/infra/2026-11/invoices/7/approve");
  assert.equal(invoicePath("infra", "2026-11", { id: 7, action: "pdf" }), "/api/admin/aws-bills/infra/2026-11/invoices/7/pdf");
});

test("the form follows the API's rules", () => {
  assert.deepEqual(invoiceFormErrors(form(), "2026-11", "2026-12-04"), {});
  const bad = invoiceFormErrors(form({ invoice_number: " ", invoice_date: "2026-10-31", amount_usd: "12.345",
    file: null, note: "n".repeat(501) }), "2026-11", "2026-12-04");
  assert.deepEqual(bad, { invoice_number: "numberRequired", invoice_date: "dateRange", amount_usd: "amountInvalid",
    file: "fileRequired", note: "noteTooLong" });
  assert.equal(invoiceFormErrors(form({ invoice_date: "2026-12-05" }), "2026-11", "2026-12-04").invoice_date, "dateRange");
  assert.equal(invoiceFormErrors(form({ invoice_date: "3/12/2026" }), "2026-11", "2026-12-04").invoice_date, "dateInvalid");
  assert.equal(invoiceFormErrors(form({ amount_usd: "1000000.01" }), "2026-11", "2026-12-04").amount_usd, "amountRange");
  assert.equal(invoiceFormErrors(form({ amount_usd: "-1" }), "2026-11", "2026-12-04").amount_usd, "amountInvalid");
  assert.equal(invoiceFormErrors(form({ file: { name: "a.png", size: 10, type: "image/png" } }), "2026-11",
    "2026-12-04").file, "fileNotPdf");
  assert.equal(invoiceFormErrors(form({ file: { name: "a.pdf", size: MAX_INVOICE_PDF_BYTES + 1, type: "" } }),
    "2026-11", "2026-12-04").file, "fileTooBig");
});

test("who records and who decides (maker-checker)", () => {
  assert.equal(canRecordInvoice("admin", "2026-11", "2026-12-04"), true);
  assert.equal(canRecordInvoice("admin", "2026-12", "2026-12-04"), false);   // the current month has no invoice yet
  assert.equal(canRecordInvoice("finance", "2026-11", "2026-12-04"), false);
  const open = { status: "proposed", mine: false };
  assert.deepEqual(decisionsFor("admin", open, true), { approve: true, reject: true, withdraw: false });
  assert.deepEqual(decisionsFor("admin", { ...open, mine: true }, true), { approve: false, reject: false, withdraw: true });
  assert.deepEqual(decisionsFor("admin", { ...open, mine: true }, false), { approve: true, reject: false, withdraw: true });
  assert.deepEqual(decisionsFor("ai_ops", open, false), { approve: false, reject: false, withdraw: false });
  assert.deepEqual(decisionsFor("admin", { status: "approved" }, false), { approve: false, reject: false, withdraw: false });
});

test("the difference and the official figure", () => {
  // The difference is the kit money rule's signed form (AA-1248).
  assert.equal(formatUsd(51.15, { signed: true }), "+51.15 USD");
  assert.equal(formatUsd(-1, { signed: true }), "-1.00 USD");
  assert.equal(formatUsd(0, { signed: true }), "0.00 USD");
  assert.equal(formatUsd(null, { signed: true }), "—");
  assert.equal(deltaShare(51.15, 180.25), "+28.4 %");
  assert.equal(deltaShare(5, 0), null);
  assert.equal(officialTotal({ official_total: 231.4, unblended_total: 180.25 }), 231.4);
  assert.equal(officialTotal({ unblended_total: 180.25 }), 180.25);
  assert.equal(canClose("admin", "final", true), false);
  assert.equal(canClose("admin", "final", false), true);
  assert.equal(canClose("admin", "final"), true);
});

test("base64 round trip and today in UTC", () => {
  const bytes = new Uint8Array([37, 80, 68, 70, 45, 0, 255, 128]);
  assert.deepEqual(base64ToBytes(bytesToBase64(bytes)), bytes);
  assert.equal(todayUtc(new Date("2026-12-04T23:30:00Z")), "2026-12-04");
});

test("the BFF lets the spend roles read and the spend writers post the invoice paths", () => {
  assert.equal(canReadAdminPath("finance", "aws-bills/infra/2026-11/invoices"), true);
  assert.equal(canReadAdminPath("finance", "aws-bills/infra/2026-11/invoices/7/pdf"), true);
  assert.equal(canReadAdminPath("content", "aws-bills/infra/2026-11/invoices"), false);
  assert.equal(canWriteAdminPath("admin", "POST", "aws-bills/infra/2026-11/invoices"), true);
  assert.equal(canWriteAdminPath("admin", "POST", "aws-bills/infra/2026-11/invoices/7/approve"), true);
  assert.equal(canWriteAdminPath("finance", "POST", "aws-bills/infra/2026-11/invoices"), false);
});

test("the messages exist in both languages and never show an issue id", () => {
  const src = read("../app/admin/spend/awsBillInvoice.messages.ts");
  assert.doesNotMatch(src, /AA-\d+/);
  const [en, vi] = src.split(/\n  \},\n  \{\n/);
  const keys = (block) => [...block.matchAll(/^ {4}([a-zA-Z]+):/gm)].map((m) => m[1]).sort();
  assert.deepEqual(keys(vi), keys(en));
  assert.match(read("../app/admin/spend/AwsBills.tsx"), /<InvoicePanel b=\{b\}/);
});
