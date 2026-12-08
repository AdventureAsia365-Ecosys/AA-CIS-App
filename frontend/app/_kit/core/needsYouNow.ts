// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/needsYouNow.ts
// AA-1234 — the pure part of the kit NeedsYouNow (core/NeedsYouNow.tsx): the row and source shapes, the band order,
// the sort, the split into bands, the totals and the "is this zero trusted" rule, the due and age parts. No React and
// no import, so a unit test can load it on its own and an app can run the same rules on its server data.
//
// The rows are what an app's open-items summary sends (root D5 "Today inbox", the open_items.v1 shape grown from the
// My work summaries): an ITEM is one named object waiting on the viewer (a tour, a bill, an agency) with one action; a
// QUEUE is a whole backlog shown as one row (312 tours without a cover open the oldest, never 312 rows). The owning
// app counts; the kit never recounts, refilters or merges rows (a count is shown as it came).
//
// Bands, in this order: late, due_today, decide, do, waiting (counted), then watch (shown, never added to the total).
// decide (approvals the viewer may give) and do (work the viewer does) are the Today inbox's split of "waiting"; an app
// that does not split its rows keeps sending waiting. A SOURCE is
// one place the rows were read from (the app itself, or another app's count): a zero total is trusted only when every
// source answered.

export type NeedsBand = "late" | "due_today" | "decide" | "do" | "waiting" | "watch";

/** Display order of the bands. */
export const NEEDS_BANDS: readonly NeedsBand[] = ["late", "due_today", "decide", "do", "waiting", "watch"];

/** The one action of a row: a link into the owning page (the kit never acts in place). */
export interface NeedsAction {
  label: string;
  href: string;
}

/** One named object waiting on the viewer. */
export interface NeedsItem {
  kind: "item";
  /** Unique in the list (e.g. "tour:123"). */
  id: string;
  /** The source id it was read from (NeedsSource.id). */
  source?: string;
  band: NeedsBand;
  /** What it is, in words ("Tour", "Supplier bill"); shown before the title. */
  type?: string;
  /** The object's name. */
  title: string;
  /** Why it is here ("Price changed by the supplier"). */
  reason?: string;
  /** Since when it has waited (ISO instant). */
  since?: string | null;
  /** When it is due (ISO instant or calendar day). */
  dueAt?: string | null;
  action: NeedsAction;
}

/** A backlog shown as one row: its count, its oldest item, one link (to the list, or the oldest item). */
export interface NeedsQueue {
  kind: "queue";
  id: string;
  source?: string;
  band: NeedsBand;
  /** The queue's name ("Tours without a cover photo"). */
  label: string;
  /** null with available=false: the queue could not be counted (its table is not there yet). */
  count: number | null;
  /** false: the queue is not there yet (a migration not applied): shown as "not available", never as 0. */
  available?: boolean;
  /** The oldest item's time (ISO). */
  oldestAt?: string | null;
  /** The earliest due time in the queue (ISO). */
  dueAt?: string | null;
  /** false: a backlog or policy queue shown but never added to the total (a watch band row never is). */
  countsTowardTotal?: boolean;
  href: string;
  /** The button's text; default the kit "Open". */
  actionLabel?: string;
}

export type NeedsRow = NeedsItem | NeedsQueue;

export type NeedsSourceState = "ok" | "loading" | "error";

/** One place the rows came from, with when it last answered. */
export interface NeedsSource {
  id: string;
  /** Its name for the chip ("CIS", "Booking"). */
  label: string;
  state: NeedsSourceState;
  /** When it last answered (ISO); on an error the rows shown are that last answer. */
  checkedAt?: string | null;
  /** Retry this source alone. */
  onRetry?: () => void;
}

/** The band of a row (an unknown band reads as "waiting", so a newer server never hides a row). */
export function bandOf(row: Pick<NeedsRow, "band">): NeedsBand {
  return (NEEDS_BANDS as readonly string[]).includes(row.band) ? row.band : "waiting";
}

/** The number a row stands for: an item is one; a queue its count (0 when not available). */
export function rowCount(row: NeedsRow): number {
  if (row.kind === "item") return 1;
  if (row.available === false) return 0;
  const n = row.count ?? 0;
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
}

/** True when the row adds to the total: never a watch row, never a queue marked countsTowardTotal=false. */
export function countsToward(row: NeedsRow): boolean {
  if (bandOf(row) === "watch") return false;
  return row.kind === "item" || row.countsTowardTotal !== false;
}

/** A row with something to show: every item; a queue with a count above zero, or not available (it says so). */
export function hasWork(row: NeedsRow): boolean {
  return row.kind === "item" || row.available === false || rowCount(row) > 0;
}

function time(value: string | null | undefined): number {
  if (!value) return Number.POSITIVE_INFINITY;
  const t = new Date(value).getTime();
  return Number.isNaN(t) ? Number.POSITIVE_INFINITY : t;
}

const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

/** The instant a due time stands for (ms), or null when unreadable. A calendar day ("2026-12-09") is due at the END
 *  of that day in the viewer's time zone, the zone every other time on the row is shown in; an instant is itself.
 *  The sort and the due chip both use this, so a day-only row is late, and sorts, by the same rule. Today pages load
 *  their rows in the browser (`rows` undefined on the server), so the zone is the viewer's on both. */
export function dueInstant(dueAt: string | null | undefined): number | null {
  if (!dueAt) return null;
  const day = ISO_DAY.exec(dueAt);
  const at = day
    ? new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]), 23, 59, 59, 999).getTime()
    : new Date(dueAt).getTime();
  return Number.isNaN(at) ? null : at;
}

function dueTime(value: string | null | undefined): number {
  return dueInstant(value) ?? Number.POSITIVE_INFINITY;
}

function sinceOf(row: NeedsRow): string | null | undefined {
  return row.kind === "item" ? row.since : row.oldestAt;
}

/** Band order, then the earliest due first, then the oldest first; rows that tie keep the server's order. */
export function sortRows<T extends NeedsRow>(rows: readonly T[]): T[] {
  return rows
    .map((row, i) => ({ row, i }))
    .sort((a, b) =>
      NEEDS_BANDS.indexOf(bandOf(a.row)) - NEEDS_BANDS.indexOf(bandOf(b.row))
      || dueTime(a.row.dueAt) - dueTime(b.row.dueAt)
      || time(sinceOf(a.row)) - time(sinceOf(b.row))
      || a.i - b.i)
    .map((x) => x.row);
}

export interface NeedsBandRows<T extends NeedsRow = NeedsRow> {
  band: NeedsBand;
  rows: T[];
}

/** The items a band stands for: the sum of its rows' counts (a 312-item queue row adds 312, not 1). */
export function bandCount(rows: readonly NeedsRow[]): number {
  return rows.reduce((n, r) => n + rowCount(r), 0);
}

/** The bands that have work, in band order and sorted inside; the empty queues apart (folded into one line). */
export function splitNeeds<T extends NeedsRow>(rows: readonly T[]): { bands: NeedsBandRows<T>[]; empty: NeedsQueue[] } {
  const sorted = sortRows(rows);
  const bands: NeedsBandRows<T>[] = [];
  for (const band of NEEDS_BANDS) {
    const inBand = sorted.filter((r) => bandOf(r) === band && hasWork(r));
    if (inBand.length) bands.push({ band, rows: inBand });
  }
  const empty = sorted.filter((r): r is T & NeedsQueue => r.kind === "queue" && !hasWork(r));
  return { bands, empty };
}

export interface NeedsTotal {
  /** The counted total of the rows shown (late + due today + waiting; never watch). */
  total: number;
  /** The counted rows in the late band. */
  late: number;
  /** Every source answered (no source loading or failed). */
  complete: boolean;
  /** The labels of the sources still loading. */
  pending: string[];
  /** The labels of the sources that failed. */
  failed: string[];
  /** Zero and every source answered: the only "all clear" the kit ever shows. */
  allClear: boolean;
}

/** The header numbers. A zero is "all clear" only when every source answered; with a source missing the total is a
 *  floor ("at least n"), and the kit says which source did not answer. */
export function needsTotal(rows: readonly NeedsRow[], sources: readonly NeedsSource[] = []): NeedsTotal {
  let total = 0;
  let late = 0;
  for (const r of rows) {
    if (!countsToward(r)) continue;
    const n = rowCount(r);
    total += n;
    if (bandOf(r) === "late") late += n;
  }
  const pending = sources.filter((s) => s.state === "loading").map((s) => s.label);
  const failed = sources.filter((s) => s.state === "error").map((s) => s.label);
  const complete = pending.length === 0 && failed.length === 0;
  return { total, late, complete, pending, failed, allClear: complete && total === 0 };
}

// ── time parts ───────────────────────────────────────────────────────────────────────────────────────────────────

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export type DurationParts = { unit: "min" | "h" | "d"; n: number };

/** A length of time in whole minutes (at least 1), hours or days; no 7-day cut-off ("40 d late" stays a number). */
export function durationParts(ms: number): DurationParts {
  const m = Math.max(0, ms);
  if (m < HOUR) return { unit: "min", n: Math.max(1, Math.floor(m / MINUTE)) };
  if (m < DAY) return { unit: "h", n: Math.floor(m / HOUR) };
  return { unit: "d", n: Math.floor(m / DAY) };
}

export type DueParts =
  | { kind: "late"; by: DurationParts }
  | { kind: "soon"; at: number; dayOnly: boolean }
  | { kind: "later"; at: number; dayOnly: boolean };

/** Where a due time stands against `now`: late (by how much), within the next 24 h ("soon": shown as a clock time),
 *  or later (shown as a day). A calendar day ("2026-12-09") is due at the end of that day in the viewer's zone
 *  (dueInstant), so it is never late on its own day. null when there is no readable due time. */
export function dueParts(dueAt: string | null | undefined, now: number): DueParts | null {
  const at = dueInstant(dueAt);
  if (at === null || !dueAt) return null;
  const dayOnly = ISO_DAY.test(dueAt);
  if (at < now) return { kind: "late", by: durationParts(now - at) };
  return at - now < DAY && !dayOnly ? { kind: "soon", at, dayOnly } : { kind: "later", at, dayOnly };
}

/** How long a row has waited at `now`; null without a readable time. */
export function ageParts(since: string | null | undefined, now: number): DurationParts | null {
  if (!since) return null;
  const t = new Date(since).getTime();
  return Number.isNaN(t) ? null : durationParts(now - t);
}
