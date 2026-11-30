// frontend/lib/contentWorkspacePreview.ts
// AA-1181 (b) — "Preview on TripPlanner" in the hand-made tour editor: a short-lived signed link that shows the tour on
// TripPlanner (/preview/tours/<token>) as it is now, before it is published. Plain data and pure helpers (no React),
// shared by app/admin/content-workspace/_parts/TripPlannerPreview.tsx and lib/contentWorkspacePreview.test.mjs.
//
// API: POST /api/admin/content-workspace/tours/{id}/tripplanner-preview (content.write; api/routers/
// admin_content_workspace.py, logic services/content_workspace/preview.py). The link works for the lifetime setting
// (Platform › Settings, cis.content.manual_tour.preview_ttl_minutes) and only while the facts and the wording stay as
// they were when it was made.

import { CW_API, type TourView } from "./contentWorkspace.ts";

export interface PreviewLink {
  tour_id: string;
  url: string;
  token: string;
  expires_at: string;
  ttl_minutes: number;
  draft_version: string;
  state: string;
}

export function previewIssueUrl(tourId: string): string {
  return `${CW_API}/tours/${encodeURIComponent(tourId)}/tripplanner-preview`;
}

/** Only a hand-made tour the workspace still holds has a preview, and only a content writer makes the link. */
export function canPreview(view: Pick<TourView, "entry_origin" | "state"> | null, writer: boolean): boolean {
  return writer && !!view && view.entry_origin === "manual" && view.state !== "retired";
}

/** The message key of a refusal (X-Error-Code / detail.code of the issue route); the generic error otherwise. */
export const PREVIEW_ERROR_KEYS = {
  preview_unavailable: "tpvUnavailable",
  preview_hand_made_only: "tpvHandMadeOnly",
  preview_retired: "tpvRetired",
} as const;
export type PreviewErrorKey = (typeof PREVIEW_ERROR_KEYS)[keyof typeof PREVIEW_ERROR_KEYS] | "tpvError";

export function previewErrorKey(code: string | null | undefined): PreviewErrorKey {
  return (code && (PREVIEW_ERROR_KEYS as Record<string, PreviewErrorKey>)[code]) || "tpvError";
}

/** Milliseconds from `nowMs` until the link expires (0 once expired, or for an unreadable time): the panel marks the
 * link expired when this timer fires. */
export function msUntilExpiry(link: Pick<PreviewLink, "expires_at">, nowMs: number): number {
  const end = Date.parse(link.expires_at);
  return Number.isFinite(end) ? Math.max(0, end - nowMs) : 0;
}

/** The key that resets an issued link: a new save of the facts makes the old link stale on TripPlanner. */
export function previewResetKey(view: Pick<TourView, "tour_id" | "facts">): string {
  return `${view.tour_id}:${view.facts.saved_at ?? ""}`;
}
