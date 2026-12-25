// app/admin/tenants/_components/tenant360.ts
// AA-766 — shared types, formatters and validation for the Tenant 360 tabs (Settings, Cost,
// Quality, Markets). All data comes from admin-only routes (/admin/tenants/{id}/...): cost, gate
// verdicts and research coverage are never part of a tenant API response (AA-613).
// AA-994: the validation and limit texts are T360_WORDS (English); a component passes the UI language's words
// (tenant360.messages.ts T360_WORDS_MESSAGES) as the last argument.

/** The words the helpers below return (English; Vietnamese in tenant360.messages.ts). */
export const T360_WORDS = {
  marketsRequired: "At least one market is required.",
  marketsCodes: (bad: string) => `Use 2-letter country codes: ${bad}`,
  channelsRequired: "Pick at least one channel.",
  ppwRange: "Posts/week must be an integer from 1 to 14.",
  rpmRange: (max: number) => `Rate limit must be an integer from 1 to ${max}.`,
  dplRange: (max: number) => `Daily publish limit must be an integer from 1 to ${max}, or empty for the default.`,
  perDayDefault: (n: number) => `${n}/day (default)`,
  perDay: (n: number) => `${n}/day`,
  platformDefault: "the platform default",
};
export type T360Words = { [K in keyof typeof T360_WORDS]: (typeof T360_WORDS)[K] };

export const pct = (ratio: number | null | undefined, digits = 0) =>
  ratio == null ? "—" : `${(ratio * 100).toFixed(digits)}%`;

// ── Settings ──────────────────────────────────────────────────────────────────

/** Mirrors api/routers/admin.py _VALID_CHANNELS (services/acp_planning/models.py Channel). */
export const PLANNING_CHANNELS = [
  "blog", "facebook", "instagram", "tiktok", "linkedin", "email", "landing_page", "ads",
] as const;

/** Markets the SEO research pipeline supports today (seed_builder.DFS_LOCATION_MAP keys). */
export const SEO_SUPPORTED_MARKETS = ["US", "UK", "AU", "DE", "FR", "NL"];

/** Mirrors api/routers/admin.py RATE_LIMIT_RPM_MAX (a typo guard, not a commercial limit). */
export const RATE_LIMIT_RPM_MAX = 10000;   // technical-constant: typo guard, the limit is per plan

export interface TenantConfig {
  tenant_id: string;
  markets: string[];
  channels: string[];
  posts_per_week: number;
}

/** "us, de ,UK" -> ["US", "DE", "UK"] (trimmed, upper-cased, de-duplicated, order kept). */
export function parseMarkets(input: string): string[] {
  const out: string[] = [];
  for (const raw of input.split(/[,\s]+/)) {
    const m = raw.trim().toUpperCase();
    if (m && !out.includes(m)) out.push(m);
  }
  return out;
}

/** Field errors for the planning-config form; an empty object means valid. */
export function validateConfig(
  markets: string[], channels: string[], postsPerWeek: string, w: T360Words = T360_WORDS,
): Record<string, string> {
  const errors: Record<string, string> = {};
  if (markets.length === 0) errors.markets = w.marketsRequired;
  else {
    const bad = markets.filter(m => !/^[A-Z]{2}$/.test(m));
    if (bad.length) errors.markets = w.marketsCodes(bad.join(", "));
  }
  if (channels.length === 0) errors.channels = w.channelsRequired;
  const n = Number(postsPerWeek);
  if (!Number.isInteger(n) || n < 1 || n > 14) errors.posts_per_week = w.ppwRange;
  return errors;
}

export function validateRpm(rpm: string, w: T360Words = T360_WORDS): string | null {
  const n = Number(rpm);
  if (!Number.isInteger(n) || n < 1 || n > RATE_LIMIT_RPM_MAX) return w.rpmRange(RATE_LIMIT_RPM_MAX);
  return null;
}

/** S280 (AA-1096): the platform default in force, as the API reports it (the setting
 *  cis.publish.daily_limit_default, editable on Platform › Settings): `daily_publish_limit_default`, else the limit in
 *  force when the tenant has no override; null when the API reports neither (an older API). Never a number copied
 *  into the UI (it used to be a constant 20). */
export function dailyPublishDefault(row: {
  daily_publish_limit?: number | null; daily_publish_limit_effective?: number; daily_publish_limit_default?: number;
}): number | null {
  if (typeof row.daily_publish_limit_default === "number") return row.daily_publish_limit_default;
  if (row.daily_publish_limit === null && typeof row.daily_publish_limit_effective === "number") {
    return row.daily_publish_limit_effective;
  }
  return null;
}
/** AA-819 — a typo guard for the override, not a commercial limit. */
export const DAILY_PUBLISH_LIMIT_MAX = 1000;   // technical-constant: typo guard, the limit is per plan

/** "" means "no override" (send null → the code default applies). */
export function validateDailyPublishLimit(value: string, w: T360Words = T360_WORDS): string | null {
  if (value.trim() === "") return null;
  const n = Number(value);
  if (!Number.isInteger(n) || n < 1 || n > DAILY_PUBLISH_LIMIT_MAX) {
    return w.dplRange(DAILY_PUBLISH_LIMIT_MAX);
  }
  return null;
}

/** Form text -> PATCH value: "" -> null (clear the override), "15" -> 15. Call only when valid. */
export function parseDailyPublishLimit(value: string): number | null {
  return value.trim() === "" ? null : Number(value);
}

/** "N/day (default)" when there is no override (null; N = the default in force, "the platform default" when the API
 *  did not report it), "5/day" when there is, and "—" when the
 *  server does not report the field at all (undefined: the AA-819 backend is not deployed yet, so
 *  no limit is enforced and claiming "20/day" would be false). */
export function fmtDailyPublishLimit(limit: number | null | undefined, w: T360Words = T360_WORDS,
  defaultLimit: number | null = null): string {
  if (limit === undefined) return "—";
  if (limit !== null) return w.perDay(limit);
  return defaultLimit == null ? w.platformDefault : w.perDayDefault(defaultLimit);
}

/** The default as the hint and placeholder print it: "12/day", or "the platform default" when unknown. */
export function dailyPublishDefaultText(defaultLimit: number | null, w: T360Words = T360_WORDS): string {
  return defaultLimit == null ? w.platformDefault : w.perDay(defaultLimit);
}

// ── Cost ──────────────────────────────────────────────────────────────────────

export interface TenantCost {
  tenant_id: string;
  billing_month: string | null;
  total_cost_usd: number;
  by_stage: { stage: string; calls: number; cost_usd: number }[];
  by_channel: { channel: string; kind: string; pieces: number; cost_usd: number; cost_per_piece_usd: number | null }[];
  by_kind: { kind: string; pieces: number; cost_usd: number; cost_per_piece_usd: number | null }[];
  unattributed_to_piece_usd: number;
  per_tour: { t2_cost_usd: number; tours_rewritten: number; cost_per_tour_usd: number | null };
  margin: {
    plan_attached: boolean; plan_price_usd: number | null; overage_usd: number | null;
    revenue_usd: number | null; llm_cost_usd: number; margin_usd: number | null;
    margin_pct: number | null; revenue_basis: string;
  };
  definition: string;
}

// ── Quality ───────────────────────────────────────────────────────────────────

export interface TenantQuality {
  tenant_id: string;
  window_days: number;
  pieces: { by_status: Record<string, number>; total: number; shipped: number; held_rate: number | null };
  gates: {
    gate: string; evaluated: number; passed: number; failed_blocking: number;
    failed_warn: number; held_pieces: number; pass_rate: number | null;
  }[];
  held_reasons: { held_reason: string; count: number }[];
  edits: {
    ai_versions: number; tenant_edits: number; tours_generated: number; tours_edited: number;
    edit_rate: number | null; edits_per_version: number | null;
  };
}

// ── Markets ───────────────────────────────────────────────────────────────────

export interface TenantMarkets {
  tenant_id: string;
  fresh_days: number;
  seo: {
    declared: string[]; countries: string[]; markets: string[]; unsupported: string[];
    defaulted_to_us: boolean; configured: boolean;
  };
  planning_markets: string[] | null;
  coverage: {
    market: string; places_in_scope: number; researched: number; fresh: number;
    fresh_pct: number | null; last_researched: string | null;
  }[];
  unmapped_requests: { country_code: string; first_seen_at: string | null; requested_at: string | null; resolved_at: string | null }[];
}

// ── API quota ─────────────────────────────────────────────────────────────────

/** The shares of its monthly API calls, in percent, above which a partner's quota is amber and red (AA-1255: Platform
 *  settings, sent with the usage; absent from an older API: no colour). */
export interface QuotaLevels { warn_pct: number; red_pct: number }

export function quotaTone(usedPct: number, levels: QuotaLevels | undefined): "ok" | "warning" | "danger" {
  if (!levels || usedPct <= levels.warn_pct) return "ok";
  return usedPct > levels.red_pct ? "danger" : "warning";
}
