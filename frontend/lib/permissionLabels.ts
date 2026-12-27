// lib/permissionLabels.ts — AA-1311: a CIS staff permission in plain words, its area and its place in the matrix of
// Platform › Roles & permissions. Pure, so the node tests import it. A code this file does not know keeps its code as its
// label and goes to the area "other", last.

import type { Lang } from "../app/_kit/core/i18n.ts";
import { PERMISSIONS, PERMISSION_AREAS } from "./permissionLabels.messages.ts";

export type PermissionArea = keyof typeof PERMISSION_AREAS.en;

const AREA_OF: Record<string, PermissionArea> = {
  content: "content", review: "content", master: "content", wave: "content", catalog: "content", atoms: "content",
  quality: "content", reference_price: "content",
  photos: "places", places: "places", place_cards: "places",
  tenant: "tenants", tenant_content: "tenants", a4: "tenants",
  billing: "money", spend: "money",
  ai: "ai", lab: "ai",
  staff: "platform", audit: "platform", alerts: "platform", ops: "platform", settings: "platform", compliance: "platform",
  notifications: "everyone", docs: "everyone", learn: "everyone",
};
const ORDER = Object.keys(PERMISSIONS.en);
const AREAS = Object.keys(PERMISSION_AREAS.en);

export interface PermissionRow {
  code: string;
  /** null: no plain label yet, the page shows the code. */
  label: string | null;
  area: PermissionArea;
}

/** The plain words of a permission, or null when it has none. */
export function permissionLabel(code: string, lang: Lang = "en"): string | null {
  const words: Record<string, string> = PERMISSIONS[lang];
  return Object.hasOwn(words, code) ? words[code] : null;
}

/** The area of a permission, from the part of its code before the first dot. */
export function permissionArea(code: string): PermissionArea {
  const prefix = code.split(".", 1)[0];
  return Object.hasOwn(AREA_OF, prefix) ? AREA_OF[prefix] : "other";
}

/** The matrix rows of these codes: by area, then in the order of the label list; codes without a label last. */
export function permissionRows(codes: readonly string[], lang: Lang = "en"): PermissionRow[] {
  const at = (code: string) => (ORDER.includes(code) ? ORDER.indexOf(code) : ORDER.length);
  return codes
    .map((code) => ({ code, label: permissionLabel(code, lang), area: permissionArea(code) }))
    .sort((a, b) => AREAS.indexOf(a.area) - AREAS.indexOf(b.area) || at(a.code) - at(b.code) || a.code.localeCompare(b.code));
}

/** Does a permission match the page's filter (its code or its words)? */
export function permissionMatches(row: PermissionRow, query: string): boolean {
  const q = query.trim().toLowerCase();
  return !q || [row.code, row.label ?? ""].some((v) => v.toLowerCase().includes(q));
}
