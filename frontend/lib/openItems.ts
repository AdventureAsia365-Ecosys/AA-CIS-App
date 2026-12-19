// frontend/lib/openItems.ts
// AA-1254 (root ADR 0025 "Today inbox", decision 2) — the CIS Today page (/admin/today) turns its one source, the My
// work summary with ?items (open_items.v1: api/routers/admin_my_work.py + api/services/open_items.py), into the rows
// of the kit NeedsYouNow. Pure, tested in lib/openItems.test.mjs.
//
// Rules:
// - The owning app counts: a row shows the count the backend sent, never a recount.
// - A queue whose whole count fits in the items the backend listed shows as its named items (one row each, one link);
//   a larger queue shows as ONE queue row (its count, its oldest item's due time, the list page with the same filter),
//   so the total never counts a queue twice ("a large backlog is one folded row").
// - Bands come from the backend (late, due_today, decide, do, watch); a band this build does not know falls back to
//   the tile's group (approve -> decide, work and platform -> do, watch -> watch).
// - The business owner (viewer.is_business_owner) does not see the Engineering rows (platform problems) or the deploy
//   chip: a display filter only, the backend already leaves the platform tile out for her.
// - The bell's unread alerts are one Keep an eye on row (shown, never in the total).
// - One platform number (journey T1 "one number on every surface"): for a caller who may read the Ecosystem status
//   page, the platform rows come from that page's own answer (GET /admin/overview/status, the default 24 h range, the
//   same query and cache key the page uses), so Today's platform count IS the page's "N things need you" headline
//   (drill items left out, as the page does by default). The backend's narrower `ops_open_problems` tile (alarms,
//   services down, failed rollouts only) is then left off Today, so no second platform number is shown.

import type { NeedsBand, NeedsRow } from "../app/_kit/core/needsYouNow.ts";
import { knownTiles, tileHref, type MyWorkSummary, type MyWorkTile, type OpenItem } from "./myWork.ts";
import { verdictWithoutDrills, type Verdict } from "./opsStatus.ts";

const KNOWN_BANDS: readonly string[] = ["late", "due_today", "decide", "do", "watch"];
const GROUP_BAND: Record<string, NeedsBand> = { approve: "decide", work: "do", platform: "do", watch: "watch" };

/** The groups shown under Engineering (hidden for the business owner). */
export const ENGINEERING_GROUPS: readonly string[] = ["platform"];

export interface TodayText {
  /** The queue's name for a key ("Review Queue: ready to review"). */
  queueLabel: (key: string) => string;
  /** The row action's label ("Open"). */
  open: string;
  /** The name of the unread alerts row. */
  alerts: string;
  /** AA-1428: the name of the tour sync row while checks fail, and while nothing has been proved for too long. */
  tourSync: string;
  tourSyncUnproven: string;
}

/** The band of a tile (or of an item of that tile). */
export function bandFor(band: string | undefined | null, group: string | undefined | null): NeedsBand {
  if (band && KNOWN_BANDS.includes(band)) return band as NeedsBand;
  return GROUP_BAND[group ?? ""] ?? "do";
}

/** Engineering rows are hidden for the business owner. */
export function hidesEngineering(summary: Pick<MyWorkSummary, "viewer"> | null | undefined): boolean {
  return summary?.viewer?.is_business_owner === true;
}

/** True when the queue shows as its named items: every item waiting was listed. */
export function showsItems(tile: MyWorkTile): boolean {
  const items = tile.items ?? [];
  return tile.available && items.length > 0 && tile.count !== null && tile.count <= items.length;
}

/** AA-1406 F3: a watch row ("Keep an eye on") shows no due date: it is not the viewer's to act on (an older API may
 *  still send one). */
export function rowDue(band: NeedsBand, due: string | null | undefined): string | null {
  return band === "watch" ? null : (due ?? null);
}

function itemRow(tile: MyWorkTile, item: OpenItem, text: TodayText): NeedsRow {
  const band = bandFor(item.band, tile.group);
  return {
    kind: "item", id: `${tile.key}:${item.id}`, source: "cis", band,
    type: item.type, title: item.label, reason: text.queueLabel(tile.key), since: item.entered_at ?? null,
    dueAt: rowDue(band, item.due_at), action: { label: text.open, href: item.href },
  };
}

function queueRow(tile: MyWorkTile, path: string, text: TodayText): NeedsRow {
  const band = bandFor(tile.band, tile.group);
  return {
    kind: "queue", id: tile.key, source: "cis", band, label: text.queueLabel(tile.key),
    count: tile.available ? (tile.count ?? 0) : null, available: tile.available, oldestAt: tile.oldest_at,
    dueAt: rowDue(band, tile.due_at), countsTowardTotal: tile.counts_toward_total !== false,
    href: tile.href || tileHref({ path }, tile.filter), actionLabel: text.open,
  };
}

/** The tile the status page's own answer replaces on Today (see the header). */
export const STATUS_REPLACES_TILE = "ops_open_problems";

/** The NeedsYouNow rows of the Today page. `statusSource`: the platform rows come from the status page's answer
 *  (platformRows), so the backend's narrower platform tile is left out. */
export function todayRows(summary: MyWorkSummary | null | undefined, text: TodayText,
  { statusSource = false }: { statusSource?: boolean } = {}): NeedsRow[] | undefined {
  if (!summary) return undefined;
  const rows: NeedsRow[] = [];
  for (const { tile, def } of shownTiles(summary, statusSource)) {
    if (showsItems(tile)) rows.push(...(tile.items ?? []).map((item) => itemRow(tile, item, text)));
    else rows.push(queueRow(tile, def.path, text));
  }
  rows.push(...tourSyncRows(summary, text));
  if (summary.alerts) rows.push(alertsRow(summary.alerts, text));
  return rows;
}

/** The tiles Today draws: Engineering left out for the business owner, the platform tile left out when the status
 *  page is the platform source. */
function shownTiles(summary: MyWorkSummary, statusSource: boolean): ReturnType<typeof knownTiles> {
  const hide = hidesEngineering(summary);
  return knownTiles(summary).filter(({ tile }) => !(hide && ENGINEERING_GROUPS.includes(tile.group ?? ""))
    && !(statusSource && tile.key === STATUS_REPLACES_TILE));
}

/** AA-1428: one Do row while the newest tour sync check fails (counted by its failing checks), or while no check has
 *  proved anything for too long (one thing to look at); the tech lead's work, never for the business owner. The link
 *  opens the section Tour sync of Data coverage. */
function tourSyncRows(summary: MyWorkSummary, text: TodayText): NeedsRow[] {
  const s = summary.tour_sync;
  if (!s || hidesEngineering(summary) || !s.href.startsWith("/admin/")) return [];
  const row = (label: string, count: number, since: string | null | undefined): NeedsRow => ({
    kind: "queue", id: "tour_sync", source: "cis", band: "do", label, count, oldestAt: since ?? null,
    countsTowardTotal: true, href: s.href, actionLabel: text.open,
  });
  if (s.count > 0) return [row(text.tourSync, s.count, s.oldest_at)];
  return s.unproven_since ? [row(text.tourSyncUnproven, 1, s.unproven_since)] : [];
}

function alertsRow(alerts: NonNullable<MyWorkSummary["alerts"]>, text: TodayText): NeedsRow {
  return {
    kind: "queue", id: "alerts_unread", source: "cis", band: "watch", label: text.alerts, count: alerts.count,
    oldestAt: alerts.oldest_at ?? null, countsTowardTotal: false, href: alerts.href, actionLabel: text.open,
  };
}

/** The deploy chip to show, or null (no chip for a caller without it, and never for the business owner). */
export function deployChip(summary: MyWorkSummary | null | undefined): "hold" | "clear" | "unknown" | null {
  const hold = summary?.deploy_hold;
  if (!hold || hidesEngineering(summary)) return null;
  return hold.state === "hold" || hold.state === "clear" ? hold.state : "unknown";
}

// ── platform rows from the Ecosystem status page's answer ──────────────────────────────────────────────────────────

/** The status page (where the platform number lives) and the API read it makes by default. */
export const STATUS_PAGE = "/admin/overview";
export const STATUS_DEFAULT_QUERY = "range=24h";

/** SEV1 (a runtime down) is Late, SEV2 (a critical limit, a page alarm, a failed rollout) is Due today, SEV3 is Do. */
const SEV_BAND: Record<string, NeedsBand> = { sev1: "late", sev2: "due_today", sev3: "do" };

export interface PlatformText {
  /** The reason line of an item row and the name of the folded row ("Platform: needs you"). */
  label: string;
  open: string;
}

/** The worst band of the open items (Late before Due today before Do). */
function worstBand(sevs: readonly string[]): NeedsBand {
  if (sevs.includes("sev1")) return "late";
  return sevs.includes("sev2") ? "due_today" : "do";
}

/** The platform rows of Today from the status page's verdict: the open items it counts (drills left out, as the page
 *  does by default), by name when they fit in `perQueue`, else one folded row with the page's own count. The total of
 *  these rows always equals the page's "N things need you". */
export function platformRows(verdict: Verdict | null | undefined, text: PlatformText, perQueue = 5): NeedsRow[] {
  if (!verdict) return [];
  const v = verdictWithoutDrills(verdict);
  const open = v.attention.filter((i) => i.status === "open");
  if (v.open <= 0 || open.length === 0) return [];
  if (open.length === v.open && open.length <= perQueue) {
    return open.map((i) => ({
      kind: "item" as const, id: `platform:${i.id}`, source: "platform", band: SEV_BAND[i.severity] ?? "do",
      type: i.severity.toUpperCase(), title: i.title, reason: text.label, since: i.since ?? null, dueAt: null,
      action: { label: text.open, href: STATUS_PAGE },
    }));
  }
  const since = open.map((i) => i.since).filter((x): x is string => !!x).sort()[0] ?? null;
  return [{
    kind: "queue", id: "platform_needs_you", source: "platform", band: worstBand(open.map((i) => i.severity)),
    label: text.label, count: v.open, available: true, oldestAt: since, dueAt: null, countsTowardTotal: true,
    href: STATUS_PAGE, actionLabel: text.open,
  }];
}
