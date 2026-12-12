// app/admin/review/reviewModel.ts
// AA-662 PR 2 — field model, gate-failure severity, and row mapping for the Review Queue.
// Extracted verbatim from the original page.tsx (AA-234/AA-240/AA-626/AA-717) so the migrated
// page keeps identical behaviour; only the data/table layer changed.

import { K, KX, formatDate } from "../../_kit";

// ── Field model ───────────────────────────────────────────────────────────────
// Mirrors backend _ALLOWED_GC_FIELDS (11). og_tags is read-only in v1 (data empty).
export const TEXT_FIELDS = ["aa_name", "aa_subtitle", "seo_title"] as const; // single-line
export const AREA_FIELDS = ["aa_summary", "aa_description", "mobile_card_text", "seo_meta"] as const; // textarea
export const LIST_FIELDS = ["aa_highlights", "seo_keywords_used"] as const; // newline = item

// The field labels (English and Vietnamese) are the FIELD catalogue in messages.ts (AA-994): `useT(FIELD)`.

// AA-1047: the one meta band of the writing policy. S279 L2: a setting (cis.seo.meta_min / _max), read at runtime by
// the editor (useQualityThresholds), never a copy here.

// AA-626 — classify a gate failure code by nature.
const PRODUCT_TRUTH_CODES = new Set([
  "FACT_CHECK_MANUAL_CHECK",
  "UNSUPPORTED_NUMBER",
  "MISSING_FIELD",
  "ITINERARY_DAY_COUNT_MISMATCH",
  "ITINERARY_MEAL_TIME_INVENTED",
  "ITINERARY_STILL_COMPRESSED",
  "FABRICATED",
  "NOVEL_NUMERIC_CLAIM",
  // AA-925: the S1 day oracle (struct.day_structure) — only in failure_codes once a code is enforced (A1).
  "DAY_SUBDAY_SPLIT",
  "DAY_OUTPUT_DUPLICATE",
  "DAY_OUTPUT_ORDER",
  "DAY_OUTPUT_GAP",
  "DAY_OUTPUT_EXTRA",
  "DAY_DEPARTURE_MIDTRIP",
  "DAY_COUNT_VS_DURATION",
  // AA-925: a hard fail-open detector (Jev, grounding) did not run — re-run the tour once it is healthy.
  "DEGRADED_DETECTOR",
]);
const BRAND_STYLE_CODES = new Set([
  "FORBIDDEN_WORD",
  "META_TOO_SHORT",
  "SEO_META_TOO_LONG",
  "META_INCOMPLETE_SENTENCE",
  "HIGHLIGHTS_TOO_GENERIC",
  "HIGHLIGHTS_OPTIONAL_LANGUAGE",
  "DFS_INTENT_UNDERUSED",
  "BRAND_MANUAL_CHECK",
  "BRAND_FLAGGED",
]);

export type Severity = "red" | "amber" | "gray";

export function codeSeverity(code: string): Severity {
  const c = (code || "").toUpperCase();
  if (PRODUCT_TRUTH_CODES.has(c)) return "red";
  if (BRAND_STYLE_CODES.has(c)) return "amber";
  return "gray";
}

export const SEV_STYLE: Record<Severity, { bg: string; color: string; border: string }> = {
  red: { bg: K.dangerSoft, color: K.danger, border: K.dangerBorder },
  amber: { bg: K.amberSoft, color: KX.amberDeep, border: KX.amberBorder },
  gray: { bg: K.neutralBg, color: K.neutralFg, border: KX.neutralBorder },
};

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function asList(v: any): string[] {
  if (Array.isArray(v)) return v.map(String);
  if (typeof v === "string") {
    try {
      const p = JSON.parse(v);
      return Array.isArray(p) ? p.map(String) : [];
    } catch {
      return v.trim() ? [v] : [];
    }
  }
  return [];
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function toDraft(r: any): Record<string, string> {
  return {
    aa_name: r.aa_name || "",
    aa_subtitle: r.aa_subtitle || "",
    aa_summary: r.aa_summary || "",
    aa_description: r.aa_description || "",
    aa_highlights: asList(r.aa_highlights).join("\n"),
    aa_itineraries: r.aa_itineraries || "",
    mobile_card_text: r.mobile_card_text || "",
    seo_title: r.seo_title || "",
    seo_meta: r.seo_meta || "",
    seo_keywords_used: asList(r.seo_keywords_used).join("\n"),
  };
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function draftToPatchValue(field: string, raw: string): any {
  if ((LIST_FIELDS as readonly string[]).includes(field)) {
    return raw.split("\n").map((s) => s.trim()).filter(Boolean);
  }
  return raw;
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function failureMap(failures: any[]): Record<string, { code: string; reason: string }[]> {
  const m: Record<string, { code: string; reason: string }[]> = {};
  for (const f of failures || []) {
    if (!f?.field) continue;
    (m[f.field] ||= []).push({ code: f.code, reason: f.reason });
  }
  return m;
}

// AA-717 — fallback: parse overall verdict codes from failure_summary when no per-field failure.
function codesFromSummary(summary: string): string[] {
  const s = summary || "";
  const codes: string[] = [];
  const m = s.match(/codes=([A-Z0-9_,]+)/i);
  if (m) codes.push(...m[1].split(",").map((c) => c.trim()).filter(Boolean));
  if (/low_quality/i.test(s)) codes.push("LOW_QUALITY");
  if (/brand_audit\s*=\s*manual_check/i.test(s)) codes.push("BRAND_MANUAL_CHECK");
  if (/brand_audit\s*=\s*flagged/i.test(s)) codes.push("BRAND_FLAGGED");
  return [...new Set(codes)];
}

/** AA-1368: the row's reviewer and due date (null = unassigned); due_state is null once the row is decided. */
export type Assignment = {
  assignee_id: string;
  assignee_name: string;
  assignee_active: boolean;
  assigned_at: string | null;
  due_at: string | null;
  due_state: "late" | "today" | "upcoming" | null;
};

export type ReviewItem = {
  id: string;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  raw: any;
  name: string;
  country: string;
  score: number;
  date: string;
  created_at_ms: number;
  human_edited: boolean;
  edited_at: string | null;
  reviewed_by: string | null;
  revalidate_passed: boolean | null;
  failure_summary: string;
  version_num: number | null;
  brand_audit_status: string | null;
  codes: string[];
  // AA-739: why the row is not on Master (server-computed). The headline, ahead of the score.
  block: ReviewBlock | null;
  // AA-728: can Regenerate (a same-harness retry) fix this row, and what to do if not.
  failure_class: FailureClass | null;
  retryable: boolean;
  hint: string;
  // AA-1049: the elephant-riding policy review (server-computed; null for any other row).
  policyReview: PolicyReview | null;
  assignment: Assignment | null;
  // AA-1409: closed by the daily pass because a newer version of the tour is live (an administrator may reopen it)
  closedAutomatically: boolean;
  // AA-1407: an S1 run held for approval made this row: only an approver closes it (a role that sends content for
  // approval never dismisses it; the server refuses with held_for_approval)
  heldForApproval: boolean;
  // AA-1410: the shadow auto-publish switch would have published this held run (badge, batch approve)
  wouldPublish: boolean;
  // AA-1404: the elephant riding of this version was reworded in an edited copy: Approve is refused (it would put the
  // riding back on sale), the copy is published from the review page
  rewordedCopy: RewordedCopy | null;
  // Client-only: set while a non-blocking regenerate job is in flight for this row (AA-719).
  regenerating?: boolean;
};

// AA-1049 — `held`: the tour's Master is off sale until this review is approved; `approvable`: the server's answer
// to "can Approve publish this version as it is"; `evidence`: where the detector found the ride (codes only).
export type PolicyReview = {
  kind: string;
  held: boolean;
  approvable: boolean;
  evidence: { where: string | null; field: string | null }[];
  // AA-1404: the detector's matches in the version's page text (a little text around each), for the writer
  passages?: PolicyPassage[];
  // the setting cis.content.review.policy_reword_hint: one line per language, `en` always there
  hint?: Record<string, string>;
};

/** AA-1404: a row reworded in an edited copy (server-computed; `message` is the approve refusal's). */
export type RewordedCopy = { code: string; draft_version_num: number | null; message: string };

/** AA-1404: one highlighted passage of a policy row (`match` is the detector's words). */
export type PolicyPassage = { field: string; label: string; before: string; match: string; after: string };

// AA-1190: the filter values live in lib/reviewPolicy.ts (dependency-free, tested with My work).
export { NO_POLICY_FILTER, POLICY_FILTER, policyFromSearch, reviewLinkFromSearch } from "@/lib/reviewPolicy";

/** "master highlights, source itinerary" — the evidence as plain words (codes only, never page text). */
export function policyEvidenceText(p: PolicyReview): string {
  return p.evidence
    .filter((e) => e.field)
    .map((e) => `${e.where ?? ""} ${e.field}`.trim())
    .join(", ");
}

export type ReviewBlock = { kind: "needs_human" | "hard" | "low_quality" | "other"; label: string };

// AA-728 — the per-row actionability class the server computes alongside `block`.
export type FailureClass =
  | "raw_insufficient"
  | "needs_human"
  | "writer_tone"
  | "transient"
  | "hard"
  | "low_quality"
  | "other";

export const BLOCK_STYLE: Record<ReviewBlock["kind"], { bg: string; color: string; border: string }> = {
  needs_human: SEV_STYLE.red,
  hard: SEV_STYLE.red,
  low_quality: SEV_STYLE.amber,
  other: SEV_STYLE.gray,
};

/** The UI-language fallbacks mapRow needs (AA-994): English unless the page passes its translation. */
export type RowText = { untitledTour: string; unknownCountry: string; lang?: "en" | "vi" };
const ROW_TEXT_EN: RowText = { untitledTour: "Untitled tour", unknownCountry: "Unknown" };

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function mapRow(r: any, text: RowText = ROW_TEXT_EN): ReviewItem {
  const fieldCodes = [
    ...new Set(((r.failures || []) as any[]).map((f) => f?.code).filter(Boolean)), // eslint-disable-line @typescript-eslint/no-explicit-any
  ] as string[];
  const codes = fieldCodes.length ? fieldCodes : codesFromSummary(r.failure_summary || "");
  return {
    id: String(r.id),
    raw: r,
    name: r.aa_name || r.src_name || text.untitledTour,
    country: r.country || text.unknownCountry,
    score: typeof r.score_overall === "number" ? r.score_overall : parseFloat(r.score_overall || "0"),
    date: r.created_at ? formatDate(r.created_at, text.lang) : "",
    created_at_ms: r.created_at ? new Date(r.created_at).getTime() : 0,
    human_edited: !!r.human_edited,
    edited_at: r.edited_at || null,
    reviewed_by: r.reviewed_by || null,
    revalidate_passed:
      r.revalidate_passed === true ? true : r.revalidate_passed === false ? false : null,
    failure_summary: r.failure_summary || "",
    version_num: typeof r.version_num === "number" ? r.version_num : null,
    brand_audit_status: r.brand_audit_status || null,
    codes,
    block: r.block && r.block.kind ? (r.block as ReviewBlock) : null,
    // AA-728: default to retryable when the server omits the field (older payloads), so a missing
    // classifier never hides the Regenerate button on a row that used to show it.
    failure_class: (r.failure_class as FailureClass) || null,
    retryable: r.retryable !== false,
    hint: typeof r.hint === "string" ? r.hint : "",
    policyReview: objectOrNull<PolicyReview>(r.policy_review),
    assignment: objectOrNull<Assignment>(r.assignment),
    closedAutomatically: r.closed_automatically === true,
    heldForApproval: r.held_for_approval === true,
    wouldPublish: r.would_publish === true,
    rewordedCopy: objectOrNull<RewordedCopy>(r.reworded_copy),
  };
}

/** A server-computed object field as its type, or null when the payload has none (older payloads, unassigned). */
function objectOrNull<T>(v: unknown): T | null {
  return v && typeof v === "object" ? (v as T) : null;
}
