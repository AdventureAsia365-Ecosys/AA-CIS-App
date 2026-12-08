// frontend/lib/reviewPolicy.ts
// The Review Queue's policy filter values (GET /admin/review-queue?policy=, api/routers/admin_pipeline/review.py):
// "all" (no filter), "elephant_riding" (only the elephant-riding policy reviews, AA-1049) and "none" (without them,
// AA-1190: My work's "Review Queue: ready to review" tile). Dependency-free (node --test runs lib/myWork.test.mjs on it).

export const POLICY_FILTER = "elephant_riding";
export const NO_POLICY_FILTER = "none";
const POLICY_VALUES: readonly string[] = ["all", POLICY_FILTER, NO_POLICY_FILTER];

/** The policy filter a link asks for (`?policy=`, the My work tiles); "all" for anything else. */
export function policyFromSearch(search: string): string {
  const v = new URLSearchParams(search).get("policy") ?? "all";
  return POLICY_VALUES.includes(v) ? v : "all";
}

/** AA-1368: the reviewer filter of the page, one select: "all", "me" / "none" (GET ?assignee=) or "late" / "today"
 *  (GET ?due=). A link asks for it with ?assignee=me|none or ?due=late|today (My work's "assigned to you" tile). */
export const ASSIGN_FILTERS: readonly string[] = ["all", "me", "none", "late", "today"];

export function assignFromSearch(search: string): string {
  const q = new URLSearchParams(search);
  const v = q.get("assignee") ?? q.get("due") ?? "all";
  return ASSIGN_FILTERS.includes(v) ? v : "all";
}

/** The query parameter the API takes for a reviewer filter value ({} for "all"). */
export function assignQuery(value: string | undefined): Record<string, string> {
  if (value === "me" || value === "none") return { assignee: value };
  if (value === "late" || value === "today") return { due: value };
  return {};
}

/** AA-1190: what a Review Queue link asks for: the policy filter and the Master Content deep link (`?tour_id=`);
 *  AA-1368: and the reviewer filter. */
export function reviewLinkFromSearch(search: string): { policy: string; tourId: string | null; assign: string } {
  return { policy: policyFromSearch(search), tourId: new URLSearchParams(search).get("tour_id") || null,
    assign: assignFromSearch(search) };
}
