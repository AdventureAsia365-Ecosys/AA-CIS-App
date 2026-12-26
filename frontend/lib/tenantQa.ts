// lib/tenantQa.ts — AA-1309: the plain rules of the Tenant content QA pages (no React), tested by tenantQa.test.mjs.
//
// Every page keeps its filters in the URL under the same keys (tenant, channel, from, to, q, …), so a link opens the
// list a colleague sees. This file turns those keys into the API's parameters, knows the saved views of the pieces list
// and folds the gate statistics into the "group by gate" table.

export const CHANNELS = ["blog", "linkedin", "facebook", "instagram", "tiktok", "email", "landing_page", "ads"] as const;
export const QA_PAGE_SIZE = 50;

type Get = (key: string) => string;

/** URL key → API parameter of the filters every Tenant content QA read shares. */
const SHARED: Record<string, string> = { tenant: "tenant_id", channel: "channel", from: "date_from", to: "date_to" };

/** The API query of the URL keys in `map` that have a value (empty = no filter). */
export function apiQuery(get: Get, map: Record<string, string>): URLSearchParams {
  const p = new URLSearchParams();
  for (const [key, param] of Object.entries(map)) {
    const value = get(key);
    if (value) p.set(param, value);
  }
  return p;
}

/** The page index (0-based) of the `page` key, which counts from 1. */
export function pageIndexOf(get: Get): number {
  return Math.max(0, (Number(get("page")) || 1) - 1);
}

export function pagedQuery(get: Get, map: Record<string, string>): URLSearchParams {
  const p = apiQuery(get, map);
  p.set("limit", String(QA_PAGE_SIZE));
  p.set("offset", String(pageIndexOf(get) * QA_PAGE_SIZE));
  return p;
}

const PIECE_KEYS: Record<string, string> = {
  ...SHARED, status: "status", gate: "gate", q: "q", label: "label", published: "published",
};

export function piecesQuery(get: Get): URLSearchParams {
  const p = pagedQuery(get, PIECE_KEYS);
  p.set("sort", get("sort") || "created_at");
  p.set("sort_dir", get("dir") === "asc" ? "asc" : "desc");
  return p;
}

export function statsQuery(get: Get): URLSearchParams {
  return apiQuery(get, { tenant: "tenant_id", from: "date_from", to: "date_to" });
}

/** The review log's one filter bar, for each of its reads: a tour rewrite has no channel. */
export function reviewLogQueries(get: Get): { escalations: string; statistics: string } {
  const escalations = apiQuery(get, { tenant: "tenant_id", from: "date_from", to: "date_to" });
  escalations.set("limit", "200");
  return { escalations: escalations.toString(), statistics: apiQuery(get, SHARED).toString() };
}

// ── saved views ─────────────────────────────────────────────────────────────────────────────────────────────────────

/** The filters a saved view sets; the others (tenant, channel, dates, search, gate) stay as they are. */
export type ViewFilters = { status: string; published: string; label: string };
export type SavedView = "all" | "held" | "failed" | "unlabelled" | "waiting" | "live";

export const SAVED_VIEWS: { key: SavedView; filters: ViewFilters; needsLabels?: boolean }[] = [
  { key: "all", filters: { status: "", published: "", label: "" } },
  { key: "held", filters: { status: "held", published: "", label: "" } },
  { key: "failed", filters: { status: "failed", published: "", label: "" } },
  { key: "unlabelled", filters: { status: "", published: "", label: "unlabelled" }, needsLabels: true },
  { key: "waiting", filters: { status: "approved", published: "no", label: "" } },
  { key: "live", filters: { status: "", published: "yes", label: "" } },
];

/** The saved view the filters are on, or null for a combination of the reader's own. */
export function savedViewOf(get: Get): SavedView | null {
  const on = SAVED_VIEWS.find((v) => Object.entries(v.filters).every(([k, value]) => get(k) === value));
  return on?.key ?? null;
}

// ── grouped by gate ─────────────────────────────────────────────────────────────────────────────────────────────────

export interface GateCount { gate: string; channel: string; runs: number; failed: number; blocking_failed: number }
export interface GateGroup {
  gate: string; runs: number; failed: number; blocking_failed: number; channels: Record<string, GateCount>;
}

function channelOrder(channel: string): number {
  const i = (CHANNELS as readonly string[]).indexOf(channel);
  return i < 0 ? CHANNELS.length : i;
}

/** One row per gate with a cell per channel, the gate with the most failures first. */
export function groupByGate(rows: readonly GateCount[]): { groups: GateGroup[]; channels: string[] } {
  const groups = new Map<string, GateGroup>();
  const channels = new Set<string>();
  for (const r of rows) {
    const g = groups.get(r.gate) ?? { gate: r.gate, runs: 0, failed: 0, blocking_failed: 0, channels: {} };
    g.runs += r.runs;
    g.failed += r.failed;
    g.blocking_failed += r.blocking_failed;
    g.channels[r.channel] = r;
    groups.set(r.gate, g);
    channels.add(r.channel);
  }
  return {
    groups: [...groups.values()].sort((a, b) => b.failed - a.failed || a.gate.localeCompare(b.gate)),
    channels: [...channels].sort((a, b) => channelOrder(a) - channelOrder(b) || a.localeCompare(b)),
  };
}

export function failRate(c: { runs: number; failed: number } | undefined): number {
  return c?.runs ? c.failed / c.runs : 0;
}

/** The first day of a window of `days` days, so a number of the statistics opens the pieces it counted. */
export function windowStart(days: number, now: Date): string {
  return new Date(now.getTime() - days * 86_400_000).toISOString().slice(0, 10);
}

// ── escalations ─────────────────────────────────────────────────────────────────────────────────────────────────────

/** Where a person acts on an escalation: the tour rewrite's drawer, which lists the sentences to correct. */
export function escalationHref(versionId: string): string {
  return `/admin/tenant-qa/quality?tab=versions&version=${encodeURIComponent(versionId)}`;
}

/** The same check found several times reads once, with its count. */
export function countChecks(items: readonly { check_id: string }[]): [string, number][] {
  const counts = new Map<string, number>();
  for (const { check_id } of items) counts.set(check_id, (counts.get(check_id) ?? 0) + 1);
  return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

// ── slate ───────────────────────────────────────────────────────────────────────────────────────────────────────────

export const SLATE_STATES = ["proposed", "picked", "used", "cut"] as const;
/** What a visit starts on: the proposals the tenant acted on. `state=all` shows every state. */
export const SLATE_DEFAULT_STATE = "picked,used";

export function slateQuery(get: Get): URLSearchParams {
  const p = pagedQuery(get, {
    tenant: "tenant_id", channel: "channel", kind: "kind", q: "q", seed: "seed_fit", sort: "sort", dir: "sort_dir",
  });
  const state = get("state") || SLATE_DEFAULT_STATE;
  if (state !== "all") p.set("state", state);
  return p;
}
