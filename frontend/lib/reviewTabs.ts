// frontend/lib/reviewTabs.ts
// AA-1302 (S315): the Review Queue's three tabs (GET /admin/review-queue?tab=, services/quality/review_tabs.py), the
// reason of a row as words in the page's language, and the state of the "updating TripPlanner / Booking / agencies"
// line (GET /admin/review-queue/sync). Dependency-free (node --test runs lib/aa1302ReviewTabs.test.mjs on it).

export const REVIEW_TABS = ["fix", "ready", "policy"] as const;
export type ReviewTab = (typeof REVIEW_TABS)[number];
/** "all" = no tab (a Master Content deep link to one tour, which may sit in any tab). */
export type ReviewTabFilter = ReviewTab | "all";

export type TabCounts = Partial<Record<ReviewTab, number>>;

function isTab(v: string | null): v is ReviewTab {
  return v !== null && (REVIEW_TABS as readonly string[]).includes(v);
}

/** The tab a link opens: ?tab= first; then the older links, which never hide a row they used to list:
 *  ?tour_id= (one tour, any tab: Master Content, Today's review_waiting items), ?would_publish=1 (Today's "Decided for
 *  you": the rows the batch approve takes, in any tab) and ?policy=none (My work's "ready to review" tile, which counts
 *  Needs a fix + Ready to approve; tabListPolicy keeps its policy filter) open no tab; ?policy=elephant_riding opens
 *  Held by policy; anything else Needs a fix. */
export function tabFromSearch(search: string): ReviewTabFilter {
  const q = new URLSearchParams(search);
  const tab = q.get("tab");
  if (isTab(tab)) return tab;
  if (q.get("tour_id") || q.get("would_publish") === "1" || q.get("policy") === "none") return "all";
  if (q.get("policy") === "elephant_riding") return "policy";
  return "fix";
}

/** The policy filter sent with the list: a tab is its own policy filter ("all"); with no tab the link's ?policy=
 *  holds, so a ?policy=none link lists every row its tile counts and no policy review. */
export function tabListPolicy(tab: ReviewTabFilter, linkPolicy: string): string {
  return tab === "all" ? linkPolicy : "all";
}

/** The tab the API is asked for: tabs are the pending view's; another status lists every row. */
export function tabForStatus(status: string, tab: ReviewTabFilter): ReviewTabFilter {
  return status === "pending" ? tab : "all";
}

/** The policy filter of "Assign unassigned" for a tab (the bulk assign knows the policy filter, not the tabs): the
 *  policy tab assigns the policy reviews; the other two the rows without them; no tab the link's policy filter. */
export function tabAssignPolicy(tab: ReviewTabFilter, linkPolicy = "all"): string {
  if (tab === "policy") return "elephant_riding";
  return tab === "all" ? linkPolicy : "none";
}

// ── The reason of a row, as message keys of app/admin/review/queue.messages.ts ──────────────────────────────────────

const NEEDS_HUMAN_WHY: Record<string, "whyFactCheck" | "whyProductTruth" | "whyNumber" | "whyClaim"> = {
  FACT_CHECK_MANUAL_CHECK: "whyFactCheck",
  PRODUCT_TRUTH_RISK: "whyProductTruth",
  UNSUPPORTED_NUMBER: "whyNumber",
  UNSUPPORTED_CLAIM: "whyClaim",
};
export type NeedsHumanWhy = (typeof NEEDS_HUMAN_WHY)[string] | "whyManual";

export type BlockReason =
  | { kind: "needs_human"; why: NeedsHumanWhy[] }
  | { kind: "hard"; where: { code: string; field: string }[]; codes: string[] }
  | { kind: "low_quality"; score: number | null }
  | { kind: "other" };

/** The reason the API's block label says in English (api/routers/admin_pipeline/review.py _review_block), from the same
 *  inputs, so the page can say it in its own language. */
export function blockReason(kind: string, codes: readonly string[], failures: readonly { code?: string; field?: string }[],
  score: number | null): BlockReason {
  if (kind === "needs_human") {
    const why = [...new Set(codes.filter((c) => c in NEEDS_HUMAN_WHY))].sort().map((c) => NEEDS_HUMAN_WHY[c]);
    return { kind, why: why.length ? why : ["whyManual"] };
  }
  if (kind === "hard") {
    const seen = new Set<string>();
    const where: { code: string; field: string }[] = [];
    for (const f of failures) {
      const key = `${f.code} ${f.field}`;
      if (f.code && f.field && codes.includes(f.code) && !seen.has(key)) {
        seen.add(key);
        where.push({ code: f.code, field: f.field });
      }
    }
    return { kind, where, codes: [...codes] };
  }
  if (kind === "low_quality") return { kind, score };
  return { kind: "other" };
}

/** The hint key of a failure class (what to do when Regenerate cannot fix the row), or null for an unknown class. */
const HINTS = ["raw_insufficient", "needs_human", "writer_tone", "transient", "hard", "low_quality", "other"] as const;
export type HintKey = `hint_${(typeof HINTS)[number]}`;

export function hintKey(failureClass: unknown): HintKey | null {
  return typeof failureClass === "string" && (HINTS as readonly string[]).includes(failureClass)
    ? (`hint_${failureClass}` as HintKey) : null;
}

// ── The sync line ────────────────────────────────────────────────────────────────────────────────────────────────

export type SyncAnswer = { state: string; published: number; since: string | null;
  run: { status: string; started_at: string } | null };

/** What the line says: "updating" while the tour sync check has not passed since tours were approved, "not_in_step"
 *  when a run after them found data out of step, null (no line) otherwise. */
export function syncLine(a: SyncAnswer | null | undefined): "updating" | "not_in_step" | null {
  if (!a || !a.published) return null;
  if (a.state === "not_in_step") return "not_in_step";
  return a.state === "updating" ? "updating" : null;
}
