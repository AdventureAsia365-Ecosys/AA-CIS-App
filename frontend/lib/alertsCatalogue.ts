// lib/alertsCatalogue.ts — AA-1171: Platform › Alerts › Catalogue (types + pure helpers).
//
// Mirrors GET /admin/platform/alerts/catalogue (backend api/services/alerts_catalogue.py). One row per alert
// condition: CloudWatch alarms, EventBridge rules that notify a topic, budgets and cost anomaly alerts, and the
// in-app checks of CIS, Booking and the partner CRM. Pure, so the node tests and a Playwright spec can import it.

export const CATALOGUE_PATH = "/api/admin/platform/alerts/catalogue";

export type AlertType =
  | "metric" | "metric_math" | "composite" | "eventbridge" | "budget" | "cost_anomaly" | "in_app_check";
export type EditableVia = "settings" | "terraform" | "none";
export type Severity = "page" | "ticket";

export interface CatalogueRow {
  id: string;
  name: string;
  app: string | null;
  app_label: string;
  component: string | null;
  type: AlertType;
  source: string;
  severity: Severity | null;
  mutable: boolean | null;
  condition: string | null;
  threshold: string | null;
  threshold_source: string | null;
  editable_via: EditableVia;
  edit_href: string | null;
  channel: string[];
  runbook: string | null;
  owner_role: string;
  state: string | null;
  state_since: string | null;
  last_alert_at: string | null;
  account_id: string | null;
  freshness: string | null;
  coverage_gap: string | null;
  description: string | null;
  /** AA-1311: where the condition itself is seen (an admin page, the alarm in the AWS console); a cached answer of an
   *  older API has no such key. */
  open_href?: string | null;
}

export interface SourceFreshness {
  status: string | null;
  as_of?: string | null;
  reason?: string | null;
  message?: string | null;
}

export interface CatalogueSummary {
  total: number;
  by_type: Record<string, number>;
  by_app: Record<string, number>;
  by_severity: { page: number; ticket: number; untagged: number };
  firing: number;
  firing_by_app: Record<string, number>;
  page_firing: number;
  gaps: number;
}

export interface CatalogueResp {
  as_of: string;
  environment: string;
  summary: CatalogueSummary;
  freshness: Record<string, SourceFreshness>;
  rows: CatalogueRow[];
  gaps: { key: string; text: string }[];
}

export const TYPES: AlertType[] = [
  "metric", "metric_math", "composite", "eventbridge", "budget", "cost_anomaly", "in_app_check",
];
export const SOURCES = ["aws", "cis", "booking", "crm", "budgets"] as const;

export interface CatalogueFilter {
  q: string;
  app: string;
  type: string;
  severity: string;
  state: string;
  edit: string;
  gaps: string;
}

/** "ALARM" rows are firing; budgets and rows of other accounts have no live state ("not_live"). */
export function isFiring(r: Pick<CatalogueRow, "state">): boolean {
  return r.state === "ALARM";
}

/** AA-1311: a row whose own set-up has a gap. The in-app checks all carry the same standing note ("runs in the API
 *  process"), which is no gap of the row: the API's summary counts them the same way. */
export function hasGap(r: Pick<CatalogueRow, "coverage_gap" | "source">): boolean {
  return Boolean(r.coverage_gap) && (r.source === "cloudwatch" || r.source === "eventbridge");
}

function severityOk(r: CatalogueRow, want: string): boolean {
  if (!want) return true;
  return want === "untagged" ? r.severity === null : r.severity === want;
}

function stateOk(r: CatalogueRow, want: string): boolean {
  if (want === "firing") return isFiring(r);
  if (want === "quiet") return !isFiring(r);
  return true;
}

function textOk(r: CatalogueRow, q: string): boolean {
  if (!q) return true;
  const hay = [r.name, r.condition, r.description, r.component, r.threshold_source].filter(Boolean).join(" ");
  return hay.toLowerCase().includes(q.trim().toLowerCase());
}

/** Does a row pass the page's filters (all strings from the URL; empty = no filter)? */
export function matchesRow(r: CatalogueRow, f: CatalogueFilter): boolean {
  const checks = [
    !f.app || (r.app ?? "") === f.app,
    !f.type || r.type === f.type,
    severityOk(r, f.severity),
    stateOk(r, f.state),
    !f.edit || r.editable_via === f.edit,
    f.gaps !== "1" || hasGap(r),
    textOk(r, f.q),
  ];
  return checks.every(Boolean);
}

/** The app filter's options with their row counts, by name. */
export function appOptions(rows: CatalogueRow[]): { value: string; label: string }[] {
  const seen = new Map<string, { label: string; n: number }>();
  for (const r of rows) if (r.app) seen.set(r.app, { label: r.app_label, n: (seen.get(r.app)?.n ?? 0) + 1 });
  return [...seen.entries()].sort((a, b) => a[1].label.localeCompare(b[1].label))
    .map(([value, { label, n }]) => ({ value, label: `${label} (${n})` }));
}

/** A source that did not answer, for the notice above the table. */
export function staleSources(freshness: Record<string, SourceFreshness>): string[] {
  return Object.entries(freshness).filter(([, f]) => f && f.status && f.status !== "ok").map(([k]) => k);
}

// ── AA-1311: the on-call view ─────────────────────────────────────────────────────────────────

const SEVERITY_ORDER: Record<string, number> = { page: 0, ticket: 1 };

/** When the alert started, else its last alert (an in-app check only knows that). */
export function firingSince(r: Pick<CatalogueRow, "state_since" | "last_alert_at">): { at: string | null; exact: boolean } {
  return r.state_since ? { at: r.state_since, exact: true } : { at: r.last_alert_at, exact: false };
}

/** What fires now: page severity first, then ticket, then untagged; the newest first inside each. */
export function firingRows(rows: CatalogueRow[]): CatalogueRow[] {
  const rank = (r: CatalogueRow) => SEVERITY_ORDER[r.severity ?? ""] ?? 2;
  const at = (r: CatalogueRow) => Date.parse(firingSince(r).at ?? "") || 0;
  return rows.filter(isFiring).sort((a, b) => rank(a) - rank(b) || at(b) - at(a) || a.name.localeCompare(b.name));
}

/** The first sentence of a text ("e.g. 5.2 s" does not end one: a sentence ends at a stop before a capital letter). */
export function firstSentence(text: string): string {
  const m = /^([\s\S]+?[.!?])\s+(?=[A-Z])/.exec(text.trim());
  return m ? m[1] : text.trim();
}

/** What an alert means, in one plain sentence: an in-app check's title is that sentence (its description is what to
 *  do); an alarm, rule or budget says it at the start of its description. */
export function meaning(r: CatalogueRow): string {
  if (r.type === "in_app_check") return r.condition || r.name;
  return r.description ? firstSentence(r.description) : r.condition || r.name;
}

/** What to do next, when the row says it: an in-app check's action, or the rest of an alarm's description. */
export function nextStep(r: CatalogueRow): string | null {
  if (!r.description) return null;
  if (r.type === "in_app_check") return r.description;
  return r.description.trim().slice(firstSentence(r.description).length).trim() || null;
}

/** The counted chips over the table. Each count is the number of rows its chip leaves in the table. */
export const QUICK = ["all", "firing", "page", "untagged", "gaps"] as const;
export type Quick = (typeof QUICK)[number];
const QUICK_KEYS: Record<Quick, Partial<CatalogueFilter>> = {
  all: {}, firing: { state: "firing" }, page: { severity: "page" }, untagged: { severity: "untagged" }, gaps: { gaps: "1" },
};
const NO_FILTER: CatalogueFilter = { q: "", app: "", type: "", severity: "", state: "", edit: "", gaps: "" };

export function quickCount(rows: CatalogueRow[], quick: Quick): number {
  return rows.filter((r) => matchesRow(r, { ...NO_FILTER, ...QUICK_KEYS[quick] })).length;
}

/** The URL change of a chip: its own key, the keys of the other chips cleared (search, app and type stay). */
export function quickChange(quick: Quick): Record<string, string | null> {
  return { state: null, severity: null, gaps: null, ...QUICK_KEYS[quick] };
}

/** The chip the filters stand for, or null (a combination no chip has). */
export function quickOf(f: Pick<CatalogueFilter, "state" | "severity" | "gaps">): Quick | null {
  const now = { state: f.state, severity: f.severity, gaps: f.gaps };
  return QUICK.find((k) => {
    const want = { state: "", severity: "", gaps: "", ...QUICK_KEYS[k] };
    return want.state === now.state && want.severity === now.severity && want.gaps === now.gaps;
  }) ?? null;
}

/** The part of the recipients page (lib/alertRecipients.ts AlertRecipientsPage) the cards read. */
export interface Receivers {
  bootstrap: { email: string; state: string | null } | null;
  ops_fallback_email: string | null;
  ops_fallback_is_bootstrap?: boolean;
  recipients: { email: string; status: string; topic?: string }[];
}

/** The address from Terraform an alert on the alerts topic also reaches: the bootstrap one once it is confirmed, or for
 *  a CIS check (the app's own mail path) the fallback one. The fallback may be the bootstrap address, whose SNS state
 *  does not matter then. */
function fixedReceiver(source: string, p: Receivers): string | null | undefined {
  if (source !== "cis") return p.bootstrap?.state === "confirmed" ? p.bootstrap.email : null;
  return p.ops_fallback_is_bootstrap ? p.bootstrap?.email : p.ops_fallback_email;
}

/** SNS did not say whether the Terraform address is confirmed: the page cannot tell, which is not "nobody". */
function fixedUnread(source: string, topics: readonly string[], p: Receivers): boolean {
  return source !== "cis" && topics.includes("alerts") && p.bootstrap?.state === null;
}

/** The confirmed addresses an alert reaches, or null when this page cannot know (another app's own mail path, a channel
 *  that is no topic of ours, a subscription state nobody could read). */
export function receiversOf(r: Pick<CatalogueRow, "channel" | "source">, p: Receivers | undefined): string[] | null {
  if (!p || !["cloudwatch", "eventbridge", "cis"].includes(r.source)) return null;
  const topics = (["alerts", "page"] as const).filter((k) => r.channel.some((c) => c.startsWith(`${k} topic`)));
  if (topics.length === 0) return null;
  const out = p.recipients.filter((x) => x.status === "confirmed" && topics.some((k) => k === (x.topic ?? "alerts")))
    .map((x) => x.email);
  const fixed = topics.includes("alerts") ? fixedReceiver(r.source, p) : null;
  if (fixed) out.push(fixed);
  return out.length === 0 && fixedUnread(r.source, topics, p) ? null : [...new Set(out)];
}
