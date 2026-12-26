// lib/auditEvents.ts — AA-1311: Platform › Audit log reads as events. The event keys of acp_shared.audit_log in plain
// words (English and Vietnamese), the areas of the filter, and the admin page of the object a row is about. Pure, so the
// node tests import it. A key that is not listed here shows as its raw key (eventLabel answers null): a new event of the
// backend needs a line in auditEvents.messages.ts to read well, never to be readable.

import { AUDIT_EVENTS } from "./auditEvents.messages.ts";

/** The raw request rows the staff-audit middleware writes (api/services/platform_audit.py REQUEST_ACTIONS): the
 *  default "Changes" view leaves them out on the server. */
export const REQUEST_ACTIONS: readonly string[] = ["staff.request", "machine.request"];

/** The words of an event key, or null when the page does not know it (the caller then shows the raw key). */
export function eventLabel(action: string | null, lang: "en" | "vi" = "en"): string | null {
  // Own keys only: the key comes from the data ("constructor" is not an event).
  const words: Record<string, string> = AUDIT_EVENTS[lang];
  return action && Object.hasOwn(words, action) ? words[action] : null;
}

/** The area filter: a prefix of the event key (the API's `action` parameter). */
export const AREAS = [
  { value: "tenant.", key: "areaTenants" },
  { value: "staff.", key: "areaStaff" },
  { value: "settings.", key: "areaSettings" },
  { value: "raw_tour.", key: "areaTourDetails" },
  { value: "tour_version.", key: "areaTourText" },
  { value: "reference_price.", key: "areaPrices" },
  { value: "photo_", key: "areaPhotos" },
  { value: "place_card.", key: "areaPlaces" },
  { value: "review.", key: "areaReviews" },
  { value: "content_piece.", key: "areaPieces" },
  { value: "alert_recipient.", key: "areaRecipients" },
  { value: "compliance.", key: "areaCompliance" },
] as const;

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

function settingHref(id: string): string {
  const key = id.split("@")[0]; // a tenant's value is "<key>@<tenant>"
  return `/admin/platform/settings?app=${encodeURIComponent(key.split(".")[0])}&key=${encodeURIComponent(key)}`;
}

function reviewHref(id: string): string | null {
  return UUID.test(id) ? `/admin/review/${id}` : null; // "batch:12" names no single review
}

const OBJECT_PAGES: Record<string, (id: string) => string | null> = {
  tenant: (id) => `/admin/tenants/${encodeURIComponent(id)}`,
  tour: (id) => `/admin/tours/${encodeURIComponent(id)}`,
  raw_tour: (id) => `/admin/tours/${encodeURIComponent(id)}`,
  tour_reference_price: (id) => `/admin/tours/${encodeURIComponent(id)}`,
  review_queue: reviewHref,
  admin_user: (id) => `/admin/platform/staff/${encodeURIComponent(id)}`,
  staff_tenant_assignment: (id) => `/admin/platform/staff/${encodeURIComponent(id)}`,
  setting: settingHref,
  alert_recipient: () => "/admin/platform/alerts?tab=recipients",
};

/** The admin page of the object a row is about, or null when it has none. A finished erasure or offboarding still links:
 *  the page itself says when the object is gone. */
export function objectHref(r: { resource_type: string | null; resource_id: string | null }): string | null {
  if (!r.resource_type || !r.resource_id || !Object.hasOwn(OBJECT_PAGES, r.resource_type)) return null;
  return OBJECT_PAGES[r.resource_type](r.resource_id);
}

/** "tenant_tour_version" → "tenant tour version". */
export function objectKind(type: string | null): string {
  return (type ?? "").replaceAll("_", " ").trim();
}
