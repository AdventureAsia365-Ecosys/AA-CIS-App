// lib/pageLimits.ts — AA-1255: the policy limits the admin pages show, read from the API (GET /admin/page-limits), never
// written in a page. The values are Platform settings (shared/admin_limits.py) and the API enforces the same ones; a
// page uses them to say the limit and to keep a button closed. While the answer is not loaded (or cannot be read) a
// page asks only for a non-empty reason and lets the API decide. Hook: app/admin/_components/usePageLimits.ts.
// Pure (type imports only): testable with node --test.

export const PAGE_LIMITS_API = "/api/admin/page-limits";

export interface PageLimits {
  /** the shortest reason of an ordinary change, and of a change with a high impact */
  reason: { min: number; high_impact_min: number };
  /** the length of a "view as" session, in minutes */
  view_as: { min_minutes: number; default_minutes: number; max_minutes: number };
  /** the most rows one call takes: assigning reviews, accepting claim label proposals */
  review: { assign_max: number; claim_accept_max: number };
  /** the most tours and the highest cost cap of one AI batch */
  ai_batch: { max_tours: number; max_cap_usd: number };
}

/** The percentages at which a figure turns amber and red. They come with the data they colour, never from a page. */
export interface ColourLevels { warn_pct: number; red_pct: number }

export type ReasonKind = "ordinary" | "high_impact";

/** The storage length of a reason column (the API's own upper bound, not a policy value). */
// technical-constant: the reason columns and the API models hold 500 characters
export const REASON_TEXT_MAX = 500;

export interface ReasonRule {
  /** null while the limits are not loaded */
  min: number | null;
  max: number;
  /** may this reason be sent? */
  ok: (reason: string) => boolean;
}

/** The rule of a reason: `min` from the API (null: not loaded, any non-empty reason), `max` the storage length. */
export function reasonRule(min: number | null | undefined, max: number = REASON_TEXT_MAX): ReasonRule {
  const least = min ?? null;
  return {
    min: least,
    max,
    ok: (reason) => {
      const n = reason.trim().length;
      return n >= (least ?? 1) && n <= max;
    },
  };
}

/** The rule of a kind of reason under the loaded limits. */
export function reasonRuleOf(limits: PageLimits | undefined, kind: ReasonKind, max?: number): ReasonRule {
  return reasonRule(kind === "high_impact" ? limits?.reason.high_impact_min : limits?.reason.min, max);
}

/** The lengths of a "view as" session the form offers: quarter, half and full hour up to the longest allowed one,
 *  plus the default and the longest. Empty until the limits are loaded (the API then applies its default). */
export function minuteChoices(view: PageLimits["view_as"] | undefined): number[] {
  if (!view) return [];
  const inRange = [15, 30, 60].filter((n) => n >= view.min_minutes && n <= view.max_minutes);
  return [...new Set([...inRange, view.default_minutes, view.max_minutes])].sort((a, b) => a - b);
}
