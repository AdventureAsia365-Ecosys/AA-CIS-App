// frontend/lib/contentWorkspaceImpact.ts
// AA-1181 (e) — the impact box of the hand-made tour editor: before a person publishes, which agencies, TripPlanner
// pages and Booking trip plans the change reaches. Plain data and pure helpers (no React), shared by
// app/admin/content-workspace/_parts/ImpactPanel.tsx and lib/contentWorkspaceImpact.test.mjs.
//
// API: GET /api/admin/content-workspace/tours/{id}/impact (api/routers/admin_content_workspace.py, logic
// services/content_workspace/impact.py). Every part can be `available: false` on its own; the box never blocks the
// publish. Agency names come only for the tenants the caller's tenant scope reaches; the rest are counted in `hidden`.

import { CW_API } from "./contentWorkspace.ts";

export interface ImpactAgency {
  tenant_id: string; name: string; slug: string; kind: string; versions: number;
  last_version_at: string | null; own_text: boolean;
}
export interface ImpactSite { tenant_id: string; name: string; slug: string; site_live: boolean }
export type AaPage = "appears" | "updates" | "hidden";

export interface TourImpact {
  tour_id: string;
  catalog_key: string;
  state: string;
  tenants: { available: boolean; count: number; own_text: number; items: ImpactAgency[]; hidden: number };
  tripplanner: {
    available: boolean; aa_page: AaPage; basis: string; agency_pages: number; agency_pages_live: number;
    items: ImpactSite[]; hidden: number;
  };
  booking: { available: boolean; plans: number; sellable: number; from_price: boolean | null };
}

export const impactUrl = (tourId: string): string =>
  `${CW_API}/tours/${encodeURIComponent(tourId)}/impact`;

/** The message keys of the box's lines (app/admin/content-workspace/messages.ts; every one takes numbers only). */
export const IMPACT_KEYS = [
  "impAgencies", "impAgenciesOwn", "impAgenciesNone", "impAgenciesNA", "impTp", "impTpAaOnly", "impAaAppears",
  "impAaUpdates", "impAaHidden", "impBooking", "impBookingNone", "impBookingNA",
] as const;
export type ImpactKey = (typeof IMPACT_KEYS)[number];

/** One line of the box: the message key and its numbers (the panel translates it). */
export interface ImpactLine { key: ImpactKey; args: number[] }

/** The summary of the agencies part. */
export function agenciesLine(t: TourImpact["tenants"]): ImpactLine {
  if (!t.available) return { key: "impAgenciesNA", args: [] };
  if (t.count === 0) return { key: "impAgenciesNone", args: [] };
  return t.own_text > 0 ? { key: "impAgenciesOwn", args: [t.count, t.own_text] } : { key: "impAgencies", args: [t.count] };
}

/** The summary of the TripPlanner part: the AA page always, the agency sites when they could be read. */
export function tripplannerLine(tp: TourImpact["tripplanner"]): ImpactLine {
  const aa = tp.aa_page === "hidden" ? 0 : 1;
  if (!tp.available) return { key: "impTpAaOnly", args: [aa] };
  return { key: "impTp", args: [aa + tp.agency_pages, tp.agency_pages, tp.agency_pages_live] };
}

/** The message key of the AA site's page. */
export const aaPageKey = (page: AaPage): ImpactKey =>
  page === "appears" ? "impAaAppears" : page === "updates" ? "impAaUpdates" : "impAaHidden";

/** The summary of the Booking part. */
export function bookingLine(b: TourImpact["booking"]): ImpactLine {
  if (!b.available) return { key: "impBookingNA", args: [] };
  if (b.plans === 0) return { key: "impBookingNone", args: [] };
  return { key: "impBooking", args: [b.plans, b.sellable] };
}
