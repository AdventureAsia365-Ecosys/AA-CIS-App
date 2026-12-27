// frontend/lib/regenerateRefusal.ts
// AA-1305: why the API did not start a Regenerate, in words. `detail` is a text or an object with a code and a message
// (409 tours_refused, 409 daily_ai_limit); an object put into an Error as it is reads "[object Object]". Pure, tested
// in lib/regenerateRefusal.test.mjs.

import { refusedTours } from "../app/admin/s1-rewrite/rewriteRun.ts";

/** The words to show, or null when the API sent none. `inProgress`: the page's own words for a tour being rewritten. */
export function regenerateRefusal(detail: unknown, inProgress?: string): string | null {
  if (typeof detail === "string") return detail || null;
  if (inProgress && refusedTours(detail).some((r) => r.reason === "in_progress")) return inProgress;
  const message = detail && typeof detail === "object" ? (detail as { message?: unknown }).message : null;
  return typeof message === "string" && message ? message : null;
}
