// frontend/lib/platform.ts
// AA-884 (S241 GĐ7 / GĐ8 / GĐ10) — response types and small formatters for App health,
// Audit log and Cost per app pages. The shapes mirror the backend exactly:
//   GET /admin/platform/apps            api/services/platform_apps.py  collect_apps()
//   GET /admin/platform/audit           api/services/platform_audit.py list_audit()
//   GET /admin/platform/audit/verify    api/services/platform_audit.py verify_chain_cached()
//   GET /admin/platform/cost            api/services/platform_cost.py  cost_by_app()
//   POST /admin/cost-explorer/check     api/routers/admin_llm_ops.py   check_cost_explorer()
// Browser calls go through the same-origin BFF /api/admin/[...path] (lib/rbac.ts: "platform" is
// admin only; cost-explorer is open to staff at the BFF and re-checked by the backend, spend.*).

import type { Reasoned } from "./healthReasons.ts";

// ── Apps ──────────────────────────────────────────────────────────────────────────────────────

export type AppStatus = "ok" | "degraded" | "down" | "unknown";

/** S243 — the ONE wording of an app status, used by the App health drawer and the app rows of /admin/overview. */
export const APP_STATUS_LABEL: Record<AppStatus, { label: string; tone: "success" | "warning" | "danger" | "neutral" }> = {
  ok: { label: "Healthy", tone: "success" },
  degraded: { label: "Needs a look", tone: "warning" },
  down: { label: "Down", tone: "danger" },
  unknown: { label: "Unknown", tone: "neutral" },
};

/** api/services/app_health.py overall_status(): the status both pages show, and what it is based on. */
export interface AppHealthVerdict extends Reasoned {
  status: AppStatus;
  reason: string;
  basis: string[];
}

/** The phrasings basisText() picks from (English; the Vietnamese side is lib/platform.messages.ts BASIS_MESSAGES). */
export const BASIS_WORDS = {
  noAnswerTraffic: "its health check did not answer; its traffic of the last 24 hours is shown too",
  noAnswer: "its health check did not answer (no traffic numbers right now)",
  probeTraffic: "based on its health check and its traffic of the last 24 hours",
  traffic: "based on its traffic of the last 24 hours (AWS CloudWatch); it has no health check",
  probe: "based on its health check (no traffic numbers right now)",
};

/** "based on its health check and its traffic …" — one phrasing of `overall.basis` for both pages. `words`: the UI
 * language's phrasings (AA-994), English when left out. */
// basis strings: api/services/app_health.py PROBE_BASIS / PROBE_NO_ANSWER_BASIS / TRAFFIC_BASIS.
export function basisText(basis: string[], words: typeof BASIS_WORDS = BASIS_WORDS): string {
  const noAnswer = basis.includes("Health check (did not answer)");
  const probe = basis.includes("Health check");
  const traffic = basis.some((b) => b.startsWith("Traffic"));
  if (noAnswer && traffic) return words.noAnswerTraffic;
  if (noAnswer) return words.noAnswer;
  if (probe && traffic) return words.probeTraffic;
  if (traffic) return words.traffic;
  if (probe) return words.probe;
  return "";
}

/** api/services/app_health.py traffic_summary(): CloudWatch traffic of the last 24 h (the overview's numbers). */
export interface AppTraffic {
  state: "ok" | "warn" | "alarm" | "unknown" | null;
  reason: string | null;
  has_data: boolean | null;
  requests: number | null;
  errors: number | null;
  error_rate_pct: number | null;
  throttles: number | null;
  p95_ms: number | null;
  alarms_total: number | null;
  alarms_firing: number;
  /** AA-1127 C3: "probe" = no traffic numbers are collected (Partner CRM): only its alarms are known. */
  kind: "apigw" | "lambda" | "probe" | null;
  resources: string[] | null;
  window_hours: number | null;
  as_of: string | null;
}

interface CardHealth {
  /** the app's own check (null: TripPlanner has none) */
  probe?: ({ status: AppStatus; reason: string } & Reasoned) | null;
  traffic?: AppTraffic | null;
  /** the one status of the app (also on the Overview tile) */
  overall?: AppHealthVerdict;
}

export interface CisWorker {
  worker_id: string;
  git_sha: string | null;
  commit_url: string | null;
  task_revision: number | null;
  running_jobs: number | null;
  last_seen_at: string | null;
}

/** GET /admin/job-runner/deploy-gate (AA-993 G5): unsafe only while a rerun wave is open or a deploy-blocking
 * kind runs. `active` / `by_status` are the queued + running jobs a deploy releases and the new revision re-claims. */
export interface DeployGate {
  active: number;
  by_status: Record<string, number>;
  safe_to_deploy: boolean;
  exempt_kinds: string[];
  /** Absent on an API older than AA-993 G5. */
  open_waves?: number;
  blocking_kinds?: string[];
  blocking_running?: Record<string, number>;
  /** Queued rows of a deploy-blocking kind due within 15 min (they also block). */
  blocking_due?: Record<string, number>;
  blocked_by?: string[];
  /** ECS exec scripts running now (null: could not be read, `exec_scripts_error` says so). */
  exec_scripts?: { run_id: string; age_s: number }[] | null;
  exec_scripts_error?: string | null;
}

export interface CisCard extends CardHealth {
  id: "cis";
  label: string;
  repo_url: string;
  status: AppStatus;
  api: { git_sha: string; commit_url: string | null; task_revision: number | null };
  workers: CisWorker[] | null;
  /** true = every live worker runs the API's commit; null = nothing to compare (local / unreadable). */
  parity: boolean | null;
  deploy_gate: DeployGate | null;
  schema: { version: string | null; required: string | null; status: string | null; db: string | null };
  problems: string[];
}

export interface BookingCard extends CardHealth {
  id: "booking";
  label: string;
  repo_url: string;
  health_url: string;
  status: AppStatus;
  error?: string;
  git_sha?: string | null;
  commit_url?: string | null;
  health?: { http_status: number; status: string | null };
  ready?: { http_status: number; status: string | null; db: string | null; schema_version: string | null };
}

export interface TpSpendToday {
  cost_usd: number;
  calls: number;
  by_stage: { stage: string; calls: number; cost_usd: number }[];
  /** The daily cap of TripPlanner's app profile (AI gateway > App profiles, the one source since CIS 414); null = no
   *  cap set there (TripPlanner then uses its Lambda env cap, which CIS cannot read). */
  cap_usd: number | null;
  pct_of_cap: number | null;
  cap_label: string;
  level: "ok" | "warn" | "cap_reached";
  since: string;
  stages: string[];
  /** AA-1015: each online stage against its own daily cap (cap_usd null = no stage cap set on Platform › Settings, only the
   *  combined cap applies). Absent on a payload cached before the field existed. */
  stage_caps?: TpStageCap[];
  /** true when any stage cap is set (settings tripplanner.spend.stage_cap_*_usd, CIS 447; 0 = none) */
  stage_caps_set?: boolean;
  /** TripPlanner's own rule: at near_cap_pct % of the combined cap or of a stage cap */
  near_cap?: boolean;
  near_cap_pct?: number;
  /** AA-1126: TripPlanner's spend rules (tripplanner.spend.environment) and what a reached cap does under them
   *  (lib/spendRules.ts); null / absent = not known. */
  spend_environment?: "dev" | "prod" | null;
  cap_rule?: "alert_only" | "stops_ai" | null;
}

export interface TpStageCap {
  stage: string;
  calls: number;
  cost_usd: number;
  cap_usd: number | null;
  pct_of_cap: number | null;
  near_cap: boolean;
  level: "ok" | "warn" | "cap_reached";
}

export interface TripPlannerCard extends CardHealth {
  id: "tripplanner";
  label: string;
  repo_url: string;
  status: AppStatus;
  note?: string;
  error?: string;
  spend_today?: TpSpendToday | null;
  /** AA-804: TripPlanner stops calling AI when its spend cannot be read (fail closed, root ADR 0009); the card says so
   *  when CIS's read of that spend fails. Absent on a payload cached before the field existed. */
  ai?: { paused: boolean; reason: "spend_unreadable" | null; spend_environment?: "dev" | "prod" | null };
}

/** AA-936 — the partner CRM, probed like Booking (/crm/health, /crm/health/ready). */
export interface CrmCard extends Omit<BookingCard, "id"> {
  id: "crm";
}

/** AA-936 — GET /api/admin/platform/apps/crm/jobs: the CRM's crm.job per kind (crm.ops.v1 /jobs/summary). */
export interface CrmJobKind {
  kind: string;
  queued: number;
  running: number;
  failed_24h: number;
  oldest_queued_age_s: number | null;
}

export interface CrmJobsResp {
  status: "ok" | "unavailable" | "refused" | "error";
  reason?: string | null;
  http_status?: number;
  generated_at?: string;
  kinds: CrmJobKind[];
}

export type AppCard = CisCard | BookingCard | TripPlannerCard | CrmCard;

export interface AppsResp {
  apps: AppCard[];
  generated_at: string;
  _cached: boolean;
}

// ── Audit ─────────────────────────────────────────────────────────────────────────────────────

export interface AuditRow {
  id: string;
  created_at: string | null;
  tenant_id: string | null;
  actor: string | null;
  actor_type: string | null;
  actor_name: string | null;
  actor_email: string | null;
  action: string | null;
  resource_type: string | null;
  resource_id: string | null;
  http_method: string | null;
  route: string | null;
  status: number | null;
  details: unknown;
  chain_seq: number | null;
  row_hash: string | null;
}

export interface AuditListResp {
  rows: AuditRow[];
  next_cursor: string | null;
  limit: number;
}

export interface AuditVerifyResp {
  checked: number;
  ok: boolean;
  first_bad_seq: number | null;
  problem: string | null;
  last_seq: number | null;
  from_seq: number | null;
  pre_chain_rows: number;
  unchained_after_genesis: number;
  unchained_after_genesis_ids: string[];
  chain_boundary: string | null;
  verified_at: string;
  _cached: boolean;
}

/** The filters of the Audit log, all kept in the page's URL ("" = the default). */
export interface AuditFilters {
  /** "" = changes (without the raw request rows), "all" = everything. */
  view: string;
  /** "" = staff and machine rows, "all" = tenant and system rows too. */
  scope: string;
  /** Who, event key, route or object: one server-side search. */
  q: string;
  /** Prefix of the event key (the Area filter). */
  action: string;
  /** YYYY-MM-DD (UTC day, inclusive) or "". */
  since: string;
  /** YYYY-MM-DD (UTC day, inclusive) or "". */
  until: string;
}

export const EMPTY_AUDIT_FILTERS: AuditFilters = { view: "", scope: "", q: "", action: "", since: "", until: "" };
export const AUDIT_SEARCH_MAX = 100; // technical-constant: the API's max_length of q

/** A real calendar day (a hand-edited URL must not break the page), else "". */
function dayOrNone(v: string): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(v)) return "";
  const d = new Date(`${v}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === v ? v : "";
}

/** The day after a YYYY-MM-DD date, as YYYY-MM-DD (UTC; the audit `until` bound is exclusive). */
export function nextDay(day: string): string {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
}

/** Query string for GET /admin/platform/audit. Dates are whole UTC days: since 00:00Z, until the next day's 00:00Z. */
export function auditQuery(f: AuditFilters, cursor: string | null, limit = 100): string {
  const q = new URLSearchParams();
  q.set("view", f.view === "all" ? "all" : "changes");
  q.set("scope", f.scope === "all" ? "all" : "staff");
  q.set("limit", String(limit));
  const search = f.q.trim().slice(0, AUDIT_SEARCH_MAX);
  if (search) q.set("q", search);
  const action = f.action.trim().slice(0, 64); // technical-constant: the API's max_length of action
  if (action) q.set("action", action);
  const since = dayOrNone(f.since);
  const until = dayOrNone(f.until);
  if (since) q.set("since", `${since}T00:00:00Z`);
  if (until) q.set("until", `${nextDay(until)}T00:00:00Z`);
  if (cursor) q.set("cursor", cursor);
  return q.toString();
}

/** details.auth of a staff.request row written for a legacy password session (actor from an unverified header). */
export function isLegacyUnverified(details: unknown): boolean {
  return !!details && typeof details === "object" && (details as Record<string, unknown>).auth === "legacy_unverified";
}

// ── Cost ──────────────────────────────────────────────────────────────────────────────────────

export type CostRowKind = "app" | "llm_app" | "shared_tag" | "other_tag" | "untagged";

export interface CostService {
  service: string;
  amount_usd: number;
  is_bedrock: boolean;
}

export interface AiSource {
  provider: string | null;
  /** internal account key (never shown, AA-998) */
  account: string | null;
  /** what the page shows: the AWS account ID, "Retired account", or null (no AWS account) */
  account_name?: string | null;
  calls: number;
  cost_usd: number;
  billed_in_aws_acc2: boolean;
}

export interface CostRow {
  app: string;
  kind: CostRowKind;
  /** plain label from the backend cost module (the same on every page) */
  label: string;
  hint: string | null;
  aws_usd: number;
  aws_bedrock_usd: number;
  services: CostService[];
  aws_tags: string[];
  ai_usd: number;
  ai_in_aws_acc2_usd: number;
  /** ai_usd − ai_in_aws_acc2_usd: AI not already on the acc2 AWS bill */
  ai_outside_aws_usd: number;
  ai_calls: number;
  ai_by_source: AiSource[];
  total_usd: number;
}

export interface CostRefresh {
  attempted: boolean;
  ok: boolean | null;
  reason?: string;
  stale?: boolean;
  stale_reason?: string;
  skipped?: string;
  error?: string;
  row_count?: number;
  ce_requests?: number;
  est_cost_usd?: number;
}

export interface SatelliteLine {
  /** internal account key (never shown, AA-998) */
  key?: string;
  /** the account ID with its role, or "Retired account" */
  label?: string | null;
  account_id: string | null;
  ce_bedrock_usd: number | null;
  llm_log_estimate_usd: number;
}

export interface CostResp {
  month: string;
  period_start: string;
  period_end_exclusive: string;
  aws: {
    account_id: string;
    has_data: boolean;
    total_usd: number | null;
    covered_from: string | null;
    covered_to: string | null;
    fetched_at: string | null;
    untagged_usd: number;
  };
  apps: CostRow[];
  totals: {
    aws_usd: number | null;
    ai_usd: number;
    ai_in_aws_acc2_usd: number;
    ai_outside_aws_usd: number;
    total_usd: number;
  };
  /** AA-998: one line per AWS account that ran LLM calls (the LLM account, plus the retired fallback account only
   * for a month that still holds its spend: history, `account_id` null), named by `label`. The response also keys
   * each line by its internal account key; the page reads `lines` only. */
  llm_satellites: { lines?: SatelliteLine[]; ce_fetched_at?: string | null };
  /** AA-936: whether the CRM row's LLM spend (crm.ops.v1 /llm/usage, staff token) could be read. */
  crm_llm?: { status: string; reason?: string | null; http_status?: number | null };
  refresh: CostRefresh;
  sources: Record<string, string>;
  /** AA-1127 (C2): how old the newest stored Cost Explorer fetch is (api/services/cost_explorer_daily.py). */
  ce_freshness?: CeFreshness;
}

/** AA-1127 (C2): the `ce_freshness` block of the Spend page's two cost reads (GET /admin/platform/cost and
 * /admin/cost-ops/forecast): the older of the two newest Cost Explorer fetches, its age, the stale window (setting
 * cis.spend.ce_stale_after_hours) and the daily check. `stale: null` = the read failed (no badge). */
export interface CeFreshness {
  stale: boolean | null;
  age_hours?: number | null;
  stale_after_hours?: number | null;
  oldest_newest_at?: string | null;
  service_fetched_at?: string | null;
  app_fetched_at?: string | null;
  error?: string;
  daily_refresh?: { enabled: boolean; hour_utc: number };
}

export interface CeCheckResp {
  row_count: number;
  app_tag_row_count: number | null;
  errors: Record<string, string>;
  period_start: string;
  period_end_exclusive: string;
}

/** The current UTC month as YYYY-MM (the backend's month_window works in UTC days). */
export function currentUtcMonth(now: Date = new Date()): string {
  return now.toISOString().slice(0, 7);
}

/** The last day included in [start, endExclusive), as YYYY-MM-DD (the CE check takes an inclusive `end`). */
export function lastIncludedDay(endExclusive: string): string {
  const d = new Date(`${endExclusive}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - 1);
  return d.toISOString().slice(0, 10);
}

// ── Formatters ────────────────────────────────────────────────────────────────────────────────

export function shortSha(sha: string | null | undefined): string {
  if (!sha) return "—";
  if (sha === "unknown") return "unknown";
  return sha.slice(0, 7);
}

