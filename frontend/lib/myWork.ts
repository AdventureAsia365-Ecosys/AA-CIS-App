// frontend/lib/myWork.ts
// AA-1156 — My work: one tile per queue of every staff role (AA-1190). AA-1254: the page is now Today (/admin/today,
// /admin/my-work redirects there, lib/openItems.ts turns the tiles into the kit NeedsYouNow rows); the summary below is
// its one source (open_items.v1 fields: band, severity, due time, link and, with ?items, the oldest items). The backend
// (GET /admin/my-work/summary, api/routers/admin_my_work.py) answers the tiles the caller may act on, each with its
// count, the oldest item's time, its band (group), whether it counts toward the total and the target page's filter;
// this file keeps the page path of each tile, builds the link (path + that filter), groups the tiles into bands and
// splits the tiles with work from the empty ones (collapsed into one line). tests/unit/test_aa1156_my_work.py keeps the keys and
// capabilities below equal to the backend's TILES; lib/myWork.test.mjs checks every role that sees a tile may open
// its target page (lib/rbac.ts PAGE_RULES).
//
// Dependency-free, type-level TS only (node --test --experimental-strip-types runs lib/myWork.test.mjs on it).

import type { Capability } from "./rbac";

export type MyWorkKey =
  | "settings_to_approve" | "compliance_exceptions_to_approve" | "erasure_to_approve"
  | "review_assigned_to_me" | "review_waiting" | "content_to_publish" | "supply_drafts" | "supply_no_description"
  | "aa_content_drafts" | "compliance_holds" | "ops_open_problems" | "review_held_by_policy" | "sent_for_approval"
  | "place_cards_to_review" | "tours_without_cover" | "s1_decided_for_you";

/** AA-1190: the bands of the page, in display order (the backend sends each tile's band). */
export type MyWorkGroup = "approve" | "work" | "platform" | "watch";
export const MY_WORK_GROUPS: readonly MyWorkGroup[] = ["approve", "work", "platform", "watch"];

export interface MyWorkTileDef {
  key: MyWorkKey;
  /** The capability that shows the tile (the backend filters the same way). */
  capability: Capability;
  /** The target page; the backend's `filter` becomes its query string. */
  path: string;
}

/** AA-1406: the list of tour content waiting for an approver (both Today tiles; `?mine=1` = what the caller sent). */
export const TO_PUBLISH_API = "/api/admin/my-work/content-to-publish";

/** AA-1406 / AA-1407 PR 3: what a row of that list is (the backend's `kind`). */
export type ToPublishKind = "wording" | "facts" | "supply" | "aa_content";
export const TO_PUBLISH_KINDS: readonly ToPublishKind[] = ["wording", "facts", "supply", "aa_content"];

/** One row of GET /admin/my-work/content-to-publish (api/routers/admin_my_work.py ToPublishItem). A hotel or service
 *  copy draft and an AA content draft belong to no tour: their `tour_id` is null and `href` opens their own page. */
export interface ToPublishItem {
  id: string;
  kind: ToPublishKind | string;
  tour_id: string | null;
  label: string;
  type: string;
  href: string;
  entered_at: string | null;
  mine: boolean;
}

export interface ToPublishAnswer { mine: boolean; count: number; items: ToPublishItem[] }

/** The page a row opens: the backend's link when it stays inside the admin app, else the kind's own page (a tour's
 *  Master Content view when the row has a tour), else Today. */
export function toPublishHref(item: Pick<ToPublishItem, "kind" | "tour_id" | "href">): string {
  const own = item.kind === "supply" ? "/admin/supply-content"
    : item.kind === "aa_content" ? "/admin/aa-content?status=draft"
      : item.tour_id ? `/admin/master-content?tour=${encodeURIComponent(item.tour_id)}` : "/admin/today";
  return adminHref(item.href, own);
}

/** A known kind, or null (the page then shows the backend's own `type` text). */
export function toPublishKind(kind: string): ToPublishKind | null {
  return (TO_PUBLISH_KINDS as readonly string[]).includes(kind) ? (kind as ToPublishKind) : null;
}

/** Display order = the backend's TILES order. */
export const MY_WORK_TILES: readonly MyWorkTileDef[] = [
  { key: "settings_to_approve", capability: "settings.approve", path: "/admin/platform/settings" },
  { key: "compliance_exceptions_to_approve", capability: "compliance.write", path: "/admin/platform/compliance" },
  { key: "erasure_to_approve", capability: "tenant.write", path: "/admin/tenants/data-erasure" },
  // AA-1368: the caller's own assigned Review Queue rows (not counted: they are in the two Review Queue tiles too)
  { key: "review_assigned_to_me", capability: "review.act", path: "/admin/review" },
  { key: "review_waiting", capability: "review.act", path: "/admin/review" },
  // AA-1406 / AA-1407 PR 3: content a writer sent for approval (tour wording and facts, supply copy, AA content), for
  // whoever may publish it (never their own)
  { key: "content_to_publish", capability: "content.publish", path: "/admin/today/to-publish" },
  { key: "supply_drafts", capability: "content.write", path: "/admin/supply-content" },
  { key: "supply_no_description", capability: "content.write", path: "/admin/supply-content" },
  { key: "aa_content_drafts", capability: "content.write", path: "/admin/aa-content" },
  { key: "compliance_holds", capability: "quality.write", path: "/admin/tenant-qa/compliance" },
  { key: "ops_open_problems", capability: "ops.write", path: "/admin/overview" },
  { key: "review_held_by_policy", capability: "review.act", path: "/admin/review" },
  // AA-1406: what the writer sent for approval (shown only to a role that may not publish tour content)
  { key: "sent_for_approval", capability: "content.write", path: "/admin/today/to-publish" },
  { key: "place_cards_to_review", capability: "quality.write", path: "/admin/places/cards" },
  // AA-1345: live tours without a cover photo (Photos › Overview "Tours with photos" counts the same set)
  { key: "tours_without_cover", capability: "photos.write", path: "/admin/photos" },
  // AA-1410: held S1 runs the shadow switch would have published (approvers; batch approve on the Review Queue)
  { key: "s1_decided_for_you", capability: "review.act", path: "/admin/review" },
];

/** One tile of GET /api/admin/my-work/summary. */
export interface MyWorkTile {
  key: string;
  capability: string;
  /** AA-1190: the band (approve, work, platform, watch); a build that does not know it draws the tile in "work". */
  group?: string;
  /** AA-1190: false for backlog and policy decisions (shown, never added to the total). */
  counts_toward_total?: boolean;
  filter: Record<string, string>;
  /** false: its table is not there yet (a migration not applied); count and oldest_at are null. */
  available: boolean;
  count: number | null;
  oldest_at: string | null;
  /** AA-1345: the base a share tile's count is part of (tours_without_cover: every live tour); absent on a queue tile. */
  total?: number | null;
  /** AA-1254 open_items.v1: late, due_today, decide, do or watch (api/services/open_items.py). */
  band?: string;
  severity?: string;
  /** The oldest item's due time (its entry plus the queue's allowed hours); null without one. */
  due_at?: string | null;
  sla_hours?: number | null;
  /** The target page with the filter (the backend's own link; tileHref builds the same). */
  href?: string;
  /** With ?items: parts of `count` (null: the queue has no due time). */
  late?: number | null;
  due_today?: number | null;
  /** With ?items: the oldest items by name (at most the number asked). */
  items?: OpenItem[] | null;
}

/** AA-1254: one named item of a queue (CIS only). */
export interface OpenItem {
  id: string;
  label: string;
  type: string;
  href: string;
  entered_at?: string | null;
  age_s?: number | null;
  due_at?: string | null;
  band: string;
}

export interface DeployHold {
  /** hold | clear | unknown (the gate could not be read: never shown as clear). */
  state: string;
  reasons: string[];
  open_waves?: number | null;
  active_jobs?: number | null;
}

export interface MyWorkSummary {
  role: string | null;
  tiles: MyWorkTile[];
  generated_at: string;
  contract?: string;
  /** AA-1254: display marks of the viewer (the business owner does not see the Engineering rows). */
  viewer?: { is_business_owner: boolean } | null;
  deploy_hold?: DeployHold | null;
  alerts?: { count: number; oldest_at?: string | null; href: string } | null;
  /** AA-1409: Today's "Closed automatically yesterday: N" (administrators who are not the business owner; null for
   *  everyone else and while the close is off with nothing closed). */
  closed_automatically?: { count: number; href: string } | null;
  /** AA-1404: Today's "Tours to reword (animal interaction): N", the caller's own pending elephant-riding policy rows
   *  (null when there are none). */
  policy_reword?: { count: number; late?: number; due_today?: number; href: string } | null;
  /** AA-1428: the failing checks of the newest tour sync check, and since when no check has proved anything when that is
   *  too long ago (administrators who are not the business owner; null when there is neither). */
  tour_sync?: { count: number; oldest_at?: string | null; unproven_since?: string | null; href: string } | null;
}

/** AA-1404: the rewording line Today shows above its list, or null (no line). `late` is left out for the business
 *  owner (no late count for these rows). A link must stay inside the admin app. */
export function policyRewordLine(
  summary: MyWorkSummary | null | undefined,
): { count: number; late: number; href: string } | null {
  const r = summary?.policy_reword;
  if (!r || typeof r.count !== "number" || r.count <= 0) return null;
  const late = summary?.viewer?.is_business_owner ? 0 : Math.max(0, Number(r.late) || 0);
  return { count: r.count, late, href: adminHref(r.href, "/admin/review?policy=elephant_riding&assignee=me") };
}

/** A link the backend sent, kept only when it stays inside the admin app; `fallback` otherwise. */
function adminHref(href: unknown, fallback: string): string {
  return typeof href === "string" && href.startsWith("/admin/") ? href : fallback;
}

/** AA-1409: the count line Today shows under its list, or null (no line). A link must stay inside the admin app. */
export function closedAutomaticallyLine(
  summary: MyWorkSummary | null | undefined,
): { count: number; href: string } | null {
  const c = summary?.closed_automatically;
  if (!c || typeof c.count !== "number" || c.count < 0) return null;
  return { count: c.count, href: typeof c.href === "string" && c.href.startsWith("/admin/") ? c.href : "/admin/review" };
}

export const MY_WORK_API = "/api/admin/my-work/summary";
/** AA-1254: the items each Today queue lists (the open_items.v1 bound is 5). */
export const TODAY_ITEMS = 5;
export const TODAY_API = `${MY_WORK_API}?items=${TODAY_ITEMS}`;

/** The tile definition of a key the backend sent; undefined for a key this build does not know (not drawn). */
export function tileDef(key: string): MyWorkTileDef | undefined {
  return MY_WORK_TILES.find((t) => t.key === key);
}

/** The link of a tile: its page with the backend's filter as the query string (keys sorted, so it is stable). */
export function tileHref(def: Pick<MyWorkTileDef, "path">, filter: Record<string, string> | null | undefined): string {
  const q = new URLSearchParams();
  for (const k of Object.keys(filter ?? {}).sort()) q.set(k, String(filter![k]));
  const qs = q.toString();
  return qs ? `${def.path}?${qs}` : def.path;
}

/** The tiles the page draws: known keys only, in the backend's order. */
export function knownTiles(summary: MyWorkSummary | null | undefined): { tile: MyWorkTile; def: MyWorkTileDef }[] {
  const out: { tile: MyWorkTile; def: MyWorkTileDef }[] = [];
  for (const tile of summary?.tiles ?? []) {
    const def = tileDef(tile.key);
    if (def) out.push({ tile, def });
  }
  return out;
}

/** Total of the counted tiles (unavailable tiles and the tiles that do not count toward the total count 0). */
export function totalWaiting(tiles: readonly Pick<MyWorkTile, "count" | "counts_toward_total">[]): number {
  return tiles.reduce((n, t) => n + (t.counts_toward_total === false ? 0 : (t.count ?? 0)), 0);
}

/** The band of a tile (an unknown or missing band reads as "work"). */
export function groupOf(tile: Pick<MyWorkTile, "group">): MyWorkGroup {
  return (MY_WORK_GROUPS as readonly string[]).includes(tile.group ?? "") ? (tile.group as MyWorkGroup) : "work";
}

/** A tile with something to show: an available count above zero, or not available (it says so). */
export function hasWork(tile: Pick<MyWorkTile, "available" | "count">): boolean {
  return !tile.available || (tile.count ?? 0) > 0;
}

export interface MyWorkBand<T> { group: MyWorkGroup; tiles: T[] }

/** AA-1190: the bands of the page with the tiles that have work, in band order (a band with none is left out), and
 *  the empty tiles of every band, collapsed into one line at the end ("Nothing waiting in N queues"). */
export function splitBands<T extends { tile: Pick<MyWorkTile, "group" | "available" | "count"> }>(
  rows: readonly T[],
): { bands: MyWorkBand<T>[]; empty: T[] } {
  const bands: MyWorkBand<T>[] = [];
  for (const group of MY_WORK_GROUPS) {
    const tiles = rows.filter((r) => groupOf(r.tile) === group && hasWork(r.tile));
    if (tiles.length) bands.push({ group, tiles });
  }
  return { bands, empty: rows.filter((r) => !hasWork(r.tile)) };
}
