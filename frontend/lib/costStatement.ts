// frontend/lib/costStatement.ts — AA-1197 slice 3: the types and pure helpers of AI & spend › Spend › Statement (the
// whole system's monthly cost: every AWS account's stored bill, the vendors of the system's own ledgers and the fixed
// plans of Platform › Settings; backend api/routers/admin_cost_statement.py → api/services/cost_statement.py).
// Pure, so lib/aa1197CostStatement.test.mjs can check it; app/admin/spend/CostStatement.tsx renders it with the kit.

export type Basis = "aws_bill" | "ledger" | "fixed_plan";
export const BASES: readonly Basis[] = ["aws_bill", "ledger", "fixed_plan"];

export interface StatementRow {
  key: string;
  group: "aws" | "vendor" | "fixed";
  name: string;
  basis: Basis;
  basis_label: string;
  status: "estimated" | "final" | "closed" | null;
  calls: number | null;
  detail: string | null;
  amount_usd: number;
  amount_exact: string;
  account_key?: string;
  account_id?: string | null;
  revision?: number;
  fetched_at?: string | null;
}

export interface Statement {
  month: string;
  currency: "USD";
  generated_at: string;
  rows: StatementRow[];
  missing_accounts: { account_key: string; label: string; account_id: string | null;
    reason: "no_bill" | "not_configured" }[];
  // covered false: the account's stored AWS bill does not cover the ledger's Bedrock spend (a payer change); the
  // uncovered part is then a ledger row of its own (key bedrock_uncovered:<account>).
  left_out: { key: string; name: string; calls: number; amount_usd: number; reason: string; covered: boolean | null;
    uncovered_usd?: number }[];
  not_included: { key: string; name: string; reason: string }[];
  totals: { by_basis: Record<Basis, number>; grand_total: number; grand_total_exact: string };
  basis_labels: Record<Basis, string>;
  rule: string;
  errors: { source: string; message: string }[];
}

/** The Statement tab of the Spend page (`/admin/spend?tab=statement`). */
export const SPEND_STATEMENT_TAB = "statement";

const MONTH_RE = /^\d{4}-(0[1-9]|1[0-2])$/;

/** The previous UTC month: what a statement opens on when the stored bills name no closed month. */
export function defaultStatementMonth(now: Date = new Date()): string {
  const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 1));
  return d.toISOString().slice(0, 7);
}

/** AA-1310: does the statement of `month` still move? The running month, or a month with an estimated AWS bill. */
export function isProvisional(st: Pick<Statement, "month" | "rows" | "missing_accounts">, thisMonth: string): boolean {
  return st.month >= thisMonth || st.rows.some((r) => r.status === "estimated")
    || st.missing_accounts.some((m) => m.reason === "no_bill");
}

/** May `month` be asked for? A real YYYY-MM month that is not after `thisMonth`. */
export function validStatementMonth(month: string, thisMonth: string): boolean {
  return MONTH_RE.test(month) && month <= thisMonth;
}

/** The BFF path of a statement (same-origin; the BFF adds the admin secret); `kind` = its CSV or PDF. */
export function statementPath(month: string, kind: "json" | "csv" | "pdf" = "json"): string {
  const base = `/api/admin/cost-statement/${encodeURIComponent(month)}`;
  return kind === "json" ? base : `${base}/${kind}`;
}

/** The file name a statement download gets (the server sends the same in Content-Disposition). */
export function statementFilename(month: string, kind: "csv" | "pdf"): string {
  return `cost-statement-${month}.${kind}`;
}

/** The rows of one basis, in the API's order. */
export function rowsOf(st: Statement | undefined, basis: Basis): StatementRow[] {
  return (st?.rows ?? []).filter((r) => r.basis === basis);
}
