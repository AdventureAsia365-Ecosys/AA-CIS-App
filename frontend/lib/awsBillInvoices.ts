// frontend/lib/awsBillInvoices.ts — the types and pure helpers of the Invoice panel in AI & spend › Spend › Monthly
// bills (a reseller invoice recorded as a month's official AWS bill; backend api/routers/admin_aws_bill_invoices.py →
// api/services/aws_bill_invoices.py). Pure, so lib/aa1277AwsBillInvoices.test.mjs can check it;
// app/admin/spend/AwsBillInvoice.tsx renders it with the kit.

export type InvoiceStatus = "proposed" | "approved" | "rejected" | "withdrawn" | "superseded";

export interface BillInvoice {
  invoice_id: number;
  account_key: string;
  month: string; // YYYY-MM
  invoice_number: string;
  invoice_date: string; // YYYY-MM-DD
  amount_usd: number;
  currency: "USD";
  pdf_sha256: string;
  byte_size: number;
  pdf_filename: string;
  note: string | null;
  estimate_usd: number | null;
  delta_usd: number | null;
  status: InvoiceStatus;
  proposed_by: string;
  proposed_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  self_approved: boolean;
  superseded_at: string | null;
  current: boolean; // the invoice the bill's latest revision links (the month's official figure)
  mine?: boolean; // the viewer recorded it: their reject is a withdrawal, their approval a self-approval
}

export interface InvoicesResp {
  account_key: string;
  month: string;
  invoices: BillInvoice[];
  estimate_usd: number | null; // the Cost Explorer estimate of the bill's latest revision (null: no bill stored)
  bill_status: "estimated" | "final" | "closed" | null;
  two_person_approval: boolean;
}

/** The invoice linked to a bill row (from GET /admin/aws-bills and the bill detail). */
export interface LinkedInvoice {
  invoice_id: number;
  invoice_number: string;
  invoice_date: string;
  amount_usd: number;
  estimate_usd: number | null;
  delta_usd: number | null;
}

/** The largest PDF the API takes (the CIS 514 CHECK; its base64 fits the API Gateway payload). */
export const MAX_INVOICE_PDF_BYTES = 5 * 1024 * 1024;

/** The BFF path of a month's invoices, one invoice's action, or its PDF (JSON + base64). */
export function invoicePath(accountKey: string, month: string,
  opts: { id?: number; action?: "approve" | "reject" | "pdf" } = {}): string {
  const base = `/api/admin/aws-bills/${encodeURIComponent(accountKey)}/${encodeURIComponent(month)}/invoices`;
  if (opts.id === undefined) return base;
  return `${base}/${opts.id}${opts.action ? `/${opts.action}` : ""}`;
}

export interface InvoiceForm {
  invoice_number: string;
  invoice_date: string;
  amount_usd: string;
  file: { name: string; size: number; type: string } | null;
  note: string;
}

export type InvoiceFormError = "numberRequired" | "numberTooLong" | "dateInvalid" | "dateRange" | "amountInvalid"
  | "amountRange" | "fileRequired" | "fileTooBig" | "fileNotPdf" | "noteTooLong";

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const AMOUNT_RE = /^\d{1,7}(\.\d{1,2})?$/;

function dateError(value: string, month: string, today: string): InvoiceFormError | null {
  if (!DATE_RE.test(value) || Number.isNaN(new Date(`${value}T00:00:00Z`).getTime())) return "dateInvalid";
  return value < `${month}-01` || value > today ? "dateRange" : null;
}

function amountError(value: string): InvoiceFormError | null {
  const v = value.trim();
  if (!AMOUNT_RE.test(v)) return "amountInvalid";
  return Number(v) > 1_000_000 ? "amountRange" : null;
}

function fileError(file: InvoiceForm["file"]): InvoiceFormError | null {
  if (!file) return "fileRequired";
  if (file.size > MAX_INVOICE_PDF_BYTES) return "fileTooBig";
  return file.type === "application/pdf" || /\.pdf$/i.test(file.name) ? null : "fileNotPdf";
}

/** The form's problems by field, the same rules the API applies (it checks them again). `today`: YYYY-MM-DD (UTC). */
export function invoiceFormErrors(f: InvoiceForm, month: string, today: string):
  Partial<Record<keyof InvoiceForm, InvoiceFormError>> {
  const out: Partial<Record<keyof InvoiceForm, InvoiceFormError>> = {};
  const number = f.invoice_number.trim();
  if (!number) out.invoice_number = "numberRequired";
  else if (number.length > 64) out.invoice_number = "numberTooLong";
  const date = dateError(f.invoice_date, month, today);
  if (date) out.invoice_date = date;
  const amount = amountError(f.amount_usd);
  if (amount) out.amount_usd = amount;
  const file = fileError(f.file);
  if (file) out.file = file;
  if (f.note.trim().length > 500) out.note = "noteTooLong";
  return out;
}

/** Only an administrator records or decides, and only for a past month (the current month has no invoice yet). */
export function canRecordInvoice(role: string, month: string, today: string): boolean {
  return role === "admin" && month < today.slice(0, 7);
}

/** What the viewer may do with an open proposal: approve (their own only while two-person approval is off) and
 *  reject (their own is a withdrawal). */
export function decisionsFor(role: string, inv: Pick<BillInvoice, "status" | "mine">, twoPerson: boolean):
  { approve: boolean; reject: boolean; withdraw: boolean } {
  if (role !== "admin" || inv.status !== "proposed") return { approve: false, reject: false, withdraw: false };
  const mine = !!inv.mine;
  return { approve: !mine || !twoPerson, reject: !mine, withdraw: mine };
}

/** A signed USD difference ("+$51.15", "−$1.00", "$0.00"), or "—" without an estimate. */
export function signedUsd(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  const abs = Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (Math.round(n * 100) === 0) return `$${abs}`;
  return `${n > 0 ? "+" : "−"}$${abs}`;
}

/** The difference as a share of the estimate ("+28.4 %"), or null when there is no non-zero estimate. */
export function deltaShare(delta: number | null, estimate: number | null): string | null {
  if (delta === null || estimate === null || estimate === 0) return null;
  const pct = (delta / estimate) * 100;
  return `${pct > 0 ? "+" : pct < 0 ? "−" : ""}${Math.abs(pct).toFixed(1)} %`;
}

/** base64 of a file's bytes (the REST API Gateway in front of the API is not binary safe: JSON + base64, AA-741). */
export function bytesToBase64(bytes: Uint8Array): string {
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  return btoa(bin);
}

export function base64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) out[i] = bin.charCodeAt(i);
  return out;
}

/** Today in UTC as YYYY-MM-DD (the API's clock for "not in the future"). */
export function todayUtc(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10);
}
