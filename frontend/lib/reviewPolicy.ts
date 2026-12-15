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

/** AA-1409: the statuses a link may open the queue on (`?status=`, Today's "Closed automatically yesterday" line);
 *  "pending" for anything else. */
export const STATUS_LINK_VALUES: readonly string[] = ["pending", "approved", "rejected", "dismissed", "all"];

export function statusFromSearch(search: string): string {
  const v = new URLSearchParams(search).get("status") ?? "pending";
  return STATUS_LINK_VALUES.includes(v) ? v : "pending";
}

/** AA-1409: the "closed automatically" filter (GET ?closed=): "auto" = the rows the daily pass closed because a newer
 *  version of the tour is live, "yesterday" = those it closed yesterday (Vietnam time); "all" = no filter. */
export const CLOSED_FILTERS: readonly string[] = ["all", "auto", "yesterday"];

export function closedFromSearch(search: string): string {
  const v = new URLSearchParams(search).get("closed") ?? "all";
  return CLOSED_FILTERS.includes(v) ? v : "all";
}

/** AA-1409: a closed row is a dismissed one (a reopened row is pending again and no longer counts as closed), so the
 *  filter holds only in the Closed and All views; another status drops it. */
export function closedForStatus(status: string, closed: string): string {
  return status === "dismissed" || status === "all" ? closed : "all";
}

/** AA-1410: Today's "Decided for you" opens the queue on the held runs that would have published (?would_publish=1). */
export function wouldPublishFromSearch(search: string): boolean {
  return new URLSearchParams(search).get("would_publish") === "1";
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

/** The reviewer filter values a status offers: Late and Due today are a pending row's states (the API's ?due= lists
 *  pending rows only), so another status offers only all / me / none. */
export function assignFiltersFor(status: string): readonly string[] {
  return status === "pending" ? ASSIGN_FILTERS : ASSIGN_FILTERS.filter((v) => v !== "late" && v !== "today");
}

/** The reviewer filter kept when the status changes: a value that status does not offer goes back to "all". */
export function assignForStatus(status: string, assign: string): string {
  return assignFiltersFor(status).includes(assign) ? assign : "all";
}

/** "Assign unassigned" belongs to a view that can hold unassigned pending rows: the pending status, and the reviewer
 *  filter "all" or "unassigned" (me / late / today list assigned rows only). */
export function canAssignUnassigned(status: string, assign: string): boolean {
  return status === "pending" && (assign === "all" || assign === "none");
}

/** AA-1404: the policy filter "Assign unassigned" really covers: the "all" view leaves the elephant-riding policy
 *  reviews out (the API's bulk assign treats "all" as "none"; the daily pass gives them to the content writer), so
 *  the dialog counts the view with "none". A policy row is assigned in bulk only from the policy view. */
export function assignCountPolicy(policy: string): string {
  return policy === "all" ? NO_POLICY_FILTER : policy;
}

/** AA-1404: the dialog says "Policy reviews are not included" when the view would otherwise hold them. */
export function assignSkipsPolicyReviews(policy: string): boolean {
  return policy !== POLICY_FILTER;
}

/** S309 UAT F6: the empty state a reviewer filter names ("Nothing is assigned to you" for ?assignee=me), or null for
 *  "all" (the queue's own "Review queue is empty"). The values are message keys of app/admin/review/assign.messages.ts. */
export type AssignEmpty = { title: "emptyMeTitle" | "emptyNoneTitle" | "emptyLateTitle" | "emptyTodayTitle";
  body: "emptyMeBody" | "emptyNoneBody" | "emptyLateBody" | "emptyTodayBody" };

export function assignEmpty(assign: string): AssignEmpty | null {
  if (assign === "me") return { title: "emptyMeTitle", body: "emptyMeBody" };
  if (assign === "none") return { title: "emptyNoneTitle", body: "emptyNoneBody" };
  if (assign === "late") return { title: "emptyLateTitle", body: "emptyLateBody" };
  if (assign === "today") return { title: "emptyTodayTitle", body: "emptyTodayBody" };
  return null;
}

/** AA-1406 F4 (S313): which empty state a filtered queue shows when the reviewer filter has none of its own (the
 *  "would have published" filter, then any other filter): "Review queue is empty" only for the unfiltered queue, so
 *  a filter that finds nothing never reads as "every tour has been reviewed" while rows wait. Message keys of
 *  app/admin/review/messages.ts. */
export type FilterEmpty = { title: "emptyWouldPublishTitle" | "emptyFilteredTitle";
  body: "emptyWouldPublishBody" | "emptyFilteredBody" };

export function filterEmpty(f: { wouldPublish: boolean; country: string; score: string; policy: string;
  tourId: string | null; closed: string }): FilterEmpty | null {
  if (f.wouldPublish) return { title: "emptyWouldPublishTitle", body: "emptyWouldPublishBody" };
  const filtered = f.country !== "all" || f.score !== "all" || f.policy !== "all" || !!f.tourId || f.closed !== "all";
  return filtered ? { title: "emptyFilteredTitle", body: "emptyFilteredBody" } : null;
}

/** The Review Queue's empty state, as message keys of the page: the reviewer filter's own (assign.messages.ts,
 *  `from: "assign"`), then filterEmpty's, then the queue's own "Review queue is empty". */
export function queueEmpty(assign: string, f: Parameters<typeof filterEmpty>[0]):
  { from: "assign"; title: AssignEmpty["title"]; body: AssignEmpty["body"] }
  | { from: "page"; title: FilterEmpty["title"] | "emptyTitle"; body: FilterEmpty["body"] | "emptyBody" } {
  const own = assignEmpty(assign);
  if (own) return { from: "assign", ...own };
  return { from: "page", ...(filterEmpty(f) ?? { title: "emptyTitle", body: "emptyBody" }) };
}

/** S309 UAT F7: the problem with a picked due day ("YYYY-MM-DD", Vietnam time) for the Assign dialog: "before" a day
 *  earlier than `first` (today), "after" a day later than `last` (a year ahead, the API's limit), null when it fits
 *  or nothing is picked yet. */
export function dueDayProblem(day: string, first: string, last: string): "before" | "after" | null {
  if (!day) return null;
  if (day < first) return "before";
  return day > last ? "after" : null;
}

