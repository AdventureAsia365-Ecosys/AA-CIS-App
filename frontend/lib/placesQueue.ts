// lib/placesQueue.ts — AA-1314: AA Catalogue › Places opens on a counted work queue, the findings that block the map.
// The queue scope is one chip: what blocks the map, one of its reasons, a place with no point, a pin to check, or every finding. The counts come from the
// summary of GET /admin/places/validity (services/places/validity.py summarize), never from the loaded page. Pure, so
// node --test checks it (lib/placesQueue.test.mjs).

export type CheckCounts = { items: number; tours: number; reasons: Record<string, number> };
export type Gate = { reasons: string[]; items: number; tours: number; pass: boolean };
export type Bucket = { tours: number; tours_flagged: number; checks: Record<string, CheckCounts>; gate?: Gate };
export type Summary = { catalog: Bucket; by_country: Record<string, Bucket> };

/** What the queue lists: everything that blocks the map, every finding, or the findings of one reason. */
export type Scope = "gate" | "all" | `reason:${string}`;

export interface QueueFilters { scope: Scope; country: string; check: string; reason: string; q: string; page: number; pageSize: number }

export const reasonScope = (reason: string): Scope => `reason:${reason}`;

/** The reason the filters ask for: the chip's, or (every finding) the Reason select's. "" = any. */
export function reasonOf(f: Pick<QueueFilters, "scope" | "reason">): string {
  return f.scope === "all" ? f.reason : f.scope === "gate" ? "" : f.scope.slice("reason:".length);
}

/** The report's URL. Check and Reason selects count only under "all findings", where the page shows them. */
export function validityUrl(f: QueueFilters): string {
  const p = new URLSearchParams({ page: String(f.page), page_size: String(f.pageSize) });
  if (f.country) p.set("country", f.country);
  if (f.scope === "all" && f.check) p.set("check", f.check);
  if (f.scope === "gate") p.set("gate", "true");
  const reason = reasonOf(f);
  if (reason) p.set("reason", reason);
  if (f.q.trim()) p.set("q", f.q.trim());
  return `/api/admin/places/validity?${p}`;
}

/** The counts the page shows: the picked country's, else the whole catalogue's. */
export function bucketOf(summary: Summary, country: string): Bucket {
  return (country && summary.by_country[country]) || summary.catalog;
}

/** The empty list means "nothing blocks the map" only when the chip is about what blocks it. */
export function blocksMap(scope: Scope, b: Bucket): boolean {
  return scope === "gate" || (b.gate?.reasons ?? []).some((r) => reasonScope(r) === scope);
}

const sum = (ns: number[]) => ns.reduce((a, b) => a + b, 0);

/** The checks of the places with no point and of the pins a person reads: they block nothing, each reason has a chip. */
const OWN_CHIPS = ["not_located", "pin_to_check"];

/** The chips above the queue, in order, each with its count. */
export function queueChips(b: Bucket): { scope: Scope; count: number }[] {
  const checks = Object.values(b.checks);
  const ofReason = (r: string) => sum(checks.map((c) => c.reasons[r] ?? 0));
  return [
    { scope: "gate", count: b.gate?.items ?? 0 },
    ...(b.gate?.reasons ?? []).map((r) => ({ scope: reasonScope(r), count: ofReason(r) })),
    ...OWN_CHIPS.flatMap((check) => Object.entries(b.checks[check]?.reasons ?? {}))
      .map(([r, count]) => ({ scope: reasonScope(r), count })),
    { scope: "all", count: sum(checks.map((c) => c.items)) },
  ];
}

/** The countries of the Country select: the coverage list, else (coverage not read) those of the report. */
export function countryOptions(covered: readonly string[], summary: Summary | undefined, picked: string): string[] {
  const names = covered.length ? covered : Object.keys(summary?.by_country ?? {});
  return [...new Set(picked ? [...names, picked] : names)].sort();
}
