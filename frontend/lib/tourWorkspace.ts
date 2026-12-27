// frontend/lib/tourWorkspace.ts — AA-1436 slice 1: the tour workspace (one page per tour, design option B
// of AA-1417). The API shape of GET /admin/tour-workspace/{key} (api/services/tour_workspace.py), the page URL, and
// where each edit button goes: the existing editor of that part, which keeps its own approval routing (the master
// text through the draft → Send → reviewer path of the Master Content drawer, a hand-made tour through the content
// workspace, prices on Reference prices, photos on Photos). Pure: no React, no fetch.

import type { Capability, StaffSubject } from "./rbac.ts";
import { can, canSeePage } from "./rbac.ts";

export type WorkspaceState = "live" | "paused" | "not_published" | "retired";

export interface Part { available: boolean; reason?: string | null; needs?: string }

export interface MissingItem {
  id: string;
  label: string;
  report_label?: string;
  group: string;
  kind: "must" | "backlog" | "info";
  status: "gap" | "na" | "info";
  missing?: number | null;
  expected_gap?: number | null;
  reason?: string | null;
  issue?: string | null;
  drill?: string | null;
}

export interface Workspace {
  summary: {
    tour_id: string; catalog_key: string; state: WorkspaceState; name: string; source_name: string;
    subtitle: string | null; country: string | null; country_iso2: string | null; duration: string | null;
    group_size: string | null; best_time_to_go: string | null; sku: string | null; entry_origin: string;
    lifecycle_stage: string | null; master_status: string | null; published_at: string | null;
    quality_score: number | null; locked: boolean; ingested_at: string | null;
  };
  days: { source: "master" | "source"; has_text: boolean; days: { day: number; last_day: number; title: string }[] };
  places: Part & {
    build_status?: string | null; built_at?: string | null; count?: number; capped?: boolean; unlinked?: number;
    without_card?: number;
    items?: { day_index: number; name: string; activity: string; destination_id: string | null; place_card_id: string | null }[];
  };
  photos: Part & {
    count?: number; chosen_photo_id?: string | null; cover?: { photo_id: string; url: string } | null;
    items?: { photo_id: string; file_name: string | null; place_label: string | null; kind: string | null;
      chosen: boolean; served: boolean; url_small: string | null }[];
  };
  prices: {
    reference: Part & { status?: string; saved?: { amount: string; currency: string; basis: string } | null;
      suggestion?: { amount?: string; currency?: string; basis?: string } | null; price_raw?: string | null };
    from_price: { amount: number | string; currency: string; basis: string | null; pax: number | null;
      season: string | null; valid_to: string | null } | null;
    booking: Part & { plans?: number; sellable?: number };
  };
  supplier: Part & { supplier?: { id: string; company_name: string | null; status: string; code?: string | null } | null;
    provider_text?: string | null };
  channels: Part & { tenants?: { count?: number; names?: string[]; hidden?: number }; tripplanner?: Record<string, unknown> };
  history: Part & {
    versions?: { id: string; version_num: number; status: string; origin: string | null; created_at: string }[];
    reviews?: { id: string; review_status: string; created_at: string; reviewed_at: string | null }[];
    lifecycle?: { event: string; reason: string; action: string; occurred_at: string }[];
    /** AA-1304: who sent the version that waits for review, and when; missing from an older API. */
    waiting?: Part & {
      reviews?: { id: string; sent_at: string; sent_by: string | null }[];
      draft?: { version_num: number; base_version_num: number | null; sent_at: string | null; sent_by: string | null;
        current: boolean } | null;
    };
  };
  missing: Part & { live?: boolean | null; as_of?: string; items?: MissingItem[] };
}

export const SECTIONS = ["summary", "days", "places", "photos", "prices", "supplier", "history"] as const;
export type Section = (typeof SECTIONS)[number];

/** The page of a tour: by catalog key (a source tour id works too; the API resolves it). */
export function workspaceHref(keyOrTourId: string): string {
  return `/admin/tours/${encodeURIComponent(keyOrTourId)}`;
}

/** The BFF path of the read. */
export function workspaceApi(keyOrTourId: string): string {
  return `/api/admin/tour-workspace/${encodeURIComponent(keyOrTourId)}`;
}

export interface EditLink { href: string; write: boolean }

/** Where the edit button of a part goes, and whether the caller may change it there (else the button reads "Open").
 *  null: the caller cannot open that editor at all (the button is not shown). */
export function editLink(section: Section, w: Pick<Workspace, "summary">, role: StaffSubject): EditLink | null {
  const s = w.summary;
  const tour = encodeURIComponent(s.tour_id);
  const handMade = s.entry_origin === "manual";
  const text = handMade ? `/admin/content-workspace/${tour}` : `/admin/master-content?tour=${tour}`;
  const map: Record<Section, [string, Capability]> = {
    summary: [text, "content.write"],
    days: [text, "content.write"],
    places: ["/admin/places", "place_cards.review"],
    photos: ["/admin/photos", "photos.write"],
    prices: ["/admin/reference-prices", "reference_price.write"],
    supplier: ["/admin/content-workspace/supplier-links", "content.write"],
    history: [`/admin/review?tour_id=${tour}`, "review.act"],
  };
  const [href, write] = map[section];
  if (!canSeePage(role, href.split("?")[0])) return null;   // the editor's own page rule (lib/rbac.ts PAGE_RULES)
  return { href, write: can(role, write) };
}

export function stateTone(state: WorkspaceState): "success" | "warning" | "neutral" | "danger" {
  return ({ live: "success", paused: "warning", not_published: "neutral", retired: "danger" } as const)[state];
}

export function itemTone(item: MissingItem): "danger" | "warning" | "neutral" | "info" {
  if (item.status === "na") return "neutral";
  if (item.status === "info") return "info";
  return item.kind === "must" ? "danger" : "warning";
}

/** Gaps first (must, then backlog), then info rows, then rows that could not be read. */
export function sortedItems(items: MissingItem[] | undefined): MissingItem[] {
  const rank = (i: MissingItem) => (i.status === "gap" ? (i.kind === "must" ? 0 : 1) : i.status === "info" ? 2 : 3);
  return [...(items ?? [])].sort((a, b) => rank(a) - rank(b) || a.label.localeCompare(b.label));
}

/** Count of what really needs work: gaps only (info and unreadable rows are shown, not counted). */
export function gapCount(items: MissingItem[] | undefined): number {
  return (items ?? []).filter((i) => i.status === "gap").length;
}

/** Places grouped by day, in day order (the API sends them sorted by day then name). */
export function placesByDay(items: Workspace["places"]["items"]): { day: number; names: string[] }[] {
  const out: { day: number; names: string[] }[] = [];
  for (const p of items ?? []) {
    const last = out[out.length - 1];
    if (last && last.day === p.day_index) last.names.push(p.name);
    else out.push({ day: p.day_index, names: [p.name] });
  }
  return out;
}

export function dayLabel(d: { day: number; last_day: number }): string {
  return d.last_day > d.day ? `${d.day}–${d.last_day}` : String(d.day);
}
