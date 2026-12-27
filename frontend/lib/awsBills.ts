// frontend/lib/awsBills.ts — AA-1197 slice 1: the types and pure helpers of AI & spend › Spend › Monthly bills (the
// monthly AWS bill of each ecosystem account, backend api/routers/admin_aws_bills.py → api/services/aws_bills.py).
// Pure, so lib/aa1197AwsBills.test.mjs can check it; app/admin/spend/AwsBills.tsx renders it with the kit.
// The account is shown by its AWS account ID (sent by the API at run time) and a role label, never an internal key.

import type { LinkedInvoice } from "./awsBillInvoices.ts";
import { attachmentName } from "./downloadHeaders.ts";

export type BillStatus = "estimated" | "final" | "closed";

export interface BillMonth {
  bill_id: number;
  account_key: string;
  month: string; // YYYY-MM
  revision: number;
  revisions?: number;
  status: BillStatus;
  estimated: boolean;
  fetched_at: string | null;
  final_at: string | null;
  closed_at: string | null;
  closed_by: string | null;
  unblended_total: number;
  net_unblended_total: number;
  tax_total: number;
  credit_total: number;
  refund_total: number;
  marketplace_total: number;
  unblended_total_exact?: string;
  /** AA-1277: "invoice" when an approved reseller invoice is the month's official figure (`invoice`). */
  source?: "ce" | "invoice";
  official_total?: number;
  invoice?: LinkedInvoice | null;
  invoice_pending?: boolean;
}

/** The month's official figure: the reseller invoice amount when one is linked, else the Cost Explorer total. */
export function officialTotal(m: Pick<BillMonth, "official_total" | "unblended_total">): number {
  return m.official_total ?? m.unblended_total;
}

export interface BillAccount {
  account_key: string;
  label: string;
  account_id: string | null;
  configured: boolean;
  refreshed: boolean;
  months: BillMonth[];
}

export interface BillsResp {
  accounts: BillAccount[];
  settings: { refresh_enabled: boolean; close_day: number; accounts: string[] };
}

export interface BillGroup {
  key: string;
  unblended: number;
  net_unblended: number;
  unblended_exact: string;
  record_types: { record_type: string; unblended: number; net_unblended: number; unblended_exact: string;
    estimated: boolean }[];
}

export interface BillDetail extends BillMonth {
  label: string;
  account_id: string | null;
  pdf_seal?: PdfSeal | null;
  by_service: BillGroup[];
  by_billing_entity: BillGroup[];
}

export interface BillRow extends BillMonth {
  label: string;
  account_id: string | null;
}

export type BadgeTone = "warning" | "success" | "neutral";

/** The kit Badge tone of a status: estimated = warning (AWS may still revise it), final = success, closed = neutral. */
export function statusTone(status: BillStatus): BadgeTone {
  return status === "estimated" ? "warning" : status === "final" ? "success" : "neutral";
}

/** The bills list read (Monthly bills and the Statement's opening month share its cache). */
export const BILLS_LIST_API = "/api/admin/aws-bills";
export const BILLS_LIST_KEY = ["aws-bills"] as const;

/** AA-1310: the newest month whose bills no longer move: every account that has a bill by then (that month or an earlier
 *  one) has a final or closed bill for it. Bills names it and Statement opens on it. Null when there is none yet. */
export function lastClosedMonth(resp: BillsResp | undefined): string | null {
  const accounts = resp?.accounts ?? [];
  const settled = (month: string) => accounts.every(({ months }) => {
    const bill = months.find((m) => m.month === month);
    return bill ? bill.status !== "estimated" : months.every((m) => m.month > month);
  });
  const all = new Set(accounts.flatMap((a) => a.months.map((m) => m.month)));
  return [...all].filter(settled).sort().at(-1) ?? null;
}

/** One table row per (account, month), newest month first, then the account order of the API. */
export function billRows(resp: BillsResp | undefined): BillRow[] {
  if (!resp) return [];
  const rows: BillRow[] = [];
  resp.accounts.forEach((a) => {
    a.months.forEach((m) => rows.push({ ...m, label: a.label, account_id: a.account_id }));
  });
  const order = new Map(resp.accounts.map((a, i) => [a.account_key, i] as const));
  return rows.sort((x, y) => (x.month === y.month
    ? (order.get(x.account_key) ?? 0) - (order.get(y.account_key) ?? 0)
    : x.month < y.month ? 1 : -1));
}

/** The account as the page names it: "<12-digit ID> · <role>", or the role alone when the ID is unknown. */
export function accountText(label: string, accountId: string | null): string {
  return accountId ? `${accountId} · ${label}` : label;
}

/** Only an administrator may close, only a final month, and not while a recorded invoice waits for approval. */
export function canClose(role: string, status: BillStatus, invoicePending = false): boolean {
  return role === "admin" && status === "final" && !invoicePending;
}

/** The BFF path of a bill (same-origin; the BFF adds the admin secret). `csv` / `pdf` = its server-built file. */
export function billPath(accountKey: string, month: string, opts: { csv?: boolean; pdf?: boolean; close?: boolean;
  revision?: number } = {}): string {
  const base = `/api/admin/aws-bills/${encodeURIComponent(accountKey)}/${encodeURIComponent(month)}`;
  const tail = opts.csv ? "/csv" : opts.pdf ? "/pdf" : opts.close ? "/close" : "";
  return `${base}${tail}${opts.revision ? `?revision=${opts.revision}` : ""}`;
}

/** The file name the CSV download gets (the server sends the same in Content-Disposition). */
export function csvFilename(b: Pick<BillMonth, "account_key" | "month" | "revision" | "status">): string {
  return `aws-bill-${b.account_key}-${b.month}-r${b.revision}-${b.status}.csv`;
}

/** The file name of a bill's PDF (AA-1197 slice 3; the server sends the same in Content-Disposition). */
export function pdfFilename(b: Pick<BillMonth, "account_key" | "month" | "revision" | "status">): string {
  return csvFilename(b).replace(/\.csv$/, ".pdf");
}

/** The seal state of a closed month's PDF (CIS 503), rendered and compared on the server for the bill detail. */
export type SealState = "sealed" | "match" | "mismatch" | "unsealed" | "unresolved" | "unavailable" | "not_closed";

export interface PdfSeal {
  state: SealState;
  sha256: string | null;          // the sealed copy's SHA-256 (null: not sealed yet)
  rendered_sha256: string;        // today's rendering
  match: boolean | null;
  renderer: string;
  generated_at: string | null;
}

/** What the drawer says about the seal: the message key and whether it is an alarm (a red badge). */
export function sealNote(seal: PdfSeal | null | undefined): { key: "sealOk" | "sealMismatch" | "sealPending"
  | "sealUnresolved"; alarm: boolean } | null {
  if (!seal) return null;
  if (seal.state === "sealed" || seal.state === "match") return { key: "sealOk", alarm: false };
  if (seal.state === "mismatch") return { key: "sealMismatch", alarm: true };
  if (seal.state === "unsealed") return { key: "sealPending", alarm: false };
  if (seal.state === "unresolved") return { key: "sealUnresolved", alarm: false };
  return null;
}

/** Fetch a same-origin file and hand it to the browser under the server's file name (Content-Disposition, forwarded by
 *  the admin BFF for these downloads: lib/downloadHeaders.ts), else `filename`. Returns the PDF seal state when the
 *  server sent one (X-Pdf-Seal), so the caller can warn about a rendering that differs from its sealed copy. */
export async function downloadFile(path: string, filename: string): Promise<{ seal: SealState | null }> {
  const res = await fetch(path);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const seal = (res.headers.get("x-pdf-seal") as SealState | null) ?? null;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = attachmentName(res.headers.get("content-disposition")) ?? filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
  return { seal };
}

/** A month "YYYY-MM" as "October 2026" (UTC; English or Vietnamese month names from Intl). */
export function monthText(month: string, locale = "en"): string {
  const d = new Date(`${month}-01T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return month;
  return d.toLocaleDateString(locale === "vi" ? "vi-VN" : "en-US", { month: "long", year: "numeric",
    timeZone: "UTC" });
}

/** The Monthly bills tab of the Spend page (`/admin/spend?tab=bills`). */
export const SPEND_BILLS_TAB = "bills";
