// frontend/lib/budgetHealth.ts — AA-1310: the budget-health strip of Spend and AI gateway (backend
// api/services/budget_health.py, GET /admin/ai-gateway/budget-health). The API sends the figures and the state by the
// rule of the budget bell; the page only words them, so a bell and its line never show two percents. Pure, so
// lib/aa1310BudgetHealth.test.mjs can check it.

export type BudgetPeriod = "day" | "month";
export type HealthState = "ok" | "warning" | "reached" | "no_spend" | "off";
export type HealthTier = "provider" | "job" | "central" | "connection" | "tenant" | "app" | "app_stage"
  | "copy_refresh";

/** The last bell of a budget, with the figures it rang with and the period they belong to. */
export interface BudgetWarning {
  id: number;
  at: string;
  period: BudgetPeriod;
  /** "2026-11-30" (a UTC day) or "2026-11" (a UTC month). */
  period_name: string;
  /** False: the period it rang in is over, so the line's own figure started again at 0. */
  running: boolean;
  spent_usd: number | null;
  cap_usd: number | null;
  used_pct: number | null;
  message: string;
}

export interface BudgetLine {
  key: string;
  tier: HealthTier;
  provider: string;
  scope: string;
  period: BudgetPeriod;
  period_name: string;
  resets_at: string;
  spent_usd: number;
  cap_usd: number;
  used_pct: number;
  alert_pct: number;
  stops: boolean | null;                 // null = the app did not say
  state: HealthState;
  warning: BudgetWarning | null;
  label?: string | null;
  connection_key?: string;
  kind?: string;
  account_id?: string | null;
}

export interface BudgetHealthResp {
  generated_at: string;
  time_zone: "UTC";
  lines: BudgetLine[];
  counts: Record<HealthState, number>;
  focus: string | null;
  errors: { source: string; error: string }[];
}

export const BUDGET_HEALTH_API = "/api/admin/ai-gateway/budget-health";

/** The strip's read; a bell link names its budget and its notice (`?budget=&notice=`), passed on as they are. */
export function budgetHealthPath(budget: string | null, notice: string | null): string {
  const q = new URLSearchParams();
  if (budget) q.set("budget", budget);
  if (notice && /^[1-9]\d{0,17}$/.test(notice)) q.set("notice", notice);
  const s = q.toString();
  return s ? `${BUDGET_HEALTH_API}?${s}` : BUDGET_HEALTH_API;
}

export const lineId = (x: Pick<BudgetLine, "key" | "period">): string => `${x.key}|${x.period}`;

export const HEALTH_TONE = {
  ok: "success", warning: "warning", reached: "danger", no_spend: "neutral", off: "neutral",
} as const satisfies Record<HealthState, string>;

/** The lines shown before "Show all": the budget a bell link asked for first, then every budget near or at its cap,
 *  then the ones with a warning in the running or the last period. */
export function attentionLines(lines: readonly BudgetLine[], focus: string | null): BudgetLine[] {
  const rank = (x: BudgetLine) => (x.key === focus ? 0 : x.state === "reached" ? 1 : x.state === "warning" ? 2
    : x.warning ? 3 : 4);
  return lines.map((x) => ({ x, r: rank(x) })).filter((v) => v.r < 4).sort((a, b) => a.r - b.r).map((v) => v.x);
}

/** The strip's one answer; `unknown` when a source could not be read and nothing else is wrong (never "fine"). */
export function headline(d: Pick<BudgetHealthResp, "counts" | "errors">): "reached" | "warning" | "unknown" | "ok" {
  if (d.counts.reached > 0) return "reached";
  if (d.counts.warning > 0) return "warning";
  return d.errors.length > 0 ? "unknown" : "ok";
}

/** A whole percent, as the bell writes it ("84 %"). */
export function wholePct(v: number | null | undefined): string {
  return v == null ? "—" : `${Math.round(v)} %`;
}

/** Did the bell ring for its share of the cap? Otherwise a run was stopped (its own cap): the message says why. */
export function rangForShare(w: BudgetWarning, alertPct: number): boolean {
  return w.used_pct != null && Math.round(w.used_pct) >= Math.round(alertPct);
}
